"""Read immutable adopted definitions, scientific readings and actual wide inputs."""

import csv
import io
import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Literal

from pydantic import Field, JsonValue, field_validator

from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.analysis_wide import (
    BASE_COLUMNS,
    VERSION,
    read_analysis_wide,
)
from grammosaic.data.samples.foundation_context import open_analysis_context
from grammosaic.data.samples.frozen_groups import unknown_groups, within_groups
from grammosaic.data.samples.frozen_review import FrozenPreparationReader, pointer_part
from grammosaic.data.samples.frozen_review_types import (
    FrozenBinding,
    FrozenLocation,
    GroupScope,
    ReviewModel,
)
from grammosaic.data.samples.measurement_metadata import (
    category_metadata,
    declared_type,
    measurement_unit,
    numeric_measurement,
)
from grammosaic.data.samples.readable_store import _encode
from grammosaic.data.samples.readable_types import ReadableColumn
from grammosaic.data.samples.readable_utils import object_key

PHYLOGENY_COLUMNS = {
    "phylogeny_reference_kind": (
        "Kind of the adopted frozen reference: exact_leaf uses an original EDGE root path, "
        "grafted_leaf uses a synthetic terminal branch and its saved attachment path, "
        "group shares one unit effect within the same reference, and independent has its own "
        "unit effect apart from other references. Group and independent references have no "
        "EDGE branches. Null means no resolved frozen kind."
    ),
    "phylogeny_match_kind": (
        "Frozen language-to-reference match. parent_language_reference denotes a dialect "
        "using its parent language's reference and therefore the same effect. Consult "
        "phylogeny_reference_kind for the underlying numerical reference."
    ),
}


class WideQuery(ReviewModel):
    variable_ids: list[str] | None = None
    scope: GroupScope = Field(
        default_factory=GroupScope,
        description=(
            "Restrictions within the original frozen rows. Omit or use null for the saved range."
        ),
    )

    @field_validator("scope", mode="before", json_schema_input_type=GroupScope | None)
    @classmethod
    def default_to_frozen_range(cls, scope):
        return GroupScope() if scope is None else scope


class WidePage(ReviewModel):
    availability_version: Literal["variable-value-availability-v1"] = (
        "variable-value-availability-v1"
    )
    preparation_id: str
    query: WideQuery
    total: int
    offset: int
    limit: int
    next_offset: int | None
    rows: list[dict[str, JsonValue]]


class WidePhylogenyCoverage(ReviewModel):
    denominator: int
    tree_languages: int
    by_reference_kind: dict[str, int]
    by_match_kind: dict[str, int]
    counting_unit: Literal["distinct_prepared_language"] = "distinct_prepared_language"
    distinct_reference_ids_by_kind: dict[str, int] | None = None


class WideSummary(ReviewModel):
    preparation_id: str
    query: WideQuery
    reference_languages: int
    languages: int
    societies: int
    wide_rows: int
    paired_languages: int
    no_pair_languages: int
    variable_coverage: dict[str, dict[str, JsonValue]]
    joint_patterns: list[dict[str, JsonValue]]
    family_languages: dict[str, int]
    area_societies: dict[str, int]
    sample_languages: int | None
    sample_pairs: int | None
    mixed_languages: int | None
    issues: list[dict[str, JsonValue]]
    phylogeny_coverage: WidePhylogenyCoverage | None = None
    denominator: str = (
        "Distinct language records with a usable Y observation, then restricted by the query "
        "scope. Y availability is therefore conditional on entry into this prepared table; "
        "it does not measure Y missingness in the original language database."
    )


class AnalysisWideReader(FrozenPreparationReader):
    """Read only frozen preparation content and its immutable adopted object catalog."""

    is_analysis_wide = True

    @classmethod
    def open(cls, directory, catalog_path, *, expected_preparation_id):
        header, table, guard = read_analysis_wide(
            directory, expected_preparation_id=expected_preparation_id
        )
        catalog = open_analysis_context(
            Path(catalog_path), expected_id=header.catalog_context_id
        )
        result = cls(header, table, [header.measurements[v.id] for v in header.variables], catalog)
        result.directory, result._guard = Path(directory), guard
        result.check()
        return result

    def __init__(self, header, table, definitions, catalog):
        self.header, self.table, self.catalog = (
            header.model_copy(deep=True),
            table.model_copy(deep=True),
            catalog,
        )
        header = self.header
        self._guard = None
        self._contexts = {}
        if catalog.id != header.catalog_context_id or [c.id for c in definitions] != [
            v.id for v in header.variables
        ]:
            raise ValueError("Wide measurement definitions or original catalog identity differs")
        for c, v in zip(definitions, header.variables, strict=True):
            if content_reference(c) != content_reference(header.measurements[v.id]):
                raise ValueError("Variable differs from its frozen adopted measurement definition")
            if c.object_kind != ("society" if v.database == "dplace" else "language"):
                raise ValueError("Measurement object kind differs from original source anchor")
            if (declared_type(c), measurement_unit(c)) != (v.declared_type, v.unit):
                raise ValueError("Variable type/unit differs")
        for database in {v.database for v in header.variables}:
            if catalog.header.get("sources", {}).get(database) != header.sources[
                database
            ].model_dump(mode="json"):
                raise ValueError("Catalog and wide source versions differ")
        definitions = [header.measurements[reference.id] for reference in header.variables]
        self._variables = {
            c.id: NS(
                description=c,
                records=[],
                source_reference=v,
                interpretations=header.interpretations[c.id],
            )
            for c, v in zip(definitions, header.variables, strict=True)
        }
        self._cell_rows = {}
        self._binding = FrozenBinding(
            source_preparation_id=header.id,
            source_version=VERSION,
            population_id=header.population_id,
            matching_id=header.matching_id,
            catalog_context_id=header.catalog_context_id,
            request=dict(
                mode="explicit" if header.society_collection_id else "not_applicable",
                society_collection_id=header.society_collection_id,
            ),
            actual_society_collection_id=header.society_collection_id,
            actual_society_collection_name=None,
            selection_method="explicit" if header.society_collection_id else "not_applicable",
            state="verified",
            evidence=[],
            issues=[],
        )
        ysource = self._variables[header.response_variable_id].source_reference
        societies, languages, assignment, rows = {}, {}, {}, []
        language_keys, society_keys = {}, {}
        for ri, row in enumerate(table.rows):
            lid, sid = row["language_id"], row["society_id"]
            for c in definitions:
                native = lid if c.object_kind == "language" else sid
                self._cell_rows.setdefault((c.id, native), ri)
            if lid not in language_keys:
                language_keys[lid] = header.object_keys.get("language", {}).get(lid) or object_key(
                    ysource.database, header.sources[ysource.database], ysource.object_table, lid
                )
                lk = language_keys[lid]
                languages[lk] = NS(object_key=lk, object_id=lid)
            lk = language_keys[lid]
            sk = None
            if sid is not None:
                if header.society_object_table is None:
                    raise ValueError("Paired rows require the original society table")
                if sid not in society_keys:
                    society_keys[sid] = header.object_keys.get("society", {}).get(
                        sid
                    ) or object_key(
                        "dplace", header.sources["dplace"], header.society_object_table, sid
                    )
                    sk = society_keys[sid]
                    societies[sk] = NS(object_key=sk, object_id=sid)
                sk = society_keys[sid]
                if sk in assignment and assignment[sk] != lk:
                    raise ValueError("Society assigned to more than one language")
                assignment[sk] = lk
            rows.append(
                dict(
                    row,
                    record_id=row["row_id"],
                    language_object_key=lk,
                    society_object_key=sk,
                    correspondence_ids=json.loads(row.get("correspondence_ids", "[]")),
                )
            )
        if len(languages) != header.language_count or len({r["row_id"] for r in rows}) != len(rows):
            raise ValueError("Wide language or row count differs")
        context = catalog.select([*languages, *societies])
        codes = {
            c.id: {
                e["code_id"]
                for e in category_metadata(c, self._variables[c.id].interpretations)
                if e["semantic"] == "substantive"
            }
            for c in definitions
        }
        for row in rows:
            lo = context[row["language_object_key"]]
            so = context[row["society_object_key"]] if row["society_object_key"] else None
            if so is not None and so["society_collection_id"] != header.society_collection_id:
                raise ValueError("Wide society collection differs from adopted directory")
            expected = {
                "language_name": lo.get("name"),
                "family_root": lo.get("classification", {}).get(
                    "language_classification_root_code"
                ),
                "phylogeny_reference": lo.get("phylogeny", {}).get("reference_id"),
                "language_latitude": lo.get("analysis_point", {}).get("latitude"),
                "language_longitude": lo.get("analysis_point", {}).get("longitude"),
                "society_name": so.get("name") if so else None,
                "society_latitude": so.get("analysis_point", {}).get("latitude") if so else None,
                "society_longitude": so.get("analysis_point", {}).get("longitude") if so else None,
                "society_area": so.get("area", {}).get("area") if so else None,
            }
            for col, value in expected.items():
                if col.endswith(("latitude", "longitude")) and value is not None:
                    value = float(value)
                if row[col] != value:
                    raise ValueError("Wide adopted context differs from its original catalog")
            if not isinstance(row[header.response_variable_id], str):
                raise ValueError("Effective Y must retain an original categorical code")
            from grammosaic.data.measurements.selection import selected_code

            y_adoption = next(
                a
                for a in header.execution_input.materials
                if a.measurement.id == header.response_variable_id
            )
            y_code = (
                json.loads(row[header.response_variable_id + "__raw_code"])
                if row.get(header.response_variable_id + "__raw_code") is not None
                else row[header.response_variable_id]
            )
            if not selected_code(y_code, y_adoption.included_codes):
                raise ValueError("Effective Y lies outside frozen category selection")
            if row[header.response_variable_id] not in codes[header.response_variable_id]:
                raise ValueError("Y is not a source-substantive original code")
            for c in definitions[1:]:
                status, value = row[c.id + "__status"], row[c.id]
                allowed = {
                    "usable",
                    "outside_category_selection",
                    "transform_undefined",
                    "no_pair",
                    "no_observation",
                    "null_value",
                    "empty_value",
                    "source_missing",
                    "unknown",
                    "not_applicable",
                    "uncertain",
                    "mixed",
                    "undetermined",
                }
                adoption = next(
                    a for a in header.execution_input.materials if a.measurement.id == c.id
                )
                if adoption.included_codes is not None and (
                    c.object_kind == "language" or row["society_id"] is not None
                ):
                    raw = row.get(c.id + "__raw_code")
                    code = json.loads(raw) if raw is not None else None
                    selected = selected_code(code, adoption.included_codes)
                    if status == "usable" and not selected:
                        raise ValueError("Usable X lies outside frozen category selection")
                    if status == "outside_category_selection" and (
                        selected or row.get(c.id + "__source_status") != "usable"
                    ):
                        raise ValueError("Category exclusion differs from original usable code")
                if status not in allowed or (
                    (c.object_kind == "society" and row["society_id"] is None)
                    != (status == "no_pair")
                ):
                    raise ValueError("X status conflicts with its original pairing")
                if status != "usable" and value is not None:
                    raise ValueError("Unavailable X cannot contain a substituted value")
                if (
                    status == "usable"
                    and not numeric_measurement(c, self._variables[c.id].interpretations)
                    and value not in codes[c.id]
                ):
                    raise ValueError("X is not a source-substantive original code")
        self._contexts = context
        self._language_glottocodes = {
            o.object_id: context[k].get("glottocode") for k, o in languages.items()
        }
        reference_kinds = {
            r["reference_id"]: r["kind"] for r in catalog.header.get("references", [])
        }
        self._language_phylogeny = {}
        for key, language in languages.items():
            phylogeny = context[key].get("phylogeny") or {}
            self._language_phylogeny[language.object_id] = {
                "phylogeny_reference_kind": reference_kinds.get(phylogeny.get("reference_id")),
                "phylogeny_match_kind": phylogeny.get("match_kind"),
            }
        self.source = NS(
            id=header.id,
            version=VERSION,
            response_variable_id=header.response_variable_id,
            rows=rows,
            variables=list(self._variables.values()),
            sources=header.sources,
            population=NS(
                id=header.population_id,
                languages=list(languages.values()),
                societies=list(societies.values()),
            ),
            matching=NS(
                id=header.matching_id,
                societies=[
                    NS(language_object_key=lk, society_object_key=sk)
                    for sk, lk in assignment.items()
                ],
            ),
            data_enrichment={"catalog_context": catalog.header},
            derived_products=header.derived_products,
            execution_input=header.execution_input,
        )
        self.check()

    def cell_location(self, variable_id, native_id):
        return self.location(
            f"/rows/{self._cell_rows[variable_id, native_id]}/{pointer_part(variable_id)}"
        )

    def schema(self):
        from .value_availability import VERSION as availability_version

        self.check()
        yid = self.header.response_variable_id
        columns = list(self.header.columns)
        columns.extend(ReadableColumn(name=name, datatype="string") for name in PHYLOGENY_COLUMNS)
        columns.append(ReadableColumn(name=yid + "__status", datatype="string"))
        columns.extend(
            ReadableColumn(name=v.id + "__usable", datatype="boolean")
            for v in self.header.variables
        )
        columns.extend(
            ReadableColumn(name=n, datatype=t)
            for n, t in (
                ("__common_usable", "boolean"),
                ("__contribution_eligible", "boolean"),
                ("__language_eligible", "boolean"),
                ("__language_inclusion", "string"),
            )
        )
        return dict(
            version=VERSION,
            availability_version=availability_version,
            preparation_id=self.header.id,
            response_variable_id=yid,
            sources={
                name: identity.model_dump(mode="json")
                for name, identity in self.header.sources.items()
            },
            population_id=self.header.population_id,
            matching_id=self.header.matching_id,
            society_collection_id=self.header.society_collection_id,
            y_rule=self.header.y_rule,
            variables=[
                dict(
                    v.model_dump(mode="json"),
                    value_column=v.id,
                    source_status_column=v.id + "__status",
                    usable_column=v.id + "__usable",
                )
                for v in self.header.variables
            ],
            measurement_readings={
                identity: {
                    "measurement_ref": content_reference(definition).model_dump(mode="json"),
                    "interpretation_refs": [
                        content_reference(value).model_dump(mode="json")
                        for value in self.header.interpretations[identity]
                    ],
                    "definition_source": self.location(
                        f"/measurements/{pointer_part(identity)}"
                    ).model_dump(mode="json"),
                    "interpretations_source": self.location(
                        f"/interpretations/{pointer_part(identity)}"
                    ).model_dump(mode="json"),
                }
                for identity, definition in self.header.measurements.items()
            },
            execution_input=self.header.execution_input.model_dump(mode="json"),
            scope_exclusions={
                side: [value.model_dump(mode="json") for value in values]
                for side, values in self.header.scope_exclusions.items()
            },
            derived_measurements={
                identity: {
                    **product.model_dump(
                        mode="json",
                        exclude={"observations", "estimation_members", "application_members"},
                    ),
                    "source": self.location(
                        f"/derived_products/{pointer_part(identity)}"
                    ).model_dump(mode="json"),
                }
                for identity, product in self.header.derived_products.items()
            },
            columns=[c.model_dump(mode="json") for c in columns],
            stored_columns=[c.model_dump(mode="json") for c in self.header.columns],
            column_sources={
                "society_area": (
                    "Frozen Area of the matched society object at preparation. Null when no "
                    "society or no assignment is available. The language endpoint has its own "
                    "coordinates; its Area is not substituted in this column."
                ),
                "family_root": "Frozen classification root of the language endpoint.",
                "phylogeny_reference": (
                    "Adopted numerical reference ID. When BM is enabled, identical references "
                    "share an effect. Tree-path covariance is shared root-path length divided "
                    "by the geometric mean of the two root-to-reference lengths. Read the "
                    "reference IDs in frozen rows (data.wide_page or the preparation CSV). "
                    "For installed reference paths, use data.connections kind=phylogeny "
                    "with those explicit reference_ids and verify provenance."
                ),
                **PHYLOGENY_COLUMNS,
            },
        )

    def availability(self, query=None):
        from .value_availability import review_value_availability

        return review_value_availability(self, query)

    def classification_topology(self, query=None, *, language_ids=None):
        from .classification_topology import read_classification_topology

        return read_classification_topology(
            self, query, language_ids=language_ids
        )

    def _annotated_rows(self, query, ids, rows, *, review=None):
        review = self.availability(query) if review is None else review
        pairs = {(p.language_id, p.society_id): p for p in review.pairs}
        languages = {language.language_id: language for language in review.languages}
        result = []
        for row in rows:
            pair, language = (
                pairs[row["language_id"], row["society_id"]],
                languages[row["language_id"]],
            )
            annotated = dict(row, **self._language_phylogeny[row["language_id"]])
            for vid in ids:
                annotated[vid + "__status"] = (
                    "usable" if vid == self.header.response_variable_id else row[vid + "__status"]
                )
                annotated[vid + "__usable"] = pair.cells[vid].usable
            annotated.update(
                __common_usable=pair.common_usable,
                __contribution_eligible=pair.contribution_eligible,
                __language_eligible=language.eligible,
                __language_inclusion=language.inclusion,
            )
            result.append(annotated)
        return result

    def export_csv(self, query=None):
        query, ids, rows = self.selected_rows(query)
        cols = [c["name"] for c in self.schema()["columns"]]
        cols = [
            name
            for name in cols
            if name in BASE_COLUMNS
            or name == "correspondence_ids"
            or name in PHYLOGENY_COLUMNS
            or name in ids
            or any(
                name == vid + suffix
                for vid in ids
                for suffix in (
                    "__status",
                    "__usable",
                    "__transform_reason",
                    "__raw_code",
                    "__source_status",
                    "__semantic",
                    "__physical_state",
                    "__observation_ordinal",
                )
            )
            or name.startswith("__")
        ]
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=cols)
        writer.writeheader()
        for row in self._annotated_rows(query, ids, rows):
            writer.writerow({k: _encode(row[k]) for k in cols})
        self.check()
        return stream.getvalue()

    def read_location(self, location):
        """Only actual wide cells and shared variable descriptions; no record reconstruction."""
        location = FrozenLocation.model_validate(location)
        self.check()
        if location.source_preparation_id != self.header.id:
            raise ValueError("Location belongs to another preparation")
        parts = [s.replace("~1", "/").replace("~0", "~") for s in location.pointer[1:].split("/")]
        if location.artifact == "catalog":
            if (
                location.catalog_context_id != self.catalog.id
                or len(parts) < 2
                or parts[0] != "objects"
            ):
                raise ValueError("Source location differs from the bound catalog")
            value = self.catalog.by_key(parts[1])
            for part in parts[2:]:
                value = value[int(part)] if isinstance(value, list) else value[part]
            self.check()
            return deepcopy(value)
        if location.catalog_context_id is not None:
            raise ValueError("Wide source location cannot claim a catalog identity")
        if parts[0] == "rows":
            value = self.table.rows
        elif parts[0] in {
            "derived_products",
            "measurements",
            "interpretations",
            "execution_input",
            "variables",
            "scope_exclusions",
        }:
            value = self.header.model_dump(mode="json")[parts[0]]
        else:
            raise ValueError("Detailed record sources are unavailable for this format")
        for part in parts[1:]:
            value = value[int(part)] if isinstance(value, list) else value[part]
        return deepcopy(value)

    def selected_rows(self, query=None):
        query = (
            WideQuery() if query is None else WideQuery.model_validate(query).model_copy(deep=True)
        )
        ids = query.variable_ids if query.variable_ids is not None else list(self._variables)
        if len(ids) != len(set(ids)) or any(v not in self._variables for v in ids):
            raise ValueError("Unknown or repeated selected variable")
        ids = [
            self.header.response_variable_id,
            *sorted(v for v in ids if v != self.header.response_variable_id),
        ]
        query.variable_ids = ids
        options = self.options(list(self._variables))
        if any(unknown_groups(query.scope, options.groups).values()):
            raise ValueError("Unknown group in original effective-Y wide table")
        rows = [
            r
            for r in self.table.rows
            if within_groups(
                query.scope,
                r["family_root"],
                r["society_area"],
                self._language_glottocodes.get(r["language_id"]),
            )
        ]
        self.check()
        return query, ids, rows

    def map_rows(self, query=None, *, availability):
        """Complete map scope, annotated with the same operation's availability."""
        query, ids, rows = self.selected_rows(query)
        if (
            availability.query != query
            or availability.binding.source_preparation_id != self.header.id
        ):
            raise ValueError("Map availability differs from selected preparation/query")
        return self._project_rows(self._annotated_rows(query, ids, rows, review=availability), ids)

    @staticmethod
    def _project_rows(rows, ids):
        cols = (
            set(BASE_COLUMNS)
            | {"correspondence_ids"}
            | set(PHYLOGENY_COLUMNS)
            | set(ids)
            | {
                v + suffix
                for v in ids
                for suffix in (
                    "__status",
                    "__usable",
                    "__transform_reason",
                    "__raw_code",
                    "__source_status",
                    "__semantic",
                    "__physical_state",
                    "__observation_ordinal",
                )
            }
            | {
                "__common_usable",
                "__contribution_eligible",
                "__language_eligible",
                "__language_inclusion",
            }
        )
        return [{k: v for k, v in row.items() if k in cols} for row in rows]

    def page(self, query=None, *, offset=0, limit=50):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Nonnegative offset and limit 1..500 required")
        query, ids, rows = self.selected_rows(query)
        # Language state is computed over every selected pair, before slicing this page.
        annotated = self._annotated_rows(query, ids, rows)
        selected = self._project_rows(annotated[offset : offset + limit], ids)
        return WidePage(
            preparation_id=self.header.id,
            query=query,
            total=len(rows),
            offset=offset,
            limit=limit,
            next_offset=offset + len(selected) if offset + len(selected) < len(rows) else None,
            rows=deepcopy(selected),
        )

    def summary(self, query=None):
        query, ids, rows = self.selected_rows(query)
        languages = {r["language_id"] for r in rows}
        societies = {r["society_id"] for r in rows if r["society_id"] is not None}
        pairs = defaultdict(list)
        for r in rows:
            if r["society_id"] is not None:
                pairs[r["language_id"], r["society_id"]].append(r)
        coverage = {}
        yid = self.header.response_variable_id
        for vid in ids:
            unit = (
                "language"
                if self._variables[vid].description.object_kind == "language"
                else "paired_society"
            )
            states = defaultdict(set)
            for r in rows:
                obj = r["language_id"] if unit == "language" else r["society_id"]
                if obj is not None:
                    states[obj].add("usable" if vid == yid else r[vid + "__status"])
            counts = Counter(s for values in states.values() for s in values)
            coverage[vid] = dict(
                unit=unit,
                denominator=len(states),
                usable=counts["usable"],
                states=dict(counts),
                state_counts_can_overlap=True,
            )
        patterns = Counter()
        for group in pairs.values():
            pattern = tuple(
                (
                    vid,
                    tuple(sorted({"usable" if vid == yid else r[vid + "__status"] for r in group})),
                )
                for vid in ids
            )
            patterns[pattern] += 1
        family = Counter(
            r["family_root"] or "unknown" for r in {r["language_id"]: r for r in rows}.values()
        )
        area = Counter(
            r["society_area"] or "unknown"
            for r in {r["society_id"]: r for r in rows if r["society_id"] is not None}.values()
        )
        reference_kinds = Counter(
            self._language_phylogeny[lid]["phylogeny_reference_kind"] or "unresolved"
            for lid in languages
        )
        match_kinds = Counter(
            self._language_phylogeny[lid]["phylogeny_match_kind"] or "unresolved"
            for lid in languages
        )
        distinct_references = defaultdict(set)
        for row in rows:
            reference_id = row["phylogeny_reference"]
            if reference_id is not None:
                kind = self._language_phylogeny[row["language_id"]]["phylogeny_reference_kind"]
                distinct_references[kind or "unresolved"].add(reference_id)
        return WideSummary(
            preparation_id=self.header.id,
            query=query,
            reference_languages=self.header.language_count,
            languages=len(languages),
            societies=len(societies),
            wide_rows=len(rows),
            paired_languages=len({k[0] for k in pairs}),
            no_pair_languages=len(languages - {k[0] for k in pairs}),
            variable_coverage=coverage,
            joint_patterns=[
                dict(variable_states={v: list(s) for v, s in p}, pairs=n, denominator=len(pairs))
                for p, n in sorted(patterns.items())
            ],
            family_languages=dict(family),
            area_societies=dict(area),
            sample_languages=None,
            sample_pairs=None,
            mixed_languages=None,
            issues=[],
            phylogeny_coverage=WidePhylogenyCoverage(
                denominator=len(languages),
                tree_languages=reference_kinds["exact_leaf"] + reference_kinds["grafted_leaf"],
                by_reference_kind=dict(sorted(reference_kinds.items())),
                by_match_kind=dict(sorted(match_kinds.items())),
                distinct_reference_ids_by_kind={
                    kind: len(ids) for kind, ids in sorted(distinct_references.items())
                },
            ),
        )
