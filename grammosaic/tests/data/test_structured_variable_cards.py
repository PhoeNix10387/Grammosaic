from contextlib import contextmanager
from copy import deepcopy

import pytest

from grammosaic.data.sources.database import SourceDatabase
from tests.fixtures.data.legacy_store import Store, dump
from grammosaic.data.variables.structured import VariableCard, describe_variable


@pytest.fixture
def cldf_tables():
    # Names deliberately differ from installed cases: routing follows the source schema.
    return {
        "observations.csv": {
            "dc:conformsTo": "http://cldf.clld.org/v1.0/terms.rdf#ValueTable",
            "tableSchema": {
                "columns": [
                    {"name": "measure", "propertyUrl": "cldf#parameterReference"},
                    {"name": "object", "propertyUrl": "cldf#languageReference"},
                    {
                        "name": "answer",
                        "propertyUrl": "cldf#value",
                        "datatype": "string",
                        "null": ["?", ""],
                    },
                    {"name": "coding", "propertyUrl": "cldf#codeReference"},
                ],
                "foreignKeys": [
                    {
                        "columnReference": ["measure"],
                        "reference": {
                            "resource": "definitions.csv",
                            "columnReference": ["key"],
                        },
                    },
                    {
                        "columnReference": ["object"],
                        "reference": {"resource": "units.csv", "columnReference": ["key"]},
                    },
                ],
            },
        },
        "definitions.csv": {
            "dc:conformsTo": "cldf#ParameterTable",
            "tableSchema": {"columns": [{"name": "ID", "propertyUrl": "cldf#id"}]},
        },
        "codes.csv": {
            "dc:conformsTo": "cldf#CodeTable",
            "tableSchema": {
                "columns": [{"name": "measure", "propertyUrl": "cldf#parameterReference"}]
            },
        },
        "units.csv": {
            "tableSchema": {"columns": [{"name": "glotto", "propertyUrl": "cldf#glottocode"}]}
        },
    }


def source_card(source="grambank"):
    return {
        "id": f"{source}:X",
        "database": source,
        "source_snapshot": "snapshot-fixed",
        "source_table": "definitions.csv",
        "parameter": {"ID": "X", "Name": "A distinction", "Description": "Source definition"},
        "codes": [
            {"ID": "X-0", "Name": "0", "Description": "absent", "Number": 1},
            {"ID": "X-1", "Name": "1", "Description": "present", "Number": 2},
        ],
        "context": {},
        "documentation": {"warnings": []},
    }


def test_reading_follows_metadata_and_keeps_definition_versions(cldf_tables):
    card = source_card()
    card["context"]["wiki"] = {"text": "Different documentation"}
    card["documentation"]["warnings"] = ["wiki_differs_from_cldf"]
    before = deepcopy(card)
    result = describe_variable(card, cldf_tables, {"provenance": {"commit": "fixed-commit"}})
    assert result.source_version == "fixed-commit"
    assert result.meaning.definition == "Source definition"
    assert result.meaning.additional_definitions[0].text == "Different documentation"
    assert result.reading.table == "observations.csv"
    assert result.reading.selector == {"measure": "X"}
    assert result.reading.value_path == ["answer"]
    assert result.reading.object_field == "object"
    assert result.reading.object_table == "units.csv"
    assert result.reading.object_key == "key"
    assert result.reading.glottocode_field == "glotto"
    assert result.values.missing_markers == ["?", ""]
    assert result.values.declared_type is None  # Code/display numbers do not imply a scale.
    assert result.values.codes == card["codes"]
    assert result.limitations == ["wiki_differs_from_cldf"]
    assert card == before
    result.source_metadata["parameter"]["Description"] = "Caller annotation"
    assert card == before
    assert VariableCard.model_validate_json(result.model_dump_json()) == result


def test_wals_uses_complete_chapter_when_parameter_description_is_empty(cldf_tables):
    card = source_card("wals")
    card["parameter"]["Description"] = None
    card["context"] = {"chapter_text": "Complete chapter\nWith coding details", "area": {"ID": 1}}
    result = describe_variable(card, cldf_tables)
    assert result.meaning.definition == "Complete chapter\nWith coding details"
    assert result.meaning.definition_status == "chapter"
    assert result.meaning.topics["area"] == {"ID": 1}


def test_environmental_units_and_declared_numeric_type_are_available(cldf_tables):
    card = source_card("dplace")
    card["parameter"].update(
        type="Continuous",
        unit="ml/m²/month",
        ColumnSpec={"datatype": "decimal", "null": ["NA"]},
        source_comment="Baseline Historical (1900-1949)",
        category=["Climate"],
    )
    card["codes"] = []
    result = describe_variable(card, cldf_tables)
    assert result.values.declared_type == "Continuous"
    assert result.values.datatype == "decimal"
    assert result.values.unit == "ml/m²/month"
    assert result.values.missing_markers == ["NA"]
    assert result.records.unit == "society observation"
    assert result.meaning.topics["category"] == ["Climate"]
    assert result.meaning.source_notes["source_comment"] == "Baseline Historical (1900-1949)"


def test_autotyp_preserves_nested_units_pending_definitions_and_published_derivation():
    nested = {
        "Short": {"description": "<pending>", "data": "logical"},
        "Long": {"description": "Presence", "values": {"0": "absent", "1": "present"}},
    }
    parameter = {
        "ID": "Markers",
        "description": "<pending>",
        "data": "table",
        "kind": "computed data (aggregation-scripts/Markers.R)",
        "fields": nested,
    }
    tables = {
        "NP/Relations": {"metadata": {"fields": {"Markers": parameter, "LID": {}}}},
        "Register": {"metadata": {"fields": {"LID": {}, "Glottocode": {}}}},
    }
    card = {
        "id": "autotyp:NP/Relations:Markers",
        "database": "autotyp",
        "source_table": "NP/Relations",
        "parameter": parameter,
        "field_role": "nested_record",
        "field_paths": ["Markers$Short", "Markers$Long"],
        "source_field_coverage": {"source_rows": 3, "field_present": 3, "nonnull": 0},
        "documentation": {"warnings": ["no_nonnull_source_values"]},
    }
    result = describe_variable(card, tables)
    assert result.meaning.definition_status == "pending"
    assert result.records.field_role == "nested_record"
    assert result.records.nested_fields == nested
    assert result.records.kind == parameter["kind"]
    assert result.reading.value_path == ["Markers"]
    assert result.reading.selector == {}  # Read the table including rows with absent/null fields.
    assert result.reading.object_field == "LID"
    assert result.reading.object_table == "Register"
    assert result.source_field_coverage["nonnull"] == 0
    assert result.values.missing_markers is None  # Unknown source markers remain unknown.


def test_missing_definition_and_glottocode_are_explicit(cldf_tables):
    card = source_card()
    card["parameter"]["Description"] = ""
    cldf_tables["units.csv"] = {}
    result = describe_variable(card, cldf_tables)
    assert result.meaning.definition is None
    assert result.meaning.definition_status == "missing"
    assert result.reading.glottocode_field is None


def test_identity_and_ambiguous_reading_routes_fail_explicitly(cldf_tables):
    card = source_card()
    card["id"] = "wals:X"
    with pytest.raises(ValueError, match="identity disagrees"):
        describe_variable(card, cldf_tables)
    card["id"] = "grambank:X"
    cldf_tables["another.csv"] = deepcopy(cldf_tables["observations.csv"])
    with pytest.raises(ValueError, match="one observation table"):
        describe_variable(card, cldf_tables)


def test_database_variable_builds_from_source_frames_in_one_connection(tmp_path, cldf_tables):
    card = source_card()
    snapshot = tmp_path / "snapshot-fixed"
    (snapshot / "upstream").mkdir(parents=True)
    store = Store(tmp_path / "records.sqlite")
    for name, schema in cldf_tables.items():
        rows = (
            [card["parameter"], {**card["parameter"], "ID": "Y"}]
            if name == "definitions.csv"
            else []
        )
        store.table(name, rows, schema)
    card["parameter"] = {**card["parameter"], "Description": "Retired saved-card text"}
    store.card(card)
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (dump({"database": "grambank", "source": str(snapshot)}),),
    )
    store.db.commit()
    store.db.close()
    database = SourceDatabase(tmp_path)
    connect = database.connect
    connections = []
    queries = []

    @contextmanager
    def tracked_connect():
        with connect() as db:
            connections.append(db)
            db.set_trace_callback(queries.append)
            yield db

    database.connect = tracked_connect
    result, second = database.variables([card["id"], "grambank:Y"])
    assert len(connections) == 1
    assert all("from cards" not in query.lower() for query in queries)
    assert result.meaning.definition == "Source definition"
    assert result.source_metadata["parameter"]["Description"] == "Source definition"
    assert second.id == "grambank:Y"
    assert database.card(card["id"]) == card
    with pytest.raises(KeyError):
        database.card("grambank:Y")
    assert database.variable("grambank:Y").meaning.definition == "Source definition"
    with pytest.raises(KeyError):
        database.variable("grambank:absent")
