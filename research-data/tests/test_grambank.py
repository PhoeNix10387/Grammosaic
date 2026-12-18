"""Grambank source preservation and step-one public reading contract."""

import csv
import json
import sqlite3
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest
from research_data import access
from research_data.preprocessing.grambank import prepare
from snapshot_paths import original_source

FILES = {
    "languages": "languages.csv",
    "variables": "parameters.csv",
    "codes": "codes.csv",
    "observations": "values.csv",
    "contributors": "contributors.csv",
    "families": "families.csv",
}


def make_source(root, groups=True):
    root.mkdir()
    definitions = {
        "languages": [
            "ID",
            "Name",
            "Glottocode",
            "ISO639P3code",
            "level",
            "Language_level_ID",
            "Family_level_ID",
            "Latitude",
            "lineage",
        ],
        "variables": ["ID", "Name", "Description", "ColumnSpec", "Patrons"],
        "codes": ["ID", "Parameter_ID", "Name", "Description"],
        "observations": [
            "ID",
            "Language_ID",
            "Parameter_ID",
            "Value",
            "Code_ID",
            "Comment",
            "Source",
            "Coders",
        ],
        "contributors": ["ID", "Name", "Roles"],
        "families": ["ID", "Name", "Newick"],
    }
    rows = {
        "languages": [
            (
                "l1",
                "Language",
                "lang1234",
                "abc",
                "language",
                "l1",
                "f1",
                "01.2300",
                "f1;branch",
            ),
            (
                "d1",
                "Dialect",
                "dial1234",
                "",
                "dialect",
                "l1",
                "f1",
                "",
                "f1;branch;l1",
            ),
            ("f1", "Family", "fami1234", "", "family", "", "f1", "", ""),
        ],
        "variables": [
            (
                "GB001",
                "Binary question",
                "# Full definition\n\nBinary **details**.",
                "",
                "c1;c2",
            ),
            (
                "GB024",
                "Numeral order",
                "Three unordered categories",
                '{"datatype":"string"}',
                "c1",
            ),
        ],
        "codes": [
            ("GB001-0", "GB001", "0", "Absent"),
            ("GB001-1", "GB001", "1", "Present"),
            ("GB024-1", "GB024", "1", "Num–N"),
            ("GB024-2", "GB024", "2", "N–Num"),
            ("GB024-3", "GB024", "3", "both"),
        ],
        "observations": [
            (
                "o1",
                "l1",
                "GB001",
                "0",
                "GB001-0",
                "  keep\nspacing  ",
                "ref[2];other",
                "c1;c2",
            ),
            ("o2", "d1", "GB001", "?", "", "Uncertain, not absent", "ref[3]", "c2"),
            ("o3", "f1", "GB024", "3", "GB024-3", "", "", "c1"),
        ],
        "contributors": [("c1", "One", "coder;editor"), ("c2", "Two", "coder")],
        "families": [("f1", "Family", "(l1,d1)f1;")],
    }
    tables = []
    for table, names in definitions.items():
        columns = []
        for name in names:
            column = {
                "name": name,
                "datatype": {"Latitude": "decimal", "ColumnSpec": "json"}.get(
                    name, "string"
                ),
                "null": ["", "?"] if name == "Value" else [""],
            }
            if name in {"lineage", "Source", "Coders", "Patrons", "Roles"}:
                column["separator"] = ";"
            columns.append(column)
        refs = {
            "codes": [("Parameter_ID", "parameters.csv")],
            "observations": [
                ("Language_ID", "languages.csv"),
                ("Parameter_ID", "parameters.csv"),
                ("Code_ID", "codes.csv"),
            ],
        }
        schema = {
            "columns": columns,
            "primaryKey": ["ID"],
            "foreignKeys": [
                {
                    "columnReference": [field],
                    "reference": {"resource": target, "columnReference": ["ID"]},
                }
                for field, target in refs.get(table, [])
            ],
        }
        tables.append({"url": FILES[table], "tableSchema": schema})
        with (root / FILES[table]).open("w", newline="", encoding="utf8") as stream:
            writer = csv.writer(stream)
            writer.writerow(names)
            writer.writerows(rows[table])
    metadata = root / "StructureDataset-metadata.json"
    metadata.write_text(
        json.dumps(
            {
                "@context": "http://www.w3.org/ns/csvw",
                "dc:title": "Synthetic Grambank",
                "tables": tables,
            }
        ),
        encoding="utf8",
    )
    if groups:
        directory = root.parent / "docs" / "feature_groupings"
        directory.mkdir(parents=True)
        for kind in ("analysis", "coding"):
            with (directory / f"feature_grouping_for_{kind}.csv").open(
                "w", newline="", encoding="utf8"
            ) as stream:
                writer = csv.writer(stream)
                writer.writerow(["Feature_ID", "Domain"])
                writer.writerow(["GB001", "Synthetic topic"])
                if kind == "analysis":
                    writer.writerow(["GB024a", "Derived name only"])
    return metadata


@pytest.fixture
def prepared(tmp_path):
    source = make_source(tmp_path / "cldf")
    output = tmp_path / "prepared"
    prepare(source, output)
    return source, output


def assert_verbatim(reader, source):
    for table in [*FILES, "analysis_groups", "coding_groups"]:
        schema = reader.schema(table)
        filename = schema.get("source_table")
        if filename is None:
            assert list(reader.table(table, raw=True)) == []
            continue
        mapping = reader.schema(table)["columns"]
        actual = iter(reader.table(table, raw=True))
        with (source.parent / filename).open(newline="", encoding="utf8") as stream:
            original = csv.DictReader(stream)
            assert {column["name"] for column in mapping.values()} == set(
                original.fieldnames
            )
            for ordinal, expected in enumerate(original, 1):
                row = next(actual)
                assert row["_source_row"] == ordinal
                assert {
                    column["name"]: row[key] for key, column in mapping.items()
                } == expected
        assert next(actual, None) is None


def test_raw_roundtrip_and_manifest(prepared):
    source, output = prepared
    assert json.loads((output / "manifest.json").read_text())
    with pytest.raises((ValueError, FileExistsError)):
        prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        assert_verbatim(reader, source)
        for table, id_field in {
            "languages": "language_id",
            "variables": "variable_id",
            "codes": "code_id",
            "observations": "observation_id",
            "contributors": "contributor_id",
            "families": "family_id",
        }.items():
            assert id_field in reader.schema(table)["columns"]


def test_definitions_original_cells_and_object_identity(prepared):
    _, output = prepared
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        assert {row["variable_id"] for row in reader.variables()} == {"GB001", "GB024"}
        assert [row["variable_id"] for row in reader.variables(query="Numeral")] == [
            "GB024"
        ]
        description = reader.describe("GB001")
        assert (
            description["variable"]["description"]
            == "# Full definition\n\nBinary **details**."
        )
        assert description["variable"]["patrons"] == ["c1", "c2"]
        assert {row["code_id"] for row in description["codes"]} == {
            "GB001-0",
            "GB001-1",
        }
        assert description["analysis_groups"] and description["coding_groups"]
        assert [row["variable_id"] for row in reader.variables(query="Synthetic topic")] == ["GB001"]
        assert reader.variables(query="Derived name only") == []
        assert description["source"]
        assert reader.describe("GB024")["variable"]["column_spec"] == {
            "datatype": "string"
        }
        languages = list(reader.languages())
        assert Counter(row["level"] for row in languages) == {
            "language": 1,
            "dialect": 1,
            "family": 1,
        }
        assert languages[0]["latitude"] == Decimal("01.2300")
        assert languages[0]["iso639p3code"] == "abc"
        assert languages[1]["language_level_id"] == "l1"
        assert languages[1]["lineage"] == ["f1", "branch", "l1"]
        observations = list(reader.observations())
        assert [row["value_raw"] for row in observations] == ["0", None, "3"]
        assert observations[0]["source"] == ["ref[2]", "other"]
        assert observations[0]["coders"] == ["c1", "c2"]
        assert observations[0]["comment"] == "  keep\nspacing  "
        assert observations[1]["code_id"] is None
        assert [row["observation_id"] for row in reader.table("observations", filters={"value_raw": None})] == ["o2"]
        assert list(reader.table("analysis_groups", filters={"variable_id": "GB024a"}))


def test_filters_projection_and_readonly(prepared):
    _, output = prepared
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        assert list(reader.languages(language_ids=[])) == []
        assert list(reader.languages(levels=[])) == []
        assert list(reader.observations(variable_ids=[])) == []
        assert list(reader.observations(language_ids=[])) == []
        assert list(reader.languages(levels=["dialect"], columns=["language_id"])) == [
            {"language_id": "d1"}
        ]
        assert list(
            reader.observations(
                language_ids=["f1"],
                variable_ids=["GB024"],
                columns=["value_raw", "code_id"],
            )
        ) == [{"value_raw": "3", "code_id": "GB024-3"}]
        assert (
            next(
                reader.table("observations", filters={"observation_id": "o2"}, raw=True)
            )["value_raw"]
            == "?"
        )
        for name, kwargs in [
            ("absent", {}),
            ("languages", {"columns": ["absent"]}),
            ("observations", {"filters": {"absent": "x"}}),
        ]:
            with pytest.raises((ValueError, KeyError)):
                list(reader.table(name, **kwargs))
        with pytest.raises(sqlite3.OperationalError):
            reader.connection.execute("DELETE FROM observations")


def test_optional_groups_and_directory_input(tmp_path):
    source = make_source(tmp_path / "cldf", groups=False)
    output = tmp_path / "prepared"
    output.mkdir()
    (output / ".gitkeep").touch()
    prepare(source.parent, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        assert reader.describe("GB001")["analysis_groups"] == []
        assert reader.describe("GB001")["coding_groups"] == []
        assert len(list(reader.languages())) == 3


def test_invalid_reference_does_not_publish(tmp_path):
    source = make_source(tmp_path / "cldf")
    values = source.parent / "values.csv"
    values.write_text(
        values.read_text().replace("o1,l1,", "o1,unknown,"), encoding="utf8"
    )
    output = tmp_path / "prepared"
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        prepare(source, output)
    assert not (output / "data.sqlite").exists()
    assert not (output / "manifest.json").exists()


def test_real_snapshot_roundtrip(tmp_path):
    location = original_source("grambank")
    if not location:
        pytest.skip(
            "Set RESEARCH_DATA_GRAMBANK_SOURCE to verify the full source snapshot"
        )
    source = Path(location)
    if source.is_dir():
        source /= "StructureDataset-metadata.json"
    output = tmp_path / "prepared"
    prepare(source, output)
    with access.open_database("grambank", path=output / "data.sqlite") as reader:
        assert_verbatim(reader, source)
        assert {table: sum(1 for _ in reader.table(table)) for table in FILES} == dict(
            zip(FILES, [2467, 195, 398, 441663, 139, 215])
        )
        assert Counter(row["level"] for row in reader.languages()) == {
            "language": 2393,
            "dialect": 70,
            "family": 4,
        }
        assert Counter(
            row["value_raw"] for row in reader.observations(variable_ids=["GB059"])
        ) == {"0": 1070, "1": 961, None: 356}
        assert {row["name"] for row in reader.describe("GB024")["codes"]} == {
            "1",
            "2",
            "3",
        }
