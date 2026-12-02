"""Shared original-source example for frozen reads and the current model tests."""

from copy import deepcopy
from types import SimpleNamespace as NS

from grammosaic.data.measurements.models import (
    Category,
    CategoryInterpretation,
    Interpretation,
    MeasurementDefinition,
    SourceBinding,
    ValueDomain,
)
from grammosaic.data.measurements.models import (
    SourceIdentity as MeasurementSourceIdentity,
)
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.analysis_wide import VariableReference
from grammosaic.data.samples.preparation_types import SourceIdentity


def fixture():
    def variable(identifier, database, codes, observations):
        description = MeasurementDefinition(
            id=identifier,
            name=identifier,
            definition="Synthetic fixed source measurement",
            object_kind="language" if database == "grambank" else "society",
            observation_unit="original_language_record"
            if database == "grambank"
            else "original_society_record",
            value_domain=ValueDomain(
                declared_scale="nominal",
                datatype="string",
                categories=[Category(code=k, label=k, description=k) for k in codes],
            ),
            bindings=[
                SourceBinding(
                    source=MeasurementSourceIdentity(source=database, version="synthetic"),
                    table="values",
                    object_fields=["Object_ID"],
                    object_table="objects",
                    object_key_fields=["ID"],
                    value_path=["Value"],
                    code_path=["Code_ID"],
                )
            ],
        )
        interpretation = Interpretation(
            id=identifier + ":reading",
            measurement=content_reference(description),
            author="Synthetic test source",
            statement="Explicit synthetic category meanings",
            basis="Fixture declaration",
            category_rules=[
                CategoryInterpretation(
                    code=k,
                    semantic=v,
                    support="source_declared",
                    basis="Explicit fixture declaration",
                )
                for k, v in codes.items()
            ],
        )
        return NS(
            description=description,
            interpretations=[interpretation],
            source_reference=VariableReference(
                id=identifier,
                database=database,
                source_version="synthetic",
                object_table="objects",
                declared_type="nominal",
                unit=None,
            ),
            records=[
                NS(id=i, object_id=o, value=v, code=c, record={"year": None})
                for i, o, v, c in observations
            ],
        )

    y = variable(
        "Y",
        "grambank",
        {"zero": "substantive", "one": "substantive"},
        [("ya", "a", "0", "zero"), ("yb", "b", "1", "one")],
    )
    x = variable(
        "X",
        "dplace",
        {"first": "substantive", "second": "substantive", "NA": "source_missing"},
        [
            ("x1", "s1", "first", "first"),
            ("x2", "s2", "second", "second"),
            ("x3", "s3", "second", "second"),
            ("x4", "s4", "Missing", "NA"),
        ],
    )
    rows = [
        dict(
            record_id=s,
            language_object_key=language,
            society_object_key=s,
            Y="0" if language == "a" else "1",
            Y__observation_id="y" + language,
            X="Missing" if s == "s4" else ("first" if s == "s1" else "second"),
            X__observation_id="x" + s[-1],
        )
        for language, s in (("a", "s1"), ("a", "s2"), ("b", "s3"), ("b", "s4"))
    ]
    source = NS(
        version="raw-source-fixture",
        id="preparation",
        response_variable_id="Y",
        variables=[y, x],
        rows=rows,
        population=NS(
            id="population",
            languages=[NS(object_id=k, object_key=k) for k in "ab"],
            societies=[NS(object_id="s" + str(k), object_key="s" + str(k)) for k in range(1, 5)],
        ),
        matching=NS(
            id="matching",
            population_id="population",
            societies=[
                NS(
                    society_object_key=r["society_object_key"],
                    language_object_key=r["language_object_key"],
                )
                for r in rows
            ],
        ),
        data_enrichment={
            "catalog_context": {"id": "catalog", "bindings": {"tree_identity": "tree"}}
        },
    )
    context = {
        k: dict(
            object_key=k,
            name=k,
            glottocode="same-code",
            society_collection_id="EA",
            classification={"language_classification_root_code": "F"},
            phylogeny={"reference_id": "family:F", "kind": "family_group"},
            analysis_point={
                "latitude": 0.0,
                "longitude": 0.0,
                "state": "valid",
                "point_role": "language" if k in "ab" else "society",
            },
            native_record={"main_focal_year": 1900},
            area={"area": "A" if k == "s1" else "B", "state": "assigned"},
        )
        for k in ("a", "b", "s1", "s2", "s3", "s4")
    }
    catalog = NS(id="catalog", select=lambda keys: {k: context[k] for k in keys})
    return source, catalog, context


def review_fixture():
    source, catalog, context = fixture()
    source.rules = dict(
        society_collection="EA",
        society_collection_selection="explicit",
        population_id="population",
        matching_id="matching",
    )
    source.population.society_collection_id = "EA"
    source.sources = {
        s: SourceIdentity(snapshot="synthetic", version="synthetic") for s in ("grambank", "dplace")
    }
    header = dict(
        id="catalog",
        version="foundation-analysis-context-v1",
        references=[],
        policy={"id": "synthetic"},
        sources={},
        source_table_content_ids={},
        bindings={"tree_identity": "tree"},
    )
    source.data_enrichment["catalog_context"] = deepcopy(header)
    catalog.header, catalog.check = header, lambda: None
    catalog.by_key = lambda k: deepcopy(context[k])
    # For this shape fixture object_key() is overridden by real generated keys below.
    from grammosaic.data.samples.readable_utils import object_key

    aliases = {}
    for role, members in (
        ("language", source.population.languages),
        ("society", source.population.societies),
    ):
        db = "grambank" if role == "language" else "dplace"
        for o in members:
            old = o.object_key
            new = object_key(db, source.sources[db], "objects", o.object_id)
            aliases[old] = new
            o.object_key = new
            ctx = context.pop(old)
            ctx.update(
                object_key=new,
                source=db,
                object_id=o.object_id,
                native_point=dict(latitude=None, longitude=None, state="missing"),
                exact_tree=dict(
                    language_edge_mapping_state="not_matched", language_edge_tip_id=None
                ),
            )
            ctx["native_record"]["Contribution_ID"] = "EA" if role == "society" else None
            ctx["analysis_point"]["method"] = "synthetic_adopted"
            context[new] = ctx
    for row in source.rows:
        row["language_object_key"] = aliases[row["language_object_key"]]
        row["society_object_key"] = aliases[row["society_object_key"]]
    for m in source.matching.societies:
        m.language_object_key = aliases[m.language_object_key]
        m.society_object_key = aliases[m.society_object_key]
    return source, catalog, context
