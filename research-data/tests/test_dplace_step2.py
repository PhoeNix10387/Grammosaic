"""Numerical interpretation, structural coverage and lossless wide selection."""

import csv
import json

import pytest
from test_dplace import make_source

from research_data import access
from research_data.preprocessing.dplace import prepare


def append_rows(source, filename, rows):
    with (source.parent / filename).open("a", newline="", encoding="utf8") as stream:
        csv.writer(stream).writerows(rows)


@pytest.fixture
def boundary_reader(tmp_path):
    source = make_source(tmp_path / "original")
    append_rows(source, "contributions.csv", [("other", "Other", "dataset", "")])
    append_rows(
        source,
        "societies.csv",
        [
            ("s2", "B", "society", "ea", "", "", "", ""),
            ("s3", "C", "society", "ea", "", "", "", ""),
            ("s4", "D", "society", "other", "", "", "", ""),
        ],
    )
    append_rows(
        source,
        "variables.csv",
        [
            (
                "Count",
                "Count",
                "",
                "env",
                "Continuous",
                json.dumps({"datatype": {"base": "integer", "minimum": 0}}),
                "",
            ),
            ("Ord", "Ordinal", "", "ea", "Ordinal", "", ""),
        ],
    )
    append_rows(
        source,
        "codes.csv",
        [("V1-1", "V1", "Present", "1"), ("Ord-1", "Ord", "First", "1")],
    )
    append_rows(
        source,
        "data.csv",
        [
            ("o5", "s2", "V1", "Present", "V1-1", "", ""),
            ("o6", "s2", "Bird", "bad-number", "", "", ""),
            ("o7", "s3", "Bird", "", "", "", ""),
            ("o8", "s1", "Count", "2", "", "", ""),
            ("o9", "s2", "Count", "1.5", "", "", ""),
            ("o10", "s3", "Count", "-1", "", "", ""),
            ("o11", "s1", "Ord", "First", "Ord-1", "", ""),
            ("o12", "s2", "Ord", "uncoded ordinal", "", "", ""),
            ("o13", "s4", "V1", "Present", "V1-1", "", ""),
        ],
    )
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        yield reader


def test_derived_fields_and_columnspec_constraints(boundary_reader):
    reader = boundary_reader
    observations = {r["observation_id"]: r for r in reader.observations()}
    assert observations["o1"]["source_missing"]
    assert observations["o1"]["value_number"] is None
    assert observations["o2"]["value_number"] == pytest.approx(1.23)
    assert observations["o2"]["number_error"] is None
    assert not observations["o6"]["source_missing"]
    assert observations["o6"]["number_error"]
    assert observations["o6"]["value_number"] is None
    assert observations["o7"]["source_missing"]
    assert observations["o7"]["number_error"] is None
    assert observations["o8"]["value_number"] == 2
    for key in ["o9", "o10"]:
        assert observations[key]["number_error"]
        assert observations[key]["value_number"] is None
        assert not observations[key]["source_missing"]
    schema = reader.schema("observations")
    assert {"value_number", "number_error", "source_missing"} <= set(
        schema["derived_columns"]
    )
    raw = next(reader.table("observations", raw=True))
    assert not {"value_number", "number_error", "source_missing"} & set(raw)


def test_coverage_distinguishes_unrecorded_empty_and_parse_error(boundary_reader):
    reader = boundary_reader
    rows = reader.coverage(variable_ids=["V1", "Bird", "Song"], collection_ids=["ea"])
    by_variable = {r["variable_id"]: r for r in rows}
    expected = {
        "V1": (2, 2, 1, 1, 1, 0, 0),
        "Bird": (3, 3, 2, 1, 0, 0, 1),
        "Song": (2, 1, 1, 0, 2, 1, 0),
    }
    keys = [
        "observation_count",
        "recorded_society_count",
        "nonempty_society_count",
        "empty_only_society_count",
        "unrecorded_society_count",
        "repeated_society_count",
        "number_error_count",
    ]
    for variable_id, counts in expected.items():
        assert by_variable[variable_id]["society_count"] == 3
        assert tuple(by_variable[variable_id][key] for key in keys) == counts
    zero = reader.coverage(variable_ids=["Bird"], collection_ids=["other"])[0]
    assert zero["society_count"] == zero["unrecorded_society_count"] == 1
    assert all(zero[key] == 0 for key in keys if key != "unrecorded_society_count")
    assert reader.describe("Bird")["coverage"]
    assert reader.coverage(variable_ids=[]) == []
    assert reader.coverage(collection_ids=[]) == []


def test_wide_preserves_population_and_representations(boundary_reader):
    reader = boundary_reader
    result = reader.wide(["V1", "Bird", "V1"], collection_ids=["ea"])
    rows = {r["society_id"]: r for r in result["rows"]}
    assert set(rows) == {"s1", "s2", "s3"}
    assert rows["s1"]["V1"] is None
    assert rows["s2"]["V1"] == "V1-1"
    assert rows["s3"]["V1"] is None
    assert rows["s1"]["Bird"] == pytest.approx(1.23)
    assert rows["s2"]["Bird"] is rows["s3"]["Bird"] is None
    columns = {c["variable_id"]: c for c in result["columns"]}
    assert columns["V1"]["representation"] == "code"
    assert columns["Bird"]["representation"] == "number"
    assert columns["V1"]["codes"]
    assert result["issues"] and result["query"] and result["source"]
    assert list(reader.observations(**result["query"]))
    assert (
        reader.wide(["V1"], collection_ids=["ea"], representation="label")["rows"][1][
            "V1"
        ]
        == "Present"
    )
    ordinal = reader.wide(["Ord"], collection_ids=["ea"])
    assert ordinal["columns"][0]["representation"] == "raw"
    assert [r["Ord"] for r in ordinal["rows"]] == ["First", "uncoded ordinal", None]
    subset = reader.wide(["Ord"], society_ids=["s1"])
    assert subset["columns"][0]["representation"] == "code"
    assert subset["rows"][0]["Ord"] == "Ord-1"
    all_rows = reader.wide(["V1"])["rows"]
    assert {r["society_id"] for r in all_rows} == {"s1", "s2", "s3", "s4"}
    assert {r["society_collection_id"] for r in all_rows} == {"ea", "other"}
    assert reader.wide(["V1"], society_ids=[])["rows"] == []
    assert reader.wide(["V1"], collection_ids=[])["rows"] == []
    for kwargs in [
        {"representation": "number"},
        {"variable_ids": ["Ord"], "representation": "code"},
    ]:
        variables = kwargs.pop("variable_ids", ["V1"])
        with pytest.raises(ValueError, match="(?i)(number|continuous|code|uncoded)"):
            reader.wide(variables, **kwargs)
    mixed = reader.wide(["V1", "Bird"], representation={"V1": "label", "Bird": "raw"})
    assert mixed["rows"][0]["Bird"] == "0001.2300"


def test_selection_validation_and_duplicate_cells(boundary_reader):
    reader = boundary_reader
    for method in [reader.wide, reader.coverage, reader.observations]:
        with pytest.raises(KeyError):
            method(["unknown"])
        with pytest.raises(KeyError):
            method(["V1"], collection_ids=["unknown"])
    for method in [reader.wide, reader.observations]:
        with pytest.raises(KeyError, match="unknown"):
            method(["V1"], society_ids=["s1", "unknown"])
    assert not list(reader.observations(["V1"], collection_ids=["other"], society_ids=["s1"]))
    with pytest.raises(ValueError):
        reader.wide([])
    with pytest.raises(ValueError) as failure:
        reader.wide(["Song"])
    assert failure.value.__class__.__name__ == "DuplicateObservationError"
    assert failure.value.conflicts == [
        {"society_id": "s1", "variable_id": "Song", "observation_ids": ["o3", "o4"]}
    ]
    assert failure.value.query
    assert {
        r["observation_id"] for r in reader.observations(**failure.value.query)
    } == {"o3", "o4"}
    assert len(reader.coverage(["V1", "V1"], collection_ids=["ea", "ea"])) == 1


def test_missing_and_nonmissing_observations_still_conflict(tmp_path):
    source = make_source(tmp_path / "original")
    append_rows(source, "data.csv", [("extra", "s1", "V1", "Unknown", "V1-NA", "", "")])
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        with pytest.raises(ValueError) as failure:
            reader.wide(["V1"])
        assert set(failure.value.conflicts[0]["observation_ids"]) == {"o1", "extra"}


def test_real_wide_coverage_and_numeric_integrity(real_prepared):
    source, output = real_prepared
    collection = "dplace-dataset-ea"
    nonempty = {"EA066": set(), "BirdRichness": set()}
    with (source.parent / "societies.csv").open(newline="", encoding="utf8") as stream:
        society_ids = {
            r["ID"]
            for r in csv.DictReader(stream)
            if r["Contribution_ID"] == collection and r["type"] == "society"
        }
    with (source.parent / "data.csv").open(newline="", encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            if (
                row["Var_ID"] in nonempty
                and row["Soc_ID"] in society_ids
                and row["Value"] != ""
            ):
                nonempty[row["Var_ID"]].add(row["Soc_ID"])
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        coverage = {
            r["variable_id"]: r
            for r in reader.coverage(["EA066", "BirdRichness"], [collection])
        }
        for variable_id, count in [("EA066", 1109), ("BirdRichness", 1226)]:
            assert coverage[variable_id]["society_count"] == 1291
            assert coverage[variable_id]["nonempty_society_count"] == count
        wide = reader.wide(["EA066", "BirdRichness"], collection_ids=[collection])
        assert len(wide["rows"]) == 1291
        joint = {
            r["society_id"]
            for r in wide["rows"]
            if r["EA066"] is not None and r["BirdRichness"] is not None
        }
        assert joint == nonempty["EA066"] & nonempty["BirdRichness"]
        continuous = [
            v["variable_id"]
            for v in reader.variables()
            if v["source_type"] == "Continuous"
        ]
        assert len(continuous) == 95
        assert not any(
            row["number_error"] for row in reader.observations(variable_ids=continuous)
        )
        assert (
            sum(
                bool(row["source_missing"])
                for row in reader.observations(columns=["source_missing"])
            )
            == 189477
        )
        assert any(r["repeated_society_count"] > 0 for r in reader.coverage(["CCMC1"]))
        with pytest.raises(ValueError) as failure:
            reader.wide(["CCMC1"])
        assert failure.value.conflicts


def test_observation_joins_preserve_missing_codes_and_dataset_scope(boundary_reader):
    reader = boundary_reader
    missing = next(reader.observations(variable_ids=["V1"], society_ids=["s1"]))
    assert missing["source_missing"]
    assert missing["code_label"] == "Missing"
    assert missing["dataset_id"] == missing["society_collection_id"] == "ea"
    environment = next(reader.observations(variable_ids=["Bird"], society_ids=["s1"]))
    assert environment["dataset_id"] == "env"
    assert environment["society_collection_id"] == "ea"
    code = next(
        reader.observations(
            variable_ids=["V1"],
            society_ids=["s2"],
            columns=["code_id", "code_label", "code_order"],
        )
    )
    assert code == {"code_id": "V1-1", "code_label": "Present", "code_order": 1}
    assert reader.describe("V1")["variable"]["source_type"] == "Categorical"
    assert reader.wide(["V1"])["columns"][0]["representation"] == "code"


@pytest.mark.parametrize(
    "text", ["NaN", "Infinity", "-Infinity", "1e9999", "1e-9999", "malformed"]
)
def test_numeric_errors_never_become_source_missing(tmp_path, text):
    source = make_source(tmp_path / "original")
    data = source.parent / "data.csv"
    data.write_text(data.read_text().replace("0001.2300", text), encoding="utf8")
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        row = next(reader.observations(variable_ids=["Bird"]))
        assert row["value_raw"] == text
        assert row["value_number"] is None
        assert row["number_error"]
        assert not row["source_missing"]
        coverage = reader.coverage(["Bird"], ["ea"])[0]
        assert coverage["nonempty_society_count"] == coverage["number_error_count"] == 1
        assert coverage["empty_only_society_count"] == 0
        raw = next(
            reader.table("observations", raw=True, filters={"variable_id": "Bird"})
        )
        assert raw["value_raw"] == text


def test_declared_null_override_controls_coverage(tmp_path):
    source = make_source(tmp_path / "original")
    metadata = json.loads(source.read_text())
    observations = next(
        table for table in metadata["tables"] if table["url"] == "data.csv"
    )
    value = next(
        column
        for column in observations["tableSchema"]["columns"]
        if column["name"] == "Value"
    )
    value["null"] = ["", "SOURCE_NULL"]
    source.write_text(json.dumps(metadata), encoding="utf8")
    data = source.parent / "data.csv"
    data.write_text(
        data.read_text().replace("0001.2300", "SOURCE_NULL"), encoding="utf8"
    )
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        row = next(reader.observations(variable_ids=["Bird"]))
        assert row["source_missing"]
        assert row["value_number"] is row["number_error"] is None
        coverage = reader.coverage(["Bird"], ["ea"])[0]
        assert (
            coverage["recorded_society_count"]
            == coverage["empty_only_society_count"]
            == 1
        )
        assert coverage["nonempty_society_count"] == coverage["number_error_count"] == 0
