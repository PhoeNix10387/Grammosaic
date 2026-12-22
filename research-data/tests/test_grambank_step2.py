"""Grambank coverage, source missingness and lossless analysis tables."""

import csv
import json
from pathlib import Path

import pytest
from research_data import access
from research_data.preprocessing.grambank import prepare
from snapshot_paths import original_source
from test_grambank import make_source


def append_rows(source, rows):
    with (source.parent / "values.csv").open(
        "a", newline="", encoding="utf8"
    ) as stream:
        csv.writer(stream).writerows(rows)


@pytest.fixture
def boundary_reader(tmp_path):
    source = make_source(tmp_path / "cldf")
    append_rows(
        source,
        [
            ("o4", "l1", "GB024", "", "", "Declared empty", "", ""),
            ("o5", "d1", "GB024", "1", "GB024-1", "", "", ""),
        ],
    )
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        yield reader


def test_observation_joins_and_source_cells(boundary_reader):
    reader = boundary_reader
    rows = {r["observation_id"]: r for r in reader.observations()}
    assert rows["o1"]["code_label"] == "Absent"
    assert rows["o1"]["code_value"] == "0"
    assert not rows["o1"]["source_missing"]
    assert rows["o2"]["source_missing"]
    assert rows["o2"]["code_label"] is rows["o2"]["code_value"] is None
    assert rows["o4"]["source_missing"]
    assert rows["o2"]["value_raw"] is rows["o4"]["value_raw"] is None
    projected = list(
        reader.observations(
            variable_ids=["GB024"],
            language_ids=["d1"],
            columns=["code_label", "code_value", "source_missing"],
        )
    )
    assert projected == [
        {"code_label": "Num–N", "code_value": "1", "source_missing": False}
    ]
    raw = {r["observation_id"]: r for r in reader.table("observations", raw=True)}
    assert raw["o2"]["value_raw"] == "?"
    assert raw["o4"]["value_raw"] == ""
    assert "source_missing" not in raw["o1"]


def test_coverage_population_and_missingness(boundary_reader):
    reader = boundary_reader
    rows = {r["variable_id"]: r for r in reader.coverage()}
    keys = [
        "object_count",
        "observation_count",
        "recorded_object_count",
        "nonmissing_object_count",
        "missing_only_object_count",
        "unrecorded_object_count",
        "repeated_object_count",
        "source_missing_observation_count",
    ]
    assert tuple(rows["GB001"][k] for k in keys) == (3, 2, 2, 1, 1, 1, 0, 1)
    assert tuple(rows["GB024"][k] for k in keys) == (3, 3, 3, 2, 1, 0, 0, 1)
    subset = reader.coverage(["GB001"], language_ids=["d1", "f1"])[0]
    assert tuple(subset[k] for k in keys) == (2, 1, 1, 0, 1, 1, 0, 1)
    assert reader.describe("GB001")["coverage"]
    assert reader.coverage([]) == []
    assert len(reader.coverage(["GB001", "GB001"])) == 1
    empty = reader.coverage(["GB001"], language_ids=[])
    assert len(empty) == 1
    assert all(empty[0][k] == 0 for k in keys)


def test_wide_representations_and_metadata(boundary_reader):
    reader = boundary_reader
    result = reader.wide(["GB001", "GB024", "GB001"])
    rows = {r["language_id"]: r for r in result["rows"]}
    assert rows == {
        "l1": {"language_id": "l1", "GB001": "GB001-0", "GB024": None},
        "d1": {"language_id": "d1", "GB001": None, "GB024": "GB024-1"},
        "f1": {"language_id": "f1", "GB001": None, "GB024": "GB024-3"},
    }
    columns = {c["variable_id"]: c for c in result["columns"]}
    assert len(result["columns"]) == 2
    for variable_id, column in columns.items():
        assert column["representation"] == "code"
        assert (
            column["description"]
            == reader.describe(variable_id)["variable"]["description"]
        )
        assert column["codes"] == reader.describe(variable_id)["codes"]
    assert result["source"] and result["query"]
    assert len(list(reader.observations(**result["query"]))) == 5
    labels = reader.wide(["GB001", "GB024"], representation="label")["rows"]
    assert labels[0]["GB001"] == "Absent"
    assert labels[1]["GB024"] == "Num–N"
    raw = {
        r["language_id"]: r
        for r in reader.wide(["GB001", "GB024"], representation="raw")["rows"]
    }
    assert raw["d1"]["GB001"] == "?"
    assert raw["l1"]["GB024"] == ""
    assert raw["f1"]["GB001"] is None
    mixed = reader.wide(
        ["GB001", "GB024"], representation={"GB001": "raw", "GB024": "label"}
    )
    assert mixed["rows"][0]["GB001"] == "0"
    assert mixed["rows"][1]["GB024"] == "Num–N"
    assert reader.wide(["GB001"], language_ids=[])["rows"] == []
    assert reader.wide(["GB001"], language_ids=["f1"])["rows"] == [
        {"language_id": "f1", "GB001": None}
    ]


def test_explicit_selection_validation(boundary_reader):
    reader = boundary_reader
    for method in (reader.coverage, reader.wide, reader.observations):
        with pytest.raises(KeyError):
            method(["unknown"])
        with pytest.raises(KeyError):
            method(["GB001"], language_ids=["f1", "unknown"])
    assert not list(reader.observations(["GB001"], language_ids=["f1"]))
    with pytest.raises(ValueError):
        reader.wide([])
    with pytest.raises(ValueError):
        reader.wide(["GB001"], representation="number")


def test_duplicates_count_missing_and_nonmissing_without_resolution(tmp_path):
    source = make_source(tmp_path / "cldf")
    append_rows(source, [("extra", "d1", "GB001", "1", "GB001-1", "", "", "")])
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        coverage = reader.coverage(["GB001"])[0]
        assert coverage["observation_count"] == 3
        assert (
            coverage["recorded_object_count"]
            == coverage["nonmissing_object_count"]
            == 2
        )
        assert coverage["missing_only_object_count"] == 0
        assert coverage["repeated_object_count"] == 1
        assert coverage["source_missing_observation_count"] == 1
        with pytest.raises(ValueError) as failure:
            reader.wide(["GB001"])
        from research_data.access import DuplicateObservationError

        assert isinstance(failure.value, DuplicateObservationError)
        assert failure.value.conflicts == [
            {
                "language_id": "d1",
                "variable_id": "GB001",
                "observation_ids": ["o2", "extra"],
            }
        ]
        assert {
            r["observation_id"] for r in reader.observations(**failure.value.query)
        } >= {"o2", "extra"}


def test_uncoded_nonmissing_is_reported_and_remains_recoverable(tmp_path):
    source = make_source(tmp_path / "cldf")
    append_rows(source, [("uncoded", "d1", "GB024", "unresolved", "", "", "", "")])
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        row = next(reader.observations(variable_ids=["GB024"], language_ids=["d1"]))
        assert not row["source_missing"]
        assert row["value_raw"] == "unresolved"
        assert row["code_label"] is row["code_value"] is None
        assert reader.coverage(["GB024"])[0]["nonmissing_object_count"] == 2
        result = reader.wide(["GB024"])
        assert len(result["rows"]) == 3
        assert result["issues"]
        assert (
            reader.wide(["GB024"], representation="raw")["rows"][1]["GB024"]
            == "unresolved"
        )


@pytest.mark.parametrize("scope", ["root", "table", "schema", "column"])
def test_declared_null_inheritance_controls_decoding_and_coverage(tmp_path, scope):
    source = make_source(tmp_path / "cldf")
    metadata = json.loads(source.read_text())
    table = next(t for t in metadata["tables"] if t["url"] == "values.csv")
    schema = table["tableSchema"]
    column = next(c for c in schema["columns"] if c["name"] == "Value")
    column.pop("null")
    target = {"root": metadata, "table": table, "schema": schema, "column": column}[
        scope
    ]
    target["null"] = ["", "SOURCE_NULL"]
    source.write_text(json.dumps(metadata), encoding="utf8")
    values = source.parent / "values.csv"
    values.write_text(
        values.read_text().replace(",?,", ",SOURCE_NULL,"), encoding="utf8"
    )
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        row = next(reader.observations(variable_ids=["GB001"], language_ids=["d1"]))
        assert row["source_missing"]
        assert row["value_raw"] is None
        coverage = reader.coverage(["GB001"])[0]
        assert coverage["missing_only_object_count"] == 1
        assert coverage["source_missing_observation_count"] == 1
        assert (
            reader.wide(["GB001"], representation="raw")["rows"][1]["GB001"]
            == "SOURCE_NULL"
        )


def test_real_source_independent_coverage_and_wide(tmp_path):
    location = original_source("grambank")
    if not location:
        pytest.skip("Set RESEARCH_DATA_GRAMBANK_SOURCE to verify the source snapshot")
    source = Path(location)
    if source.is_dir():
        source /= "StructureDataset-metadata.json"

    def read(name):
        with (source.parent / name).open(newline="", encoding="utf8") as stream:
            return list(csv.DictReader(stream))

    languages = read("languages.csv")
    assert len(languages) == 2467
    variables = ["GB059", "GB052", "GB024"]
    values = [r for r in read("values.csv") if r["Parameter_ID"] in variables]
    codes = {r["ID"]: r["Description"] for r in read("codes.csv")}
    by_cell = {(r["Language_ID"], r["Parameter_ID"]): r for r in values}
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        for selected in (None, [r["ID"] for r in languages if r["level"] == "dialect"]):
            population = (
                {r["ID"] for r in languages} if selected is None else set(selected)
            )
            coverage = {
                r["variable_id"]: r
                for r in reader.coverage(variables, language_ids=selected)
            }
            for variable in variables:
                observations = [
                    r
                    for r in values
                    if r["Parameter_ID"] == variable and r["Language_ID"] in population
                ]
                recorded = {r["Language_ID"] for r in observations}
                nonmissing = {
                    r["Language_ID"]
                    for r in observations
                    if r["Value"] not in ("", "?")
                }
                actual = coverage[variable]
                assert actual["object_count"] == len(population)
                assert actual["observation_count"] == len(observations)
                assert actual["recorded_object_count"] == len(recorded)
                assert actual["nonmissing_object_count"] == len(nonmissing)
                assert actual["missing_only_object_count"] == len(recorded - nonmissing)
                assert actual["unrecorded_object_count"] == len(population - recorded)
                assert actual["source_missing_observation_count"] == sum(
                    r["Value"] in ("", "?") for r in observations
                )
                assert actual["repeated_object_count"] == 0
            for representation in ("code", "label", "raw"):
                result = reader.wide(
                    variables, language_ids=selected, representation=representation
                )
                assert len(result["rows"]) == len(population)
                for row in result["rows"]:
                    for variable in variables:
                        original = by_cell.get((row["language_id"], variable))
                        expected = None
                        if original is not None:
                            if representation == "raw":
                                expected = original["Value"]
                            elif original["Value"] not in ("", "?"):
                                expected = (
                                    original["Code_ID"]
                                    if representation == "code"
                                    else codes[original["Code_ID"]]
                                )
                        assert row[variable] == expected
