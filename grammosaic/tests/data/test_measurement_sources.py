import json
import sqlite3

import pytest

from grammosaic.data.measurements.models import (
    Adoption,
    Interpretation,
    MeasurementDefinition,
    SourceBinding,
    SourceLocation,
    ValueDomain,
)
from grammosaic.data.measurements.source import MeasurementSource
from grammosaic.data.measurements.store import MeasurementStore
from grammosaic.data.sources.database import SourceDatabase
from tests.fixtures.data.legacy_store import Store


def schema(role, **columns):
    result = {
        "dc:conformsTo": "http://cldf.clld.org/v1.0/terms.rdf#" + role,
        "tableSchema": {
            "columns": [
                {"name": name, "propertyUrl": "http://cldf.clld.org/v1.0/terms.rdf#" + term}
                for term, name in columns.items()
            ]
        },
    }

    targets = {
        "parameterReference": ("parameters", "key"),
        "languageReference": ("objects", "key"),
        "codeReference": ("codes", "key"),
    }
    result["tableSchema"]["foreignKeys"] = [
        {
            "columnReference": name,
            "reference": {"resource": targets[term][0], "columnReference": targets[term][1]},
        }
        for term, name in columns.items()
        if term in targets
    ]
    return result


@pytest.fixture
def source(tmp_path):
    store = Store(tmp_path / "records.sqlite")
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation', ?)",
        (json.dumps({"database": "extra", "provenance": {"version": "v1"}}),),
    )
    store.table("objects", [], schema("LanguageTable", id="key"))
    store.table(
        "parameters",
        [
            {
                "key": "p",
                "title": "Don't know",
                "text": "Original definition",
                "Unit": "months",
                "Scale": "ordinal",
            }
        ],
        schema("ParameterTable", id="key", name="title", description="text"),
    )
    store.table(
        "codes",
        [
            {"key": "?", "parameter": "p", "title": "Unknown"},
            {"key": "?", "parameter": "p", "title": "Repeated"},
        ],
        schema("CodeTable", id="key", parameterReference="parameter", name="title"),
    )
    store.table(
        "values",
        [
            {"ID": "repeat", "parameter": "p", "language": "a", "value": None, "code": "?"},
            {"ID": "repeat", "parameter": "p", "language": "a", "code": "?"},
            {"parameter": "p", "language": "b", "value": "", "code": "?"},
        ],
        schema(
            "ValueTable",
            parameterReference="parameter",
            languageReference="language",
            value="value",
            codeReference="code",
        ),
    )
    store.table(
        "nested",
        [
            {"ID": "x", "a": "l", "b": 1, "group": "yes", "data": {"items": [42]}, "time": 1900},
            {"ID": "x", "a": "l", "b": 1, "group": "no", "data": {}, "time": 1950},
        ],
        {},
    )
    store.db.commit()
    store.db.close()
    return MeasurementSource(SourceDatabase(tmp_path))


def test_cldf_original_rows_without_filtering(source):
    measurement = source.cldf_measurement(
        "p",
        measurement_id="independent",
        object_kind="language",
        observation_unit="language report",
    )
    assert measurement.id == "independent"
    assert measurement.name == "Don't know"
    assert measurement.value_domain.datatype is None
    assert measurement.value_domain.declared_scale is None
    assert [category.evidence[0].ordinal for category in measurement.value_domain.categories] == [
        1,
        2,
    ]
    assert source.read_location(measurement.evidence[0])["text"] == "Original definition"
    rows = list(source.observations(measurement))
    assert [row.physical_state for row in rows] == ["null", "absent_field", "empty"]
    assert [row.source_id for row in rows] == ["repeat", "repeat", None]
    assert [row.code for row in rows] == ["?", "?", "?"]
    assert [row.location.ordinal for row in rows] == [1, 2, 3]
    assert source.read_location(rows[0].location) is None
    with pytest.raises(KeyError):
        source.read_location(rows[1].location)


def test_nested_composite_explicit_binding(source):
    binding = SourceBinding(
        source=source.identity,
        table="nested",
        selector={"group": "yes"},
        object_fields=["a", "b"],
        object_table="objects",
        object_key_fields=["language", "period"],
        value_path=["data", "items", 0],
        condition_paths={"year": ["time"]},
    )
    measurement = MeasurementDefinition(
        id="custom",
        name="custom",
        object_kind="language-period",
        observation_unit="report",
        value_domain=ValueDomain(),
        bindings=[binding],
    )
    (row,) = source.observations(measurement)
    assert row.object_key == {"language": "l", "period": 1}
    assert row.value == 42
    assert row.conditions == {"year": 1900}
    assert source.read_location(row.location) == 42
    wrong = binding.model_copy(
        update={"source": source.identity.model_copy(update={"version": "v2"})}
    )
    measurement.bindings = [wrong]
    with pytest.raises(ValueError, match="version"):
        list(source.observations(measurement))
    with pytest.raises(ValueError, match="version"):
        source.read_location(SourceLocation(source=wrong.source, table="nested", ordinal=1))


def test_ambiguous_binding_and_parameter(source):
    measurement = source.cldf_measurement(
        "p", measurement_id="x", object_kind="language", observation_unit="report"
    )
    measurement.bindings *= 2
    with pytest.raises(ValueError, match="explicit"):
        list(source.observations(measurement))
    with pytest.raises(ValueError, match="parameter row"):
        source.cldf_measurement(
            "missing", measurement_id="x", object_kind="language", observation_unit="report"
        )


@pytest.mark.parametrize("table,index", [("values", 0), ("values", 1), ("values", 2), ("codes", 0)])
def test_reject_mismatched_cldf_foreign_keys(source, table, index):
    source.tables[table]["tableSchema"]["foreignKeys"][index]["reference"]["resource"] = (
        "wrong-table"
    )
    with pytest.raises(ValueError, match="foreign key"):
        source.cldf_measurement(
            "p", measurement_id="x", object_kind="language", observation_unit="report"
        )


def test_explicit_parameter_declarations_and_evidence(source):
    measurement = source.cldf_measurement(
        "p",
        measurement_id="x",
        object_kind="language",
        observation_unit="report",
        unit_field="Unit",
        scale_field="Scale",
    )
    assert measurement.value_domain.unit == "months"
    assert measurement.value_domain.declared_scale == "ordinal"
    assert source.read_location(measurement.evidence[1]) == "months"
    assert source.read_location(measurement.evidence[2]) == "ordinal"
    with pytest.raises(ValueError, match="declaration field"):
        source.cldf_measurement(
            "p",
            measurement_id="x",
            object_kind="language",
            observation_unit="report",
            unit_field="missing",
        )


def test_multiple_bindings_choose_explicitly(source):
    measurement = source.cldf_measurement(
        "p", measurement_id="x", object_kind="language", observation_unit="report"
    )
    binding = measurement.bindings[0]
    other = binding.model_copy(update={"selector": {"parameter": "missing"}})
    measurement.bindings.append(other)
    assert len(list(source.observations(measurement, binding))) == 3
    assert list(source.observations(measurement, other)) == []


def test_optional_record_conditions_do_not_exclude_observations(source):
    measurement = source.cldf_measurement(
        "p", measurement_id="x", object_kind="society", observation_unit="report"
    )
    measurement.bindings[0].condition_paths = {
        "unrecorded_period": ["year"],
        "published_value": ["value"],
    }
    rows = list(source.observations(measurement))
    assert len(rows) == 3
    assert rows[0].conditions == {"published_value": None}
    assert rows[1].conditions == {}
    assert rows[2].conditions == {"published_value": ""}


def test_exact_selector_does_not_conflate_boolean_with_numeric(source):
    measurement = MeasurementDefinition(
        id="nested",
        name="Nested",
        object_kind="language",
        observation_unit="report",
        value_domain=ValueDomain(),
        bindings=[
            SourceBinding(
                source=source.identity,
                table="nested",
                selector={"b": True},
                object_table="objects",
                object_fields=["a"],
                object_key_fields=["key"],
                value_path=["data", "items", 0],
            )
        ],
    )
    assert list(source.observations(measurement)) == []
    measurement.bindings[0].selector = {"b": 1}
    assert len(list(source.observations(measurement))) == 2


def test_source_to_saved_adoption_and_reopened_input(source, tmp_path):
    definition = source.cldf_measurement(
        "p", measurement_id="source-measure", object_kind="society", observation_unit="report"
    )
    db_path = tmp_path / "research.sqlite"
    with sqlite3.connect(db_path) as db:
        store = MeasurementStore(db)
        store.create_tables()
        reference = store.save_definition(definition)
        shared = Interpretation(
            id="meaning",
            measurement=reference,
            author="curator",
            statement="The source preserves unknown observations.",
            basis="source codebook",
            evidence=definition.value_domain.categories[0].evidence,
        )
        original = store.save_interpretation(shared)
        store.adopt(
            Adoption(
                research_id="a", material_id="m", measurement=reference, interpretations=[original]
            )
        )
        frozen = store.freeze_input("a", "input-1", ["m"])
        shared.statement = "The duplicate code definitions require further interpretation."
        store.save_interpretation(shared)
    db.close()
    with sqlite3.connect(db_path) as db:
        store = MeasurementStore(db)
        assert store.execution_input("a", "input-1") == frozen
        assert store.adoption("a", "m").interpretations == [original]
        rows = list(source.observations(store.definition(reference)))
        assert len(rows) == 3
        assert all(row.measurement == reference for row in rows)
        assert (
            source.read_location(store.interpretation(original).evidence[0])["title"] == "Unknown"
        )
    db.close()
