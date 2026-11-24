"""Small source-shaped fixture; never installed as real evidence or an owned research."""

from copy import deepcopy
from types import SimpleNamespace as NS

from grammosaic.data.measurements.models import (
    Adoption,
    Category,
    ExecutionInput,
    MeasurementDefinition,
    SourceBinding,
    SourceIdentity,
    ValueDomain,
)
from grammosaic.data.measurements.semantics import (
    compile_value_interpretation,
    default_interpretation,
)
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.analysis_wide import VariableReference
from grammosaic.data.samples.frozen_review_types import GroupScope
from grammosaic.data.samples.readable_utils import object_key
from grammosaic.modeling.methods import additive_contracts as c
from tests.fixtures.modeling.frozen_source import review_fixture


def _json(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, NS):
        return {k: _json(v) for k, v in vars(value).items() if not callable(v)}
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    return value


class FixtureSource(NS):
    def model_dump(self, *, mode="json", include=None):
        return {
            k: _json(v)
            for k, v in vars(self).items()
            if not callable(v) and (include is None or k in include)
        }


class FixtureObservation(NS):
    def model_copy(self, *, deep=False, update=None):
        values = deepcopy(vars(self)) if deep else dict(vars(self))
        values.update(update or {})
        return type(self)(**values)


def fixture(kinds=("nominal", "continuous", "ordinal"), *, numeric_strings=False):
    source, catalog, context = review_fixture()
    source = FixtureSource(**vars(source))
    language_template = deepcopy(context[source.population.languages[0].object_key])
    language_ids = ["a", "b", *[f"language{i}" for i in range(2, 8)]]
    source.population.languages = []
    for native in language_ids:
        key = object_key("grambank", source.sources["grambank"], "objects", native)
        source.population.languages.append(NS(object_key=key, object_id=native))
        context[key] = {**deepcopy(language_template), "object_key": key, "object_id": native}
    language_keys = [o.object_key for o in source.population.languages]
    template = deepcopy(next(o for o in context.values() if o["source"] == "dplace"))
    for key in [k for k, o in context.items() if o["source"] == "dplace"]:
        del context[key]
    societies = []
    for i in range(16):
        sid = f"s{i + 1}"
        key = object_key("dplace", source.sources["dplace"], "objects", sid)
        societies.append(NS(object_key=key, object_id=sid, table="objects"))
        obj = deepcopy(template)
        obj.update(object_key=key, object_id=sid, name=sid)
        obj["analysis_point"].update(latitude=-45.0 + 5 * i, longitude=-135.0 + 16 * i)
        obj["area"]["area"] = "A" if i % 2 else "B"
        context[key] = obj
    source.population.societies = societies
    source.matching.societies = [
        NS(society_object_key=o.object_key, language_object_key=language_keys[i % 8])
        for i, o in enumerate(societies)
    ]
    source.rows = [
        dict(
            record_id=f"row{i}",
            language_object_key=language_keys[i % 8],
            society_object_key=o.object_key,
            Y="0" if i % 8 < 4 else "1",
            Y__observation_id="ya" if i < 8 else "yb",
            correspondence_ids=[f"match{i}"],
        )
        for i, o in enumerate(societies)
    ]
    catalog.header["source_table_content_ids"] = {
        "glottolog": {"languoids": "synthetic-classification"}
    }
    source.data_enrichment["catalog_context"] = deepcopy(catalog.header)

    def card(vid, db, kind, codes):
        return MeasurementDefinition(
            id=vid,
            name=vid,
            definition="Synthetic fixture only",
            object_kind="language" if db == "grambank" else "society",
            observation_unit="original_language_record"
            if db == "grambank"
            else "original_society_record",
            value_domain=ValueDomain(
                declared_scale=kind,
                datatype="number" if kind == "continuous" else "string",
                unit="units" if kind == "continuous" else None,
                categories=[
                    Category(code=c["ID"], label=c.get("Name"), description=c.get("Description"))
                    for c in codes
                ],
            ),
            bindings=[
                SourceBinding(
                    source=SourceIdentity(source=db, version="synthetic"),
                    table="values",
                    object_fields=["Object_ID"],
                    object_table="objects",
                    object_key_fields=["ID"],
                    value_path=["Value"],
                    code_path=["Code_ID"],
                )
            ],
        )

    def observation(vid, native_id, value, code, ordinal):
        return FixtureObservation(
            id=f"{vid}:{native_id}",
            table="values",
            ordinal=ordinal,
            source_id=None,
            object_id=native_id,
            glottocode=None,
            value=value,
            value_present=True,
            code=code,
            record=dict(Value=value, Code_ID=code, year=None),
            object=None,
        )

    ycard = card(
        "Y",
        "grambank",
        "binary",
        [
            dict(ID="zero", Name="absent", Description="absent"),
            dict(ID="one", Name="present", Description="present"),
        ],
    )
    source.variables = [
        NS(
            description=ycard,
            interpretations=[default_interpretation(ycard)],
            source_reference=VariableReference(
                id=ycard.id,
                database="grambank",
                source_version="synthetic",
                object_table="objects",
                declared_type="binary",
                unit=None,
            ),
            records=[
                observation("Y", native, "0" if i < 4 else "1", "zero" if i < 4 else "one", i + 1)
                for i, native in enumerate(language_ids)
            ],
        )
    ]
    for i, row in enumerate(source.rows):
        row["Y__observation_id"] = "Y:" + language_ids[i % 8]
    terms = []
    for j, kind in enumerate(kinds):
        vid = f"X{j + 1}"
        codes = (
            []
            if kind == "continuous"
            else [
                dict(ID="first", Name="first", Description="First category"),
                dict(ID="second", Name="second", Description="Second category"),
                dict(ID="NA", Name="missing data", Description="missing data"),
            ]
        )
        description = card(vid, "dplace", kind, codes)
        records = []
        for i, society in enumerate(societies):
            code = None if kind == "continuous" else "first" if (i // (2**j)) % 2 == 0 else "second"
            value = float((i + 1) ** (j + 1)) if kind == "continuous" else code
            if kind == "continuous" and numeric_strings:
                value = str(value)
            obs = observation(vid, society.object_id, value, code, i + 1)
            records.append(obs)
            source.rows[i].update({vid: value, vid + "__observation_id": obs.id})
        source.variables.append(
            NS(
                description=description,
                records=records,
                interpretations=[default_interpretation(description)],
                source_reference=VariableReference(
                    id=description.id,
                    database="dplace",
                    source_version="synthetic",
                    object_table="objects",
                    declared_type=kind,
                    unit=description.value_domain.unit,
                ),
            )
        )

        def location(pointer):
            return dict(source_preparation_id=source.id, artifact="preparation", pointer=pointer)

        term = dict(
            variable_id=vid,
            kind=kind,
            label=vid,
            source_declared_type=kind,
            source=location(f"/measurements/{vid}"),
            representation_reason="Explicit synthetic representation only",
        )
        if kind == "continuous":
            term.update(
                unit="units",
                scale=dict(kind="language_weighted_sd"),
                prior=dict(center=0.0, sd=1.0),
            )
        else:
            term.update(
                levels=[
                    dict(
                        code_id=code["ID"],
                        label=code["Name"],
                        source=location(f"/measurements/{vid}/value_domain/categories/{i}"),
                    )
                    for i, code in enumerate(codes[:2])
                ],
                prior=dict(pairwise_log_odds_sd=1.0),
            )
            if kind == "ordinal":
                term.update(
                    ordered_code_ids=["second", "first"],
                    order_source=location(f"/measurements/{vid}/value_domain"),
                )
        terms.append(term)
    spec = c.Specification(
        source_preparation_id=source.id,
        y_id="Y",
        y_codes={"zero": 0, "one": 1},
        society_collection_id="EA",
        terms=terms,
        intercept_prior=dict(center=0.0, sd=1.5),
        scope=dict(family_roots=None, society_areas=None),
        parameters=dict(
            phylogeny=dict(sigma=1.0, probability=0.05),
            spatial=dict(
                range_km=1000.0,
                range_probability=0.5,
                sigma=1.0,
                sigma_probability=0.05,
                mesh_globe=1,
            ),
        ),
    )
    return source, catalog, spec, context


def reader_and_spec(kinds=("nominal", "continuous", "ordinal"), **kwargs):
    source, catalog, spec, _ = fixture(kinds, **kwargs)
    return prepared(source, catalog, spec)


COMBINATIONS = [
    ["continuous"],
    ["nominal"],
    ["nominal", "nominal"],
    ["continuous", "continuous", "continuous"],
    ["nominal", "continuous", "continuous"],
    ["ordinal", "nominal", "continuous"],
]


def slim(
    source, catalog, *, research_id="synthetic-research", execution_id="synthetic-preparation"
):
    from grammosaic.data.samples.analysis_wide import project_wide
    from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader

    cards = [v.description for v in source.variables]
    from grammosaic.data.exploration.measurement_reading import measurement_value

    observations = {}
    for var in source.variables:
        by_native = {}
        read = compile_value_interpretation(var.description, var.interpretations)
        for i, o in enumerate(var.records):
            physical = "null" if o.value is None else "empty" if o.value == "" else "present"
            meaning = read(value=o.value, code=o.code, physical_state=physical)
            value = measurement_value(
                var.description,
                value=o.value,
                code=o.code,
                physical_state=physical,
                semantic=meaning.semantic,
            )
            status = (
                "usable"
                if value is not None
                else "undetermined"
                if meaning.semantic in {"uninterpreted", "substantive"}
                else meaning.semantic
            )
            by_native.setdefault(o.object_id, []).append((i, (value, status)))
        observations[var.description.id] = by_native
    population = NS(
        id=source.population.id,
        sources=source.sources,
        language_source=source.variables[0].source_reference.database,
        society_collection_id="EA",
        languages=source.population.languages,
        societies=source.population.societies,
    )
    matching = NS(
        id=source.matching.id, population_id=population.id, societies=source.matching.societies
    )
    catalog.header["sources"] = {k: v.model_dump(mode="json") for k, v in source.sources.items()}
    interpretations = {v.description.id: v.interpretations for v in source.variables}
    execution = ExecutionInput(
        research_id=research_id,
        execution_id=execution_id,
        parameters={"scope": GroupScope().model_dump(mode="json")},
        materials=[
            Adoption(
                research_id=research_id,
                material_id=v.description.id,
                measurement=content_reference(v.description),
                interpretations=[content_reference(i) for i in v.interpretations],
                scope={},
            )
            for v in source.variables
        ],
    )
    header, table = project_wide(
        cards,
        observations,
        population,
        matching,
        catalog,
        interpretations=interpretations,
        execution_input=execution,
        source_references={v.description.id: v.source_reference for v in source.variables},
    )
    return AnalysisWideReader(header, table, cards, catalog)


def rebind(spec, reader):
    from grammosaic.data.samples.frozen_review import pointer_part

    spec = spec.model_copy(deep=True)
    spec.source_preparation_id = reader.source.id
    for term in spec.terms:
        path = f"/measurements/{pointer_part(term.variable_id)}"
        term.source = reader.location(path)
        if hasattr(term, "levels"):
            for j, level in enumerate(term.levels):
                level.source = reader.location(f"{path}/value_domain/categories/{j}")
        if hasattr(term, "order_source") and term.order_source is not None:
            term.order_source = reader.location(f"{path}/value_domain/categories")
    return spec


def prepared(source, catalog, spec):
    reader = slim(source, catalog)
    return reader, rebind(spec, reader)
