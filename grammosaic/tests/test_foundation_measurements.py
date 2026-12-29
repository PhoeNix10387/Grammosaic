"""Foundation projections preserve original observation identities and nulls."""

import json
import sqlite3

import pytest

from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.measurements.models import SourceLocation


@pytest.mark.parametrize(
    "database,variable",
    [
        ("grambank", "GB059"),
        ("dplace", "EA066"),
        ("dplace", "BirdRichness"),
        ("wals", "81A"),
    ],
)
def test_real_source_projection(database, variable, public_data_root):
    access = pytest.importorskip("research_data.access")
    if not hasattr(access, "open_database"):
        pytest.skip("requires research-data 0.2 on development PYTHONPATH")
    if not (public_data_root / "databases" / database / "prepared" / "data.sqlite").exists():
        pytest.skip("prepared development sources unavailable")
    with access.open_database(database, root=public_data_root) as reader:
        source = FoundationMeasurementSource(reader)
        definition = source.definition(variable)
        observations = list(source.observations(definition))
        assert observations
        from grammosaic.data.measurements.semantics import (
            compile_interpretation,
            numeric_measurement,
        )

        assert numeric_measurement(definition) is (variable == "BirdRichness")
        if database == "dplace":
            assert definition.value_domain.declared_scale == (
                "continuous" if variable == "BirdRichness" else "categorical"
            )
        binding = definition.bindings[0]
        assert set(observations[0].object_key) == set(binding.object_key_fields)
        originals = list(reader.table("observations", filters={"variable_id": variable}, raw=True))
        assert len(observations) == len(originals)
        assert source.read_location(definition.evidence[0])["variable_id"] == variable
        assert source.read_location(observations[0].location) == originals[0]["value_raw"]
        for observation, original in zip(observations, originals, strict=True):
            assert observation.source_id == original["observation_id"]
            assert observation.conditions["raw_value"] == original["value_raw"]
            assert observation.conditions["source_missing"] == (observation.value is None)
            assert "raw_row" not in observation.conditions
        if variable == "BirdRichness":
            first = observations[0]
            assert first.object_key == {"society_id": "Aa1"}
            assert first.conditions["object_id"] == "dplace:dplace-dataset-ea:Aa1"
            assert first.conditions["dataset_id"] == "dplace-dataset-jenkins"
            assert first.conditions["society_collection_id"] == "dplace-dataset-ea"
            assert first.value == "205.0519137"
            blank = next(item for item in observations if item.conditions["raw_value"] == "")
            assert blank.value is None and blank.code is None
            assert compile_interpretation(definition)(blank).semantic == "source_missing"
        if database == "grambank":
            unknown = next(item for item in observations if item.conditions["raw_value"] == "?")
            assert unknown.physical_state == "null"
            assert "?" in definition.value_domain.missing_markers
            read = compile_interpretation(definition)
            meaning = read(unknown)
            assert meaning.semantic == "unknown"
            assert meaning.support == "source_declared"
            assert meaning.observation == unknown
            no_marker = unknown.model_copy(
                update={"conditions": {**unknown.conditions, "raw_value": ""}}
            )
            assert read(no_marker).semantic == "uninterpreted"
            coded = unknown.model_copy(update={"code": "GB059-0"})
            assert read(coded).semantic != "unknown"
        if database == "wals":
            assert source.describe(variable)["chapter"]["chapter_id"] == "81"


@pytest.mark.parametrize(
    "column, decoded, datatype, markers",
    [
        ({}, [5, None], "integer", ["NA"]),
        ({"datatype": "string", "null": []}, ["005", "NA"], "string", []),
    ],
)
def test_value_domain_matches_prepared_decoding(tmp_path, column, decoded, datatype, markers):
    access = pytest.importorskip("research_data.access")
    path = tmp_path / "data.sqlite"
    metadata = {
        "format": access.SOURCE_FORMATS["grambank"],
        "source": {"snapshot_commit": "synthetic", "metadata": {"datatype": "string"}},
        "tables": {
            "codes": {"columns": {}},
            "observations": {
                "source_metadata": {"datatype": "integer", "null": ["?"]},
                "schema_metadata": {"null": "NA"},
                "columns": {"value_raw": column},
            }
        },
    }
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.execute("CREATE TABLE metadata (key TEXT, value TEXT)")
            connection.executemany(
                "INSERT INTO metadata VALUES (?, ?)",
                [(key, json.dumps(value)) for key, value in metadata.items()],
            )
            connection.execute("CREATE TABLE observations (_source_row INTEGER, value_raw TEXT)")
            connection.execute("INSERT INTO observations VALUES (1, '005'), (2, 'NA')")
    finally:
        connection.close()

    with access.open_database("grambank", path=path) as reader:
        records = list(reader.table_records("observations"))
        assert [raw["value_raw"] for raw, _ in records] == ["005", "NA"]
        assert [row["value_raw"] for _, row in records] == decoded
        domain = FoundationMeasurementSource(reader).value_domain({})
        assert domain.datatype == datatype
        assert domain.missing_markers == markers
        assert reader.metadata == metadata


class DuplicateReader:
    database = "grambank"
    metadata = {"source": {"snapshot_commit": "synthetic-version"}}

    def schema(self, table):
        return {
            "source_table": "values.csv",
            "columns": {
                "observation_id": {},
                "language_id": {},
                "variable_id": {},
                "value_raw": {"null": ["?"]},
                "code_id": {},
            },
            "derived_columns": {"source_missing": {}},
        }

    def table_records(self, table, filters=None):
        return zip(
            self.table(table, filters=filters, raw=True),
            self.table(table, filters=filters),
            strict=True,
        )

    def table(self, table, columns=None, filters=None, raw=False):
        if table == "variables":
            rows = [{"variable_id": "V", "name": "Variable", "_source_row": 4}]
        elif table == "codes":
            rows = []
        else:
            rows = [
                {
                    "observation_id": "same-id",
                    "language_id": "same-code",
                    "variable_id": "V",
                    "value_raw": "?" if raw else None,
                    "code_id": None,
                    "source_missing": 1,
                    "_source_row": n,
                }
                for n in (8, 19)
            ]
        return iter(row for row in rows if all(row[k] == v for k, v in (filters or {}).items()))


def test_duplicates_nulls_and_version_boundary():
    source = FoundationMeasurementSource(DuplicateReader())
    definition = source.definition("V")
    observations = list(source.observations(definition))
    assert len(observations) == 2
    assert [item.location.ordinal for item in observations] == [8, 19]
    assert observations[0].object_key == observations[1].object_key == {"language_id": "same-code"}
    assert observations[0].conditions["object_id"] == "grambank:same-code"
    assert all(item.value is None and item.conditions["raw_value"] == "?" for item in observations)
    assert source.read_location(observations[1].location) == "?"
    location = SourceLocation(
        source={"source": "grambank", "version": "other"}, table="observations", ordinal=19
    )
    with pytest.raises(ValueError, match="identity/version"):
        source.read_location(location)
    other = FoundationMeasurementSource(DuplicateReader())
    other.name = "wals"
    assert source.object_id("same-code") != other.object_id("same-code")
    other.name = "dplace"
    assert other.object_id("Aa1", society_collection_id="ea") != other.object_id(
        "Aa1", society_collection_id="sccs"
    )
    with pytest.raises(ValueError, match="society collection"):
        other.object_id("Aa1")


def test_exact_features_preserve_duplicate_ids_and_absent_measurement():
    from contextlib import nullcontext
    from types import SimpleNamespace

    from grammosaic.research.data_connections import _object_features

    class Reader(DuplicateReader):
        def table(self, table, columns=None, filters=None, raw=False):
            if table == "variables" and filters == {"variable_id": "A"}:
                return iter([{"variable_id": "A", "name": "Absent", "_source_row": 5}])
            return super().table(table, columns, filters, raw)

    foundation = SimpleNamespace(open=lambda database: nullcontext(Reader()), check=lambda: None)
    rows, counts = _object_features(
        foundation,
        {"source": "grambank", "source_id": "same-code", "object_id": "grambank:same-code"},
        measurement_ids=["grambank:V", "grambank:A"],
    )
    duplicate, absent = rows
    assert [row["observation_id"] for row in duplicate["observations"]] == ["same-id", "same-id"]
    assert [row["raw_record"]["_source_row"] for row in duplicate["observations"]] == [8, 19]
    assert all(row["raw_value"] == "?" for row in duplicate["observations"])
    assert absent["observations"] == []
    assert counts == {"observed": 1, "usable": 0, "multiple_observations": 1, "absent": 1}


def test_source_ordinal_declaration_is_not_numeric_or_inferred_order():
    from grammosaic.data.measurements.semantics import numeric_measurement

    class OrdinalReader(DuplicateReader):
        def table(self, table, columns=None, filters=None, raw=False):
            if table == "variables":
                return iter(
                    [
                        {
                            "variable_id": "V",
                            "name": "Declared ordinal",
                            "_source_row": 4,
                            "source_type": "Ordinal",
                            "unit": "source unit",
                            "column_spec": '{"datatype": "decimal"}',
                        }
                    ]
                )
            return super().table(table, columns=columns, filters=filters, raw=raw)

    definition = FoundationMeasurementSource(OrdinalReader()).definition("V")
    assert definition.value_domain.declared_scale == "ordinal"
    assert definition.value_domain.unit == "source unit"
    assert definition.value_domain.datatype == "decimal"
    assert definition.value_domain.category_order is None
    assert not numeric_measurement(definition)
