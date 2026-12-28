"""Source-preservation and public-reader checks for D-PLACE."""

import csv
import json
import sqlite3
from collections import Counter
from decimal import Decimal

import pytest

from research_data import access
from research_data.preprocessing.dplace import prepare

FILES = {
    "contributions": "contributions.csv",
    "societies": "societies.csv",
    "variables": "variables.csv",
    "codes": "codes.csv",
    "observations": "data.csv",
    "trees": "trees.csv",
    "media": "media.csv",
}


def make_source(root):
    root.mkdir()
    definitions = {
        "contributions": ["ID", "Name", "type", "Source"],
        "societies": [
            "ID",
            "Name",
            "type",
            "Contribution_ID",
            "Glottocode",
            "Language_Level_Glottocodes",
            "Latitude",
            "main_focal_year",
        ],
        "variables": [
            "ID",
            "Name",
            "Description",
            "Contribution_ID",
            "type",
            "ColumnSpec",
            "category",
        ],
        "codes": ["ID", "Var_ID", "Name", "ord"],
        "observations": [
            "ID",
            "Soc_ID",
            "Var_ID",
            "Value",
            "Code_ID",
            "Comment",
            "Source",
        ],
        "trees": ["ID", "Media_ID", "Contribution_ID", "Tree_Is_Rooted"],
        "media": ["ID", "Download_URL"],
    }
    rows = {
        "contributions": [
            ("ea", "EA", "dataset", "ref[2];other"),
            ("env", "Environment", "dataset", ""),
            ("tree", "Tree", "phylogeny", ""),
        ],
        "societies": [
            (
                "s1",
                "A",
                "society",
                "ea",
                "abcd1234",
                "abcd1234 efgh5678",
                "1.2300",
                "0190",
            ),
            ("abcd1234", "Languoid", "languoid", "tree", "abcd1234", "", "", ""),
        ],
        "variables": [
            ("V1", "Class", "Class definition", "ea", "Categorical", "", "Class"),
            (
                "Bird",
                "Bird richness",
                "Birds",
                "env",
                "Continuous",
                '{"datatype":"decimal"}',
                "Ecology",
            ),
            ("Song", "Song type", "One row per song", "ea", "", "", ""),
        ],
        "codes": [("V1-NA", "V1", "Missing", "0"), ("Song-1", "Song", "Song", "1")],
        "observations": [
            ("o1", "s1", "V1", "", "V1-NA", "  preserve\nexactly  ", "ref[1];other[2]"),
            ("o2", "s1", "Bird", "0001.2300", "", "", ""),
            ("o3", "s1", "Song", "song", "Song-1", "", ""),
            ("o4", "s1", "Song", "song", "Song-1", "", ""),
        ],
        "trees": [("t1", "m1", "tree", "Yes")],
        "media": [("m1", "file:/trees/example.trees")],
    }
    typed = {
        "Latitude": "decimal",
        "main_focal_year": "integer",
        "ord": "integer",
        "ColumnSpec": "json",
        "Download_URL": "anyURI",
        "Tree_Is_Rooted": {"base": "boolean", "format": "Yes|No"},
    }
    tables = []
    for name, names in definitions.items():
        columns = []
        for field in names:
            col = {"name": field, "datatype": typed.get(field, "string"), "null": [""]}
            if field in ("Source", "Language_Level_Glottocodes"):
                col["separator"] = ";" if field == "Source" else " "
            columns.append(col)
        schema = {"columns": columns, "primaryKey": ["ID"]}
        references = {
            "societies": [("Contribution_ID", "contributions.csv")],
            "variables": [("Contribution_ID", "contributions.csv")],
            "codes": [("Var_ID", "variables.csv")],
            "observations": [
                ("Soc_ID", "societies.csv"),
                ("Var_ID", "variables.csv"),
                ("Code_ID", "codes.csv"),
            ],
            "trees": [
                ("Media_ID", "media.csv"),
                ("Contribution_ID", "contributions.csv"),
            ],
        }
        schema["foreignKeys"] = [
            dict(
                columnReference=[col],
                reference=dict(resource=target, columnReference=["ID"]),
            )
            for col, target in references.get(name, [])
        ]
        tables.append({"url": FILES[name], "tableSchema": schema})
        with (root / FILES[name]).open("w", newline="", encoding="utf8") as stream:
            writer = csv.writer(stream)
            writer.writerow(names)
            writer.writerows(rows[name])
    metadata = {
        "@context": "http://www.w3.org/ns/csvw",
        "dc:title": "Synthetic D-PLACE",
        "tables": tables,
    }
    path = root / "StructureDataset-metadata.json"
    path.write_text(json.dumps(metadata), encoding="utf8")
    return path


@pytest.fixture
def prepared(tmp_path):
    source = make_source(tmp_path / "original")
    output = tmp_path / "prepared"
    prepare(source, output)
    return source, output


def assert_verbatim(reader, source):
    """Every source cell can be recovered, including every supplementary field."""
    for table, filename in FILES.items():
        names = [table, "languoids"] if table == "societies" else [table]
        iterators = {name: iter(reader.table(name, raw=True)) for name in names}
        mappings = {name: reader.schema(name)["columns"] for name in names}
        with (source.parent / filename).open(newline="", encoding="utf8") as stream:
            original = csv.DictReader(stream)
            for mapping in mappings.values():
                assert {col["name"] for col in mapping.values()} == set(
                    original.fieldnames
                )
            for ordinal, expected in enumerate(original, 1):
                name = (
                    "languoids"
                    if table == "societies" and expected["type"] == "languoid"
                    else table
                )
                row = next(iterators[name])
                assert row["_source_row"] == ordinal
                assert {
                    schema["name"]: row[key] for key, schema in mappings[name].items()
                } == expected
        sentinel = object()
        for iterator in iterators.values():
            assert next(iterator, sentinel) is sentinel


def test_raw_roundtrip_and_manifest(prepared):
    source, output = prepared
    assert (output / "data.sqlite").is_file()
    assert json.loads((output / "manifest.json").read_text())
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        assert_verbatim(reader, source)
    with sqlite3.connect(output / "data.sqlite") as connection:
        for name in FILES:
            columns = connection.execute(f'PRAGMA table_info("{name}")').fetchall()
            assert all(
                row[2].upper() == "TEXT"
                for row in columns
                if row[1] not in {"_source_row", "value_number", "source_missing"}
            )


def test_catalog_and_observation_semantics(prepared):
    _, output = prepared
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        assert {row["contribution_id"] for row in reader.datasets()} == {"ea", "env"}
        assert {row["variable_id"] for row in reader.variables(dataset_id="ea")} == {
            "V1",
            "Song",
        }
        assert {
            row["variable_id"] for row in reader.variables(society_collection_id="ea")
        } == {
            "V1",
            "Song",
            "Bird",
        }
        assert [row["variable_id"] for row in reader.variables(query="richness")] == [
            "Bird"
        ]
        description = reader.describe("Bird")
        assert description["dataset"]["contribution_id"] == "env"
        assert description["society_collections"] == ["ea"]
        assert description["variable"]["column_spec"] == {"datatype": "decimal"}
        assert reader.describe("Song")["variable"]["source_type"] is None
        rows = list(reader.observations(collection_ids=["ea"]))
        assert len(rows) == 4
        assert rows[0]["value_raw"] is None and rows[0]["code_id"] == "V1-NA"
        assert rows[1]["value_raw"] == "0001.2300"
        assert len(list(reader.observations(variable_ids=["Song"]))) == 2
        society = next(reader.societies())
        assert society["latitude"] == Decimal("1.2300")
        assert society["main_focal_year"] == 190
        assert society["language_level_glottocodes"] == ["abcd1234", "efgh5678"]
        media = next(reader.table("media"))
        uri_name = next(
            key
            for key, value in reader.schema("media")["columns"].items()
            if value["name"] == "Download_URL"
        )
        assert media[uri_name] == "file:/trees/example.trees"
        rooted = next(
            key
            for key, value in reader.schema("trees")["columns"].items()
            if value["name"] == "Tree_Is_Rooted"
        )
        assert next(reader.table("trees"))[rooted] is True


def test_invalid_column_spec_retains_diagnostic_and_exact_source_cells(tmp_path):
    source = make_source(tmp_path / "original")
    variables = source.parent / "variables.csv"
    with variables.open(newline="") as stream:
        rows = list(csv.reader(stream))
    next(row for row in rows if row[0] == "Bird")[rows[0].index("ColumnSpec")] = "{invalid"
    with variables.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)
    prepare(source, tmp_path / "prepared")
    with access.open_database("dplace", path=tmp_path / "prepared/data.sqlite") as reader:
        [bird] = reader.variables(query="richness")
        assert bird == reader.describe("Bird")["variable"]
        assert bird["column_spec"] is None and bird["column_spec_raw"] == "{invalid"
        assert bird["column_spec_error"] == "invalid ColumnSpec JSON"
        table = reader.wide(["Bird"])
        assert table["rows"][0]["Bird"] is None
        assert table["columns"][0]["column_spec_raw"] == "{invalid"
        [issue] = table["issues"]
        assert issue["reason"] == bird["column_spec_error"]
        assert issue["value_raw"] == "0001.2300"
        assert reader.wide(["Bird"], representation="raw")["rows"][0]["Bird"] == "0001.2300"
        assert_verbatim(reader, source)


def test_selection_filters_errors_and_readonly(prepared):
    _, output = prepared
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        assert list(reader.observations(variable_ids=[])) == []
        assert list(reader.societies(collection_ids=[])) == []
        assert list(reader.table("variables", filters={"variable_id": []})) == []
        assert list(
            reader.table(
                "variables", columns=["variable_id"], filters={"variable_id": ["Bird"]}
            )
        ) == [{"variable_id": "Bird"}]
        assert list(
            reader.observations(
                society_ids=["s1"], variable_ids=["Bird"], columns=["value_raw"]
            )
        ) == [{"value_raw": "0001.2300"}]
        for name, kwargs in [
            ("missing", {}),
            ("variables", {"columns": ["missing"]}),
            ("variables", {"filters": {"missing": "x"}}),
        ]:
            with pytest.raises((ValueError, KeyError)):
                list(reader.table(name, **kwargs))
        with pytest.raises(sqlite3.OperationalError):
            reader.connection.execute("DELETE FROM observations")


def test_invalid_reference_does_not_publish(tmp_path):
    source = make_source(tmp_path / "original")
    data = source.parent / "data.csv"
    data.write_text(data.read_text().replace("s1", "unknown"), encoding="utf8")
    output = tmp_path / "prepared"
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        prepare(source, output)
    assert not (output / "data.sqlite").exists()
    assert not (output / "manifest.json").exists()


def test_real_snapshot_roundtrip(real_prepared):
    source, output = real_prepared
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        assert_verbatim(reader, source)
        assert len(reader.datasets()) == 14
        missing = next(
            reader.table("observations", filters={"observation_id": "ea-83932"})
        )
        assert missing["value_raw"] is None and missing["code_id"] == "EA066-NA"
        ea = reader.describe("EA066")
        birds = reader.describe("BirdRichness")
        assert ea["variable"]["dataset_id"] != birds["variable"]["dataset_id"]
        assert "dplace-dataset-ea" in birds["society_collections"]
        song = reader.describe("CCMC1")
        assert song["variable"]["source_type"] is None
        observations = list(reader.observations(variable_ids=["CCMC1"]))
        assert len(observations) == 1007
        assert max(Counter(row["society_id"] for row in observations).values()) > 1


@pytest.mark.parametrize(
    "variable,doi,total,uxorilocal,virilocal",
    [
        ("EA010", "10.5281/zenodo.17984267", 1291, 280, 211),
        ("EA012", "10.5281/zenodo.17984267", 1291, 82, 266),
        ("SCCS213", "10.5281/zenodo.18223072", 185, 43, 42),
        ("SCCS215", "10.5281/zenodo.18223072", 185, 14, 48),
    ],
)
def test_real_residence_definitions_follow_component_release(
    real_prepared, variable, doi, total, uxorilocal, virilocal
):
    """Historical notes on added categories are not the current code list."""
    _, output = real_prepared
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        definition = reader.describe(variable)
        assert definition["dataset"]["doi"] == doi
        codes = {row["code_id"] for row in definition["codes"]}
        assert codes == {f"{variable}-{i}" for i in (*range(1, 11), "NA")}
        rows = reader.observations([variable], columns=["code_id", "code_label"])
        counts = Counter((row["code_id"], row["code_label"]) for row in rows)
        assert counts.total() == total
        assert all(code in codes for code, _ in counts)
        assert counts[f"{variable}-9", "Uxorilocal"] == uxorilocal
        assert counts[f"{variable}-10", "Virilocal"] == virilocal


def test_real_ea_residence_and_derived_transfer_agree_with_source(real_prepared):
    _, output = real_prepared
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        keys = ["EA010", "EA011", "EA012"]
        table = reader.wide(keys, society_ids=["Aa5", "Ec6", "Af12"])
        assert {r["society_id"]: tuple(r[k] for k in keys) for r in table["rows"]} == {
            "Aa5": ("EA010-10", "EA011-1", "EA012-10"),
            "Ec6": ("EA010-9", "EA011-3", "EA012-9"),
            "Af12": (None, None, None),
        }
        records = reader.observations(**table["query"])
        assert {
            r["society_id"]: (r["observation_id"], r["value_raw"], r["code_id"])
            for r in records
            if r["variable_id"] == "EA012"
        } == {
            "Aa5": ("ea-14206", "Virilocal", "EA012-10"),
            "Ec6": ("ea-14808", "Uxorilocal", "EA012-9"),
            "Af12": ("ea-14390", None, "EA012-NA"),
        }


def test_prepare_accepts_empty_tracked_destination(tmp_path):
    source = make_source(tmp_path / "original")
    output = tmp_path / "prepared"
    output.mkdir()
    (output / ".gitkeep").touch()
    prepare(source.parent, output)
    with access.open_database("dplace", path=output / "data.sqlite") as reader:
        assert len(reader.datasets()) == 2
