"""Freeze the actual adopted measurements, scientific readings and effective-Y wide sample."""

import csv
import itertools
import json
import tempfile
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field, field_validator, model_validator

from grammosaic.data.measurements.derived import (
    product_dependencies,
    product_has_code_lineage,
    product_object_source_ids,
)
from grammosaic.data.measurements.models import (
    ExecutionInput,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.measurements.selection import selected_code, validate_included_codes
from grammosaic.data.measurements.semantics import (
    compile_interpretation,
    compile_value_interpretation,
    validate_interpretation,
)
from grammosaic.data.measurements.source import MeasurementSource
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.analysis_scope import validate_language_scope
from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.domain import (
    fixed_matching_links,
    read_fixed_matching,
    read_object_attributes,
)
from grammosaic.data.samples.matching import validate_matching
from grammosaic.data.samples.measurement_metadata import (
    declared_type,
    measurement_unit,
    numeric_measurement,
)
from grammosaic.data.samples.preparation import _identity, _key, _selected_rows
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_store import _decode, _encode
from grammosaic.data.samples.readable_types import ReadableColumn, ReadableTable
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.frozen import FrozenFiles, digest
from grammosaic.platform.contracts import Model

if TYPE_CHECKING:
    from grammosaic.data.exploration.types import TransformProduct

VERSION = "analysis-wide-preparation-v1"
BASE_COLUMNS = {
    "row_id": "string",
    "language_id": "string",
    "language_name": "string",
    "society_id": "string",
    "society_name": "string",
    "family_root": "string",
    "phylogeny_reference": "string",
    "language_latitude": "number",
    "language_longitude": "number",
    "society_latitude": "number",
    "society_longitude": "number",
    "society_area": "string",
}


class VariableReference(Model):
    id: str
    database: str
    source_version: str | None
    object_table: str
    declared_type: str | None
    unit: str | None


class ScopeExclusion(Model):
    object_id: str
    object_key: str
    reasons: list[str]


class WideHeader(Model):
    version: Literal["analysis-wide-preparation-v1"] = VERSION
    id: str = ""
    measurements: dict[str, MeasurementDefinition]
    interpretations: dict[str, list[Interpretation]]
    execution_input: ExecutionInput
    response_variable_id: str
    society_collection_id: str | None
    society_object_table: str | None = None
    variables: list[VariableReference]
    sources: dict[str, SourceIdentity]
    source_content_ids: dict[str, str]
    population_id: str
    matching_id: str | None
    catalog_context_id: str
    columns: list[ReadableColumn]
    language_count: int = Field(ge=0)
    scope_exclusions: dict[str, list[ScopeExclusion]] = Field(default_factory=dict)
    multiple_observations: dict[str, list[str]] = Field(default_factory=dict)
    derived_products: dict[str, Any] = Field(default_factory=dict)
    object_keys: dict[str, dict[str, str]] = Field(default_factory=dict)
    y_rule: Literal["adopted_substantive_nonempty"] = "adopted_substantive_nonempty"

    @field_validator("derived_products")
    @classmethod
    def saved_products(cls, products):
        # Exploration also reads prepared tables; resolve its schema at the data boundary.
        from grammosaic.data.exploration.types import TransformProduct

        result = {vid: TransformProduct.model_validate(p) for vid, p in products.items()}
        if any(vid != p.variable_id or vid != p.definition.id for vid, p in result.items()):
            raise ValueError("Derived variable identity differs from its saved product")
        return result

    @model_validator(mode="after")
    def exact_adopted_readings(self):
        ids = [reference.id for reference in self.variables]
        if set(ids) != set(self.measurements) or set(ids) != set(self.interpretations):
            raise ValueError("Frozen wide definitions/readings must match selected measurements")
        adoptions = {
            adoption.measurement.id: adoption for adoption in self.execution_input.materials
        }
        if set(ids) != set(adoptions):
            raise ValueError("Frozen execution adoptions must match selected measurements")
        for identity in ids:
            definition = self.measurements[identity]
            if definition.id != identity or adoptions[identity].measurement != content_reference(
                definition
            ):
                raise ValueError(
                    "Frozen execution adoption refers to different measurement content"
                )
            validate_included_codes(definition, adoptions[identity].included_codes)
            readings = self.interpretations[identity]
            for reading in readings:
                validate_interpretation(definition, reading)
                if reading.research_id not in (None, self.execution_input.research_id):
                    raise ValueError("Frozen interpretation belongs to another research")
            if adoptions[identity].interpretations != [
                content_reference(value) for value in readings
            ]:
                raise ValueError(
                    "Frozen execution adoption differs from actual selected interpretations"
                )
        return self


def wide_identity_payload(header):
    payload = header.model_dump(mode="json", exclude={"id"})
    if not payload.get("object_keys"):
        payload.pop("object_keys", None)
    return payload


def _stopped(callback):
    if callback():
        raise InterruptedError("Wide preparation stopped")


def project_wide(
    definitions,
    observations,
    population,
    matching,
    catalog,
    *,
    interpretations,
    execution_input,
    derived_products=None,
    source_references=None,
    observation_details=None,
    stop_requested=lambda: False,
):
    """Left-join fixed societies onto effective-Y languages; never reassign observations.

    observations maps variable ID → native ID → [(ordinal, compact cell)]. Multiple
    originals stay expanded and are recorded as unsupported units for model review.
    Unmatched societies and societies assigned to a language without effective Y
    remain in the offline catalog, not this table. An unmatched effective-Y language
    remains one row with empty society fields.
    """
    from grammosaic.data.exploration.types import OUTSIDE_MEASUREMENT_SCOPE

    y, *xs = definitions
    validate_language_scope(population.language_source, population.languages)
    if source_references is None:
        raise ValueError("Explicit original object source references required")
    references = source_references
    if references[y.id].database != population.language_source or any(
        references[c.id].database not in {population.language_source, "dplace"} for c in xs
    ):
        raise ValueError(
            "Predictors require exact language-source objects or fixed society correspondence"
        )
    adoptions = {a.measurement.id: a for a in execution_input.materials}
    observation_details = observation_details or {}
    selections = {c.id: adoptions[c.id].included_codes for c in definitions}
    for c in definitions:
        validate_included_codes(c, selections[c.id])
    # Values retain source meaning; eligibility is a separate frozen decision.
    observations = {
        vid: {native: list(cells) for native, cells in units.items()}
        for vid, units in observations.items()
    }
    for c in definitions:
        if selections[c.id] is None:
            continue
        for native, cells in observations[c.id].items():
            selected = []
            for ordinal, (value, status) in cells:
                detail = observation_details.get((c.id, native, ordinal), {})
                code = detail.get("raw_code", value)
                outside = status == "usable" and not selected_code(code, selections[c.id])
                selected.append(
                    (
                        ordinal,
                        (
                            None if outside else value,
                            "outside_category_selection" if outside else status,
                        ),
                    )
                )
            observations[c.id][native] = selected
    languages = {o.object_id: o for o in population.languages}
    societies = {o.object_key: o for o in population.societies}
    links = (
        fixed_matching_links(population, matching) if matching is not None else defaultdict(list)
    )
    correspondence_ids = {
        (match.language_object_key, match.society_object_key): [
            candidate.correspondence_id
            for candidate in getattr(match, "candidates", ())
            if candidate.selected
        ]
        for match in (matching.societies if matching is not None else ())
        if match.language_object_key is not None
    }
    valid_y = {
        lid: [(i, cell) for i, cell in cells if cell[1] == "usable"]
        for lid, cells in observations[y.id].items()
        if lid in languages
    }
    valid_y = {lid: cells for lid, cells in valid_y.items() if cells}
    keys = {languages[lid].object_key for lid in valid_y}
    keys.update(sk for lid in valid_y for sk in links[languages[lid].object_key])
    context = read_object_attributes(catalog, keys)
    transform_reasons = {
        (vid, o.object_id, o.ordinal): o.transform_reason
        for vid, product in (derived_products or {}).items()
        for o in product.observations
    }
    generated_domains = {
        vid: {o.object_id for o in product.observations}
        for vid, product in (derived_products or {}).items()
        if product_has_code_lineage(product, derived_products or {})
    }
    from grammosaic.data.samples.frozen_groups import within_groups
    from grammosaic.data.samples.frozen_review_types import GroupScope

    if "scope" not in execution_input.parameters:
        raise ValueError("Formal preparation requires an explicit compiled execution scope")
    scope = GroupScope.model_validate(execution_input.parameters["scope"])
    language_scope = scope.model_copy(
        update={"society_areas": None, "excluded_society_areas": None}
    )
    society_scope = scope.model_copy(
        update={
            "family_roots": None,
            "excluded_family_roots": None,
            "glottocodes": None,
        }
    )

    def excluded(obj, selected_scope):
        facts = context[obj.object_key]
        family = facts.get("classification", {}).get("language_classification_root_code")
        area = facts.get("area", {}).get("area")
        code = facts.get("glottocode")
        reasons = [
            "scope:" + field
            for field, value in selected_scope.model_dump(exclude_none=True).items()
            if not within_groups(GroupScope(**{field: value}), family, area, code)
        ]
        return ScopeExclusion(object_id=obj.object_id, object_key=obj.object_key, reasons=reasons)

    language_exclusions = [excluded(languages[lid], language_scope) for lid in valid_y]
    society_exclusions = [
        excluded(societies[sk], society_scope)
        for sk in sorted({sk for lid in valid_y for sk in links[languages[lid].object_key]})
    ]
    scope_exclusions = {
        "languages": [value for value in language_exclusions if value.reasons],
        "societies": [value for value in society_exclusions if value.reasons],
    }
    excluded_language_keys = {value.object_key for value in scope_exclusions["languages"]}
    excluded_society_keys = {value.object_key for value in scope_exclusions["societies"]}
    valid_y = {
        lid: values
        for lid, values in valid_y.items()
        if languages[lid].object_key not in excluded_language_keys
    }
    for language_key, society_keys in links.items():
        links[language_key] = [sk for sk in society_keys if sk not in excluded_society_keys]
    rows = []
    for lid, ys in sorted(valid_y.items()):
        _stopped(stop_requested)
        lk = languages[lid].object_key
        lo = context[lk]
        for sk in sorted(links[lk]) or [None]:
            so = context[sk] if sk is not None else {}
            sid = societies[sk].object_id if sk is not None else None
            choices = [
                observations[c.id].get(lid if c.object_kind == "language" else sid, [])
                or [
                    (
                        None,
                        (
                            None,
                            "no_observation" if c.object_kind == "language" or sk else "no_pair",
                        ),
                    )
                ]
                for c in xs
            ]
            for (yi, yc), *cells in itertools.product(ys, *choices):
                lp, sp = lo.get("analysis_point") or {}, so.get("analysis_point") or {}
                row = dict(
                    row_id=key("analysis-wide-row-v1", lk, sk, yi, [i for i, _ in cells]),
                    language_id=lid,
                    language_name=lo.get("name"),
                    society_id=sid,
                    society_name=so.get("name"),
                    family_root=lo.get("classification", {}).get(
                        "language_classification_root_code"
                    ),
                    phylogeny_reference=lo.get("phylogeny", {}).get("reference_id"),
                    language_latitude=lp.get("latitude"),
                    language_longitude=lp.get("longitude"),
                    society_latitude=sp.get("latitude"),
                    society_longitude=sp.get("longitude"),
                    society_area=so.get("area", {}).get("area"),
                    correspondence_ids=json.dumps(correspondence_ids.get((lk, sk), [])),
                )
                for col in (
                    "language_latitude",
                    "language_longitude",
                    "society_latitude",
                    "society_longitude",
                ):
                    if row[col] is not None:
                        row[col] = float(row[col])
                row[y.id] = yc[0]
                for c, native, ordinal in [
                    (y, lid, yi),
                    *[
                        (c, lid if c.object_kind == "language" else sid, cell[0])
                        for c, cell in zip(xs, cells, strict=True)
                    ],
                ]:
                    row[c.id + "__observation_ordinal"] = ordinal
                    if selections[c.id] is not None:
                        detail = observation_details.get((c.id, native, ordinal), {})
                        for field in ("raw_code", "source_status", "semantic", "physical_state"):
                            row[c.id + "__" + field] = (
                                json.dumps(detail.get(field), ensure_ascii=False, sort_keys=True)
                                if field == "raw_code" and detail
                                else detail.get(field)
                            )
                for c, (_, (value, state)) in zip(xs, cells, strict=True):
                    row[c.id], row[c.id + "__status"] = value, state
                for c, (ordinal, _) in zip(xs, cells, strict=True):
                    if c.id in (derived_products or {}):
                        row[c.id + "__transform_reason"] = transform_reasons.get(
                            (c.id, lid if c.object_kind == "language" else sid, ordinal)
                        )
                        if (
                            c.id in generated_domains
                            and (c.object_kind == "language" or sk is not None)
                            and (lid if c.object_kind == "language" else sid)
                            not in generated_domains[c.id]
                        ):
                            row[c.id + "__transform_reason"] = OUTSIDE_MEASUREMENT_SCOPE
                rows.append(row)
    columns = [ReadableColumn(name=n, datatype=t) for n, t in BASE_COLUMNS.items()]
    columns.append(ReadableColumn(name="correspondence_ids", datatype="string"))
    columns.append(ReadableColumn(name=y.id, datatype="string"))
    for c in xs:
        columns.extend(
            [
                ReadableColumn(
                    name=c.id,
                    datatype="number"
                    if numeric_measurement(c, interpretations[c.id])
                    else "string",
                ),
                ReadableColumn(name=c.id + "__status", datatype="string"),
            ]
        )
    for c in xs:
        if c.id in (derived_products or {}):
            columns.append(ReadableColumn(name=c.id + "__transform_reason", datatype="string"))
    for c in definitions:
        columns.append(ReadableColumn(name=c.id + "__observation_ordinal", datatype="integer"))
        if selections[c.id] is not None:
            columns.extend(
                ReadableColumn(name=c.id + "__" + field, datatype="string")
                for field in ("raw_code", "source_status", "semantic", "physical_state")
            )
    header = WideHeader(
        derived_products=derived_products or {},
        measurements={definition.id: definition for definition in definitions},
        scope_exclusions=scope_exclusions,
        interpretations=interpretations,
        execution_input=execution_input,
        response_variable_id=y.id,
        society_collection_id=population.society_collection_id,
        society_object_table=population.societies[0].table if population.societies else None,
        variables=[references[c.id] for c in definitions],
        sources=population.sources,
        source_content_ids=getattr(population, "source_content_ids", {}),
        population_id=population.id,
        matching_id=matching.id if matching is not None else None,
        catalog_context_id=catalog.id,
        columns=columns,
        language_count=len(valid_y),
        multiple_observations={
            c.id: sorted(k for k, cells in observations[c.id].items() if len(cells) > 1)
            for c in definitions
            if any(len(cells) > 1 for cells in observations[c.id].values())
        },
    )
    table = ReadableTable(columns=columns, rows=rows)
    header.id = key(VERSION, wide_identity_payload(header), rows)
    return header, table


def prepare_analysis_wide(
    data_root,
    identifiers,
    *,
    response_variable_id,
    society_collection_id,
    catalog,
    measurements,
    interpretations,
    execution_input,
    read_assets=None,
    frozen_matching=None,
    products: Mapping[str, "TransformProduct"] | None = None,
    stop_requested=lambda: False,
):
    """Decode exact adopted readings and apply the caller's compiled execution scope.

    execution_input.parameters.scope is the concrete selection (for example, a
    named lineage branch compiled to Glottocodes). Adoption.scope retains the
    researcher's selection rule. This reader neither recompiles it from current
    taxonomy nor substitutes it for the frozen executable scope.
    """
    from grammosaic.data.exploration.measurement_reading import measurement_value, observation_value

    measurements = {
        identity: MeasurementDefinition.model_validate(value)
        for identity, value in measurements.items()
    }
    interpretations = {
        identity: [Interpretation.model_validate(value) for value in readings]
        for identity, readings in interpretations.items()
    }
    execution_input = ExecutionInput.model_validate(execution_input)
    if isinstance(catalog, (str, Path)):
        from grammosaic.data.samples.catalog_context_store import CatalogContextReader

        catalog = CatalogContextReader(Path(catalog))
    if catalog is None:
        raise ValueError("Existing adopted full catalog required")
    if len(set(identifiers)) != len(identifiers) or response_variable_id not in identifiers:
        raise ValueError("Unique selected variables must include Y")
    ordered = [response_variable_id, *sorted(v for v in identifiers if v != response_variable_id)]
    if society_collection_id is None and any(
        measurements[v].object_kind == "society" for v in ordered[1:]
    ):
        raise ValueError("Social X requires an explicit society collection")
    root = Path(data_root)
    if read_assets is not None:
        read_assets.bind_root(root)
    products = products or {}
    selected_products = {v: products[v].model_copy(deep=True) for v in ordered if v in products}
    dependencies = {}
    for product in selected_products.values():
        dependencies.update(product_dependencies(product, products))
    products = {
        identity: product.model_copy(deep=True) for identity, product in dependencies.items()
    }
    for vid, product in selected_products.items():
        if product.variable_id != vid or product.definition.id != vid:
            raise ValueError("Derived variable identity differs from its saved product")
        if read_assets is not None and product.read_assets_id != read_assets.id:
            raise ValueError("Derived product belongs to another read asset snapshot")

    def original_id(vid):
        return selected_products[vid].original_variable_id if vid in selected_products else vid

    source = original_id(response_variable_id).split(":", 1)[0]
    if source not in ("grambank", "wals") or any(
        original_id(v).split(":", 1)[0] not in {source, "dplace"} for v in ordered[1:]
    ):
        raise ValueError("Language X requires exact response-source objects or an explicit mapping")
    if society_collection_id is None:
        if frozen_matching is not None:
            raise ValueError("Language-only preparation does not use society matching")
        from grammosaic.data.samples.analysis_scope import exclusion_reason

        db = SourceDatabase(root / "databases/prepared" / source)
        identity = _identity(db.description())
        if catalog.header["sources"][source] != identity.model_dump(mode="json"):
            raise ValueError("Language source differs from adopted catalog")
        members = []
        offset = 0
        while True:
            page = catalog.page(source=source, offset=offset, limit=1000)
            for obj in page["rows"]:
                if exclusion_reason(source, obj["object_id"]):
                    continue
                members.append(
                    SimpleNamespace(
                        object_key=obj["object_key"], object_id=obj["object_id"], table=obj["table"]
                    )
                )
            offset += len(page["rows"])
            if offset >= page["total"]:
                break
        population = SimpleNamespace(
            id=key(
                "language-preparation-population",
                catalog.id,
                source,
                [o.object_key for o in members],
            ),
            language_source=source,
            society_collection_id=None,
            sources={source: identity},
            source_content_ids={source: digest(db.path)},
            languages=members,
            societies=[],
        )
        matching = None
    else:
        if frozen_matching is None:
            if read_assets is None:
                raise ValueError("Existing frozen full-catalog matching profile required")
            frozen_matching = read_fixed_matching(read_assets, source, society_collection_id)
        population, matching = frozen_matching
        validate_matching(population, matching)
        if (
            population.version != "language-matching-population-v2"
            or matching.version != "society-language-matching-v3"
        ):
            raise ValueError("Current frozen full-catalog matching profile required")
        members = [*population.languages, *population.societies]
        adopted = read_object_attributes(
            catalog, (o.object_key for o in members), read_assets=read_assets
        )
        for obj in members:
            point = adopted[obj.object_key]["analysis_point"]
            if valid_area_point(obj.latitude, obj.longitude) != valid_area_point(
                point.get("latitude"), point.get("longitude")
            ):
                raise ValueError(
                    "Frozen matching coordinates differ from the adopted catalog; do not reassign"
                )
        if (
            population.language_source != source
            or population.society_collection_id != society_collection_id
        ):
            raise ValueError("Frozen matching belongs to another source or society collection")
    cards, observations, guards = {}, {}, {}
    observation_details = {}
    for database, selected in (
        (source, [v for v in ordered if measurements[v].object_kind == "language"]),
        ("dplace", [v for v in ordered if measurements[v].object_kind == "society"]),
    ):
        if not selected:
            continue
        _stopped(stop_requested)
        db = SourceDatabase(root / "databases/prepared" / database)
        guards[db.path] = digest(db.path)
        if guards[db.path] != population.source_content_ids[database]:
            raise ValueError("Fixed source bytes differ from matching profile")
        if _identity(db.description()) != population.sources[database]:
            raise ValueError("Fixed source identity differs from matching")
        items = db.variables(
            sorted(
                {
                    source
                    for v in selected
                    for source in (
                        product_object_source_ids(selected_products[v], products)
                        if v in selected_products
                        else [v]
                    )
                }
            ),
            read_assets=read_assets,
        )
        from grammosaic.data.samples.preparation_selection import society_collection

        native_collections = (
            {
                row.get("Contribution_ID")
                for table in {c.reading.object_table for c in items}
                for row in db.records(table)
                if row.get("type") == "society"
            }
            if database == "dplace"
            else set()
        )
        for c in items:
            collection = society_collection(c, native_collections)
            if (
                database == "dplace"
                and collection is not None
                and collection != society_collection_id
            ):
                raise ValueError("Variable conflicts with selected society collection")
            cards[c.id] = c
            observations[c.id] = defaultdict(list)
        by_table = defaultdict(list)
        for c in items:
            by_table[c.reading.table].append(c)
        source_reader = MeasurementSource(db)
        with db.connect() as connection:
            for table, group in by_table.items():
                records = list(
                    _selected_rows(connection, table, group)
                    if read_assets is None
                    else read_assets.records(database, table, [c.id for c in group], connection)
                )
                raw_rows = [
                    {"ordinal": ordinal, "source_id": sid, "payload": record}
                    for ordinal, sid, record in records
                ]
                for c in group:
                    if c.id not in measurements:
                        # Original leaf locators validate derived provenance, not scientific use.
                        for ordinal, _, record in records:
                            if all(
                                record.get(k) == value for k, value in c.reading.selector.items()
                            ):
                                observations[c.id][_key(record.get(c.reading.object_field))].append(
                                    (ordinal, (None, "undetermined"))
                                )
                        continue
                    definition = measurements[c.id]
                    interpret = compile_interpretation(definition, interpretations[c.id])
                    for observed in source_reader.observations(definition, rows=raw_rows):
                        _stopped(stop_requested)
                        meaning = interpret(observed)
                        value = observation_value(
                            definition, meaning, interpretations=interpretations[c.id]
                        )
                        status = (
                            "usable"
                            if value is not None
                            else (
                                "undetermined"
                                if meaning.semantic in {"substantive", "uninterpreted"}
                                else meaning.semantic
                            )
                        )
                        native = _key(observed.object_key[c.reading.object_key])
                        observation_details[c.id, native, observed.location.ordinal] = dict(
                            raw_code=observed.code,
                            source_status=status,
                            semantic=meaning.semantic,
                            physical_state=observed.physical_state,
                        )
                        observations[c.id][native].append(
                            (observed.location.ordinal, (value, status))
                        )
    source_references = {
        c.id: VariableReference(
            id=c.id,
            database=c.database,
            source_version=c.source_version,
            object_table=c.reading.object_table,
            declared_type=declared_type(measurements[c.id]) if c.id in measurements else None,
            unit=measurement_unit(measurements[c.id]) if c.id in measurements else None,
        )
        for c in cards.values()
    }
    for vid, product in selected_products.items():
        code_lineage = product_has_code_lineage(product, products)
        object_source_ids = product_object_source_ids(product, products)
        original = cards[product.original_variable_id]
        card = measurements[vid]
        interpret_output = compile_value_interpretation(card, interpretations[vid])
        expected_kind = "society" if original.database == "dplace" else "language"
        if card.object_kind != expected_kind:
            raise ValueError(
                "Derived measurement object kind differs from its explicit source anchor"
            )
        source_references[vid] = VariableReference(
            id=vid,
            database=original.database,
            source_version=original.source_version,
            object_table=original.reading.object_table,
            declared_type=declared_type(card),
            unit=measurement_unit(card),
        )
        cards[vid] = card
        observations[vid] = defaultdict(list)
        native_members = {
            o.object_id: o
            for o in (population.languages if vid == response_variable_id else population.societies)
        }
        if len(product.source_variable_ids) == 1 and not any(
            (o.observation_id or "").startswith("derived:") for o in product.observations
        ):
            expected_originals = {
                (native, ordinal)
                for native, cells in observations[product.original_variable_id].items()
                for ordinal, _ in cells
                if native in native_members
            }
            actual_originals = [
                (o.object_id, o.ordinal)
                for o in product.observations
                if o.ordinal is not None and o.object_id in native_members
            ]
            if set(actual_originals) != expected_originals or len(actual_originals) != len(
                set(actual_originals)
            ):
                raise ValueError("Derived product does not cover exact original observations")
        else:
            # Environmental sources have only their explicitly observed society
            # IDs as a population. The user's chosen collection still bounds
            # preparation; societies absent from all inputs remain unavailable.
            required_members = set(native_members)
            if vid != response_variable_id and all(
                society_collection(cards[source_id], native_collections) is None
                for source_id in object_source_ids
            ):
                required_members &= {
                    native for source_id in object_source_ids for native in observations[source_id]
                }
            actual_objects = [
                o.object_id for o in product.observations if o.object_id in native_members
            ]
            if code_lineage:
                # The artifact declares its measurement domain explicitly. Outside
                # it no code result exists; retain unavailable cells rather than
                # extrapolating or borrowing the original variable's values.
                required_members &= {o.object_id for o in product.observations}
            if len(set(actual_objects)) != len(actual_objects) or not required_members <= set(
                actual_objects
            ):
                raise ValueError("Derived product does not cover exact original objects")
            for observed in product.observations:
                if observed.object_id not in native_members:
                    continue
                inputs = (observed.raw_record or {}).get("inputs")
                if not isinstance(inputs, dict) or set(inputs) != set(product.input_variable_ids):
                    raise ValueError("Derived observation lacks input provenance")

                # Follow saved direct input products, rather than copying ancestors
                # into every output row. Locate the exact referenced observation.
                def leaves(record, active):
                    identity = record["variable_id"]
                    dependency = products.get(identity)
                    if dependency is None:
                        return [record]
                    if identity in active:
                        raise ValueError("Cyclic saved observation dependencies")
                    matches = [
                        row
                        for row in dependency.observations
                        if row.object_key == record["object_key"]
                        and row.ordinal == record["ordinal"]
                        and row.observation_id == record["observation_id"]
                    ]
                    if len(matches) != 1:
                        raise ValueError(
                            "Derived product does not cover exact original input observations"
                        )
                    nested = (matches[0].raw_record or {}).get("inputs")
                    if not isinstance(nested, dict) or set(nested) != set(
                        dependency.input_variable_ids
                    ):
                        raise ValueError("Derived observation lacks input provenance")
                    return [
                        leaf
                        for rows in nested.values()
                        for row in rows
                        for leaf in leaves(row, active | {identity})
                    ]

                saved = [
                    leaf for rows in inputs.values() for r in rows for leaf in leaves(r, {vid})
                ]
                for source_id in object_source_ids:
                    expected = {
                        ordinal
                        for ordinal, _ in observations[source_id].get(observed.object_id, [])
                    }
                    source_leaves = [r for r in saved if r["variable_id"] == source_id]
                    actual = {r["ordinal"] for r in source_leaves if r["ordinal"] is not None}
                    if (
                        actual != expected
                        or (
                            code_lineage
                            and source_id == product.original_variable_id
                            and not source_leaves
                        )
                        or any(r["object_key"] != observed.object_key for r in source_leaves)
                    ):
                        raise ValueError(
                            "Derived product does not cover exact original input observations"
                        )
        for observed in product.observations:
            _stopped(stop_requested)
            member = native_members.get(observed.object_id)
            if (
                observed.variable_id != vid
                or observed.source != original.database
                or (observed.source_version != original.source_version)
                or (member is not None and observed.object_key != member.object_key)
            ):
                raise ValueError("Derived observation source identity differs")
            if member is None:
                continue
            if observed.status == "usable" and observed.value is None:
                raise ValueError("Usable derived observation requires its saved value")
            if observed.status != "usable" and observed.value is not None:
                raise ValueError("Unavailable derived observation cannot contain a value")
            meaning = interpret_output(
                value=observed.raw_value,
                code=observed.raw_code,
                physical_state=observed.physical_state,
            )
            value = measurement_value(
                card,
                value=observed.raw_value,
                code=observed.raw_code,
                physical_state=observed.physical_state,
                semantic=meaning.semantic,
                interpretations=interpretations[vid],
            )
            status = (
                observed.status
                if observed.raw_value is None
                else (
                    "usable"
                    if value is not None
                    else "undetermined"
                    if meaning.semantic in {"substantive", "uninterpreted"}
                    else meaning.semantic
                )
            )
            observation_details[vid, observed.object_id, observed.ordinal] = dict(
                raw_code=observed.raw_code,
                source_status=status,
                semantic=meaning.semantic,
                physical_state=observed.physical_state,
            )
            observations[vid][observed.object_id].append((observed.ordinal, (value, status)))
        if code_lineage:
            measured = {o.object_id for o in product.observations}
            for native in set(native_members) - measured:
                observations[vid][native].append((None, (None, "transform_undefined")))
    result = project_wide(
        [measurements[v] for v in ordered],
        observations,
        population,
        matching,
        catalog,
        interpretations={identity: interpretations[identity] for identity in ordered},
        execution_input=execution_input,
        derived_products=products,
        source_references=source_references,
        observation_details=observation_details,
        stop_requested=stop_requested,
    )
    FrozenFiles(guards).check()
    catalog.check()
    if read_assets is not None:
        read_assets.check()
    return result


def write_analysis_wide(header, table, directory, *, stop_requested=lambda: False):
    directory = Path(directory)
    _stopped(stop_requested)
    if directory.exists():
        raise FileExistsError(directory)
    if header.columns != table.columns or header.id != key(
        VERSION, wide_identity_payload(header), table.rows
    ):
        raise ValueError("Wide content identity differs")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".analysis-wide-") as tmp:
        stage = Path(tmp) / "wide"
        stage.mkdir()
        (stage / "preparation.json").write_text(header.model_dump_json() + "\n")
        with (stage / "wide.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=[c.name for c in header.columns])
            writer.writeheader()
            for row in table.rows:
                _stopped(stop_requested)
                writer.writerow({k: _encode(v) for k, v in row.items()})
        manifest = dict(
            version=VERSION,
            id=header.id,
            files={n: digest(stage / n) for n in ("preparation.json", "wide.csv")},
        )
        (stage / "manifest.json").write_text(json.dumps(manifest) + "\n")
        _stopped(stop_requested)
        stage.rename(directory)
    return manifest


def read_analysis_wide(directory, *, expected_preparation_id):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest.get("version") != VERSION or manifest.get("id") != expected_preparation_id:
        raise ValueError("Wide preparation identity differs")
    if set(manifest.get("files", {})) != {"preparation.json", "wide.csv"}:
        raise ValueError("Wide artifact set differs")
    guard = FrozenFiles(
        {
            directory / "manifest.json": digest(directory / "manifest.json"),
            **{directory / n: sha for n, sha in manifest["files"].items()},
        }
    )
    header = WideHeader.model_validate_json((directory / "preparation.json").read_text())
    with (directory / "wide.csv").open(newline="") as f:
        csv_rows = csv.DictReader(f, strict=True)
        if csv_rows.fieldnames != [c.name for c in header.columns]:
            raise ValueError("Wide CSV columns differ")
        rows = []
        for r in csv_rows:
            if set(r) != set(csv_rows.fieldnames) or any(v is None for v in r.values()):
                raise ValueError("Wide CSV row width differs")
            rows.append({c.name: _decode(r[c.name], c.datatype) for c in header.columns})
    table = ReadableTable(columns=header.columns, rows=rows)
    if header.id != expected_preparation_id or header.id != key(
        VERSION, wide_identity_payload(header), rows
    ):
        raise ValueError("Wide preparation content differs")
    guard.check()
    return header, table, guard
