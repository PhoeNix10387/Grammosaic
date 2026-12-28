"""Lossless WALS source preservation and structural reader checks."""

import csv
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
from research_data import access
from research_data.preprocessing.wals import prepare
from snapshot_paths import original_source, pinned_upstream

FILES = {
    "variables": "parameters.csv",
    "codes": "codes.csv",
    "observations": "values.csv",
    "languages": "languages.csv",
    "chapters": "chapters.csv",
    "media": "media.csv",
    "genealogy": "genealogy.csv",
    "examples": "examples.csv",
    "language_names": "language_names.csv",
    "countries": "countries.csv",
    "topics": "areas.csv",
    "contributors": "contributors.csv",
}


def make_source(root):
    root.mkdir()
    rows = {
        "variables": (
            ["ID", "Name", "Description", "Chapter_ID", "ColumnSpec"],
            [
                ["39A", "Inclusive pronouns", "", "39", ""],
                ["39B", "Exclusive pronouns", "", "39", ""],
                ["s4A", "Classification", "", "s4", ""],
            ],
        ),
        "codes": (
            ["ID", "Parameter_ID", "Name", "Description", "Number", "icon"],
            [
                [
                    "39A-1",
                    "39A",
                    "Other",
                    "Full explanation of Other",
                    "01",
                    "shape.png",
                ],
                ["39B-1", "39B", "No gender", "Absence of gender", "1", ""],
                ["s4A-1", "s4A", "Class", "Class definition", "1", ""],
            ],
        ),
        "observations": (
            [
                "ID",
                "Language_ID",
                "Parameter_ID",
                "Value",
                "Code_ID",
                "Comment",
                "Source",
                "Example_ID",
            ],
            [
                [
                    "o1",
                    "eng",
                    "39A",
                    "01",
                    "39A-1",
                    "  preserve\n<b>IPA ɲ</b>  ",
                    "ref[2];other",
                    "e1;e2",
                ],
                ["o2", "abc", "39B", "1", "39B-1", "", "", ""],
            ],
        ),
        "languages": (
            [
                "ID",
                "Name",
                "Glottocode",
                "Latitude",
                "Longitude",
                "Parent_ID",
                "Country_ID",
                "Samples_100",
            ],
            [
                [
                    "eng",
                    "English",
                    "same1234",
                    "1.2300",
                    "2.500",
                    "genus-1",
                    "GB;US",
                    "true",
                ],
                ["abc", "Another", "same1234", "3", "4", "genus-1", "GB", "false"],
                ["fio", "Fiote", "", "5", "6", "genus-1", "", "false"],
                ["family-1", "Family", "", "", "", "", "", ""],
                ["subfamily-1", "Subfamily", "", "", "", "family-1", "", ""],
                ["genus-1", "Genus", "", "", "", "subfamily-1", "", ""],
            ],
        ),
        "chapters": (
            [
                "ID",
                "Name",
                "Description",
                "Area_ID",
                "Contributor_ID",
                "With_Contributor_ID",
                "Source",
            ],
            [
                ["39", "Pronouns chapter", "", "1", "a;b", "b", "ref"],
                ["s4", "Classification chapter", "", "2", "b", "", "other"],
            ],
        ),
        "media": (
            ["ID", "Name", "Contribution_ID", "Download_URL", "Media_Type"],
            [
                [
                    "m39",
                    "Chapter 39",
                    "39",
                    "file:/docs/chapter_39.html",
                    "text/markdown",
                ],
                [
                    "ms4",
                    "Chapter s4",
                    "s4",
                    "file:/docs/chapter_s4.md",
                    "text/markdown",
                ],
                ["mtree", "Trees", "", "file:/genealogy.nex", "text/plain"],
            ],
        ),
        "genealogy": (["ID", "Name", "Media_ID"], [["t1", "Family tree", "mtree"]]),
        "examples": (
            [
                "ID",
                "Language_ID",
                "Primary_Text",
                "Analyzed_Word",
                "Gloss",
                "Translated_Text",
                "LGR_Conformance",
            ],
            [
                ["e1", "eng", "ɲa", r"one\ttwo", r"ONE\tTWO", "A translation", ""],
                ["e2", "eng", "text", "actual\ttab", "single", "Translation", ""],
                ["orphan", "abc", "unreferenced", "x", "X", "Preserved", ""],
            ],
        ),
        "language_names": (
            ["ID", "Name", "Language_ID", "Provider"],
            [["n1", "Shared alias", "eng abc", "source"]],
        ),
        "countries": (
            ["ID", "Name"],
            [["GB", "United Kingdom"], ["US", "United States"]],
        ),
        "topics": (["ID", "Name"], [["1", "Morphology"], ["2", "Genealogy"]]),
        "contributors": (["ID", "Name"], [["a", "Author A"], ["b", "Author B"]]),
    }
    tables = []
    for table, (fields, records) in rows.items():
        columns = []
        for field in fields:
            datatype = {
                "Latitude": "decimal",
                "Longitude": "decimal",
                "Number": "integer",
                "ColumnSpec": "json",
                "Download_URL": "anyURI",
                "Samples_100": "boolean",
            }.get(field, "string")
            col = {"name": field, "datatype": datatype, "null": [""]}
            separator = {
                "Source": ";",
                "Example_ID": ";",
                "Contributor_ID": ";",
                "With_Contributor_ID": ";",
                "Country_ID": ";",
                "Analyzed_Word": r"\t",
                "Gloss": r"\t",
            }.get(field)
            if table == "language_names" and field == "Language_ID":
                separator = " "
            if separator:
                col["separator"] = separator
            columns.append(col)
        tables.append(
            {
                "url": FILES[table],
                "tableSchema": {"columns": columns, "primaryKey": ["ID"]},
            }
        )
        with (root / FILES[table]).open("w", encoding="utf8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields)
            writer.writerows(records)
    (root / "docs").mkdir()
    (root / "docs/chapter_39.html").write_text(
        "<h1>Pronouns</h1>__values_39A__ ɲ", encoding="utf8"
    )
    (root / "docs/chapter_s4.md").write_text(
        "# Classification\nOriginal text", encoding="utf8"
    )
    (root / "genealogy.nex").write_text("#NEXUS\n", encoding="utf8")
    (root / "sources.bib").write_text("@book{ref,title={Reference}}", encoding="utf8")
    source = root / "StructureDataset-metadata.json"
    source.write_text(json.dumps({"tables": tables}), encoding="utf8")
    return source


@pytest.fixture
def prepared(tmp_path):
    source = make_source(tmp_path / "original")
    output = tmp_path / "prepared"
    prepare(source, output)
    return source, output


def assert_verbatim(reader, source):
    total = 0
    for table, filename in FILES.items():
        mapping = reader.schema(table)["columns"]
        original_columns = {
            key: spec for key, spec in mapping.items() if "name" in spec
        }
        actual = iter(reader.table(table, raw=True))
        with (source.parent / filename).open(encoding="utf8", newline="") as stream:
            original = csv.DictReader(stream)
            assert {spec["name"] for spec in original_columns.values()} == set(
                original.fieldnames
            )
            for ordinal, expected in enumerate(original, 1):
                row = next(actual)
                assert row["_source_row"] == ordinal
                assert {
                    spec["name"]: row[key] for key, spec in original_columns.items()
                } == expected
                total += 1
        assert next(actual, None) is None
    return total


def test_source_roundtrip(prepared):
    source, output = prepared
    assert json.loads((output / "manifest.json").read_text())
    with access.open_database("wals", path=output / "data.sqlite") as reader:
        assert_verbatim(reader, source)
        assert next(reader.table("codes"))["number"] == 1
        example = next(reader.table("examples"))
        assert example["analyzed_word"] == ["one", "two"]
        assert example["gloss"] == ["ONE", "TWO"]
        assert list(reader.table("examples"))[1]["analyzed_word"] == ["actual\ttab"]
        assert next(reader.table("language_names"))["language_ids"] == ["eng", "abc"]
        assert next(reader.table("genealogy"))["tree_id"] == "t1"
        observation = next(reader.observations())
        assert observation["source"] == ["ref[2]", "other"]
        assert observation["example_ids"] == ["e1", "e2"]
        assert observation["value_raw"] == "01"
        assert observation["comment"] == "  preserve\n<b>IPA ɲ</b>  "


def test_language_identity_and_filters(prepared):
    _, output = prepared
    with access.open_database("wals", path=output / "data.sqlite") as reader:
        languages = list(reader.languages())
        assert [row["language_id"] for row in languages] == ["eng", "abc", "fio"]
        assert all(row["record_kind"] == "language" for row in languages)
        assert languages[2]["glottocode"] is None
        assert languages[0]["latitude"] == Decimal("1.2300")
        assert languages[0]["country_ids"] == ["GB", "US"]
        assert {row["record_kind"] for row in reader.table("languages")} == {
            "language",
            "family",
            "subfamily",
            "genus",
        }
        assert list(
            reader.languages(language_ids=["fio"], columns=["language_id"])
        ) == [{"language_id": "fio"}]
        assert list(reader.languages(language_ids=[])) == []
        assert list(reader.observations(variable_ids=[])) == []
        assert list(reader.observations(language_ids=["fio"])) == []
        assert list(
            reader.observations(
                variable_ids=["39A"], language_ids=["eng"], columns=["observation_id"]
            )
        ) == [{"observation_id": "o1"}]
        assert list(
            reader.table(
                "variables", columns=["variable_id"], filters={"variable_id": ["39B"]}
            )
        ) == [{"variable_id": "39B"}]
        with pytest.raises(sqlite3.OperationalError):
            reader.connection.execute("DELETE FROM observations")
        for kwargs in ({"columns": ["unknown"]}, {"filters": {"unknown": "x"}}):
            with pytest.raises((ValueError, KeyError)):
                list(reader.table("languages", **kwargs))


def test_chapter_topic_catalog_and_media(prepared):
    _, output = prepared
    with access.open_database("wals", path=output / "data.sqlite") as reader:
        assert {row["variable_id"] for row in reader.variables(chapter_id="39")} == {
            "39A",
            "39B",
        }
        assert {row["variable_id"] for row in reader.variables(topic_id="1")} == {
            "39A",
            "39B",
        }
        for query in [
            "Inclusive",
            "Full explanation",
            "Pronouns chapter",
            "Morphology",
        ]:
            assert "39A" in {
                row["variable_id"] for row in reader.variables(query=query)
            }
        chapters = reader.chapters(topic_id="1")
        assert len(chapters) == 1
        assert chapters[0]["variable_ids"] == ["39A", "39B"]
        assert chapters[0]["contributor_ids"] == ["a", "b"]
        assert chapters[0]["with_contributor_ids"] == ["b"]
        assert reader.chapters(query="Classification")[0]["chapter_id"] == "s4"
        description = reader.describe("39A")
        assert description["variable"]["description"] is None
        assert description["chapter"]["chapter_id"] == "39"
        assert description["topic"]["topic_id"] == "1"
        assert description["codes"][0]["name"] == "Other"
        assert description["codes"][0]["description"] == "Full explanation of Other"
        assert description["source"]
        chapter = reader.chapter("39")
        assert chapter["variable_ids"] == ["39A", "39B"]
        assert chapter["chapter"]["chapter_id"] == "39"
        assert chapter["source"]
        media = list(reader.table("media"))
        assert {row["read_format"] for row in media} == {"html", "markdown", "nexus"}
        for row in media:
            assert row["download_url"].startswith("file:/")
            assert not Path(row["local_path"]).is_absolute()
            assert (output / row["local_path"]).is_file()
        assert media[0]["media_type"] == "text/markdown"
        assert media[0]["chapter_id"] == "39"
        assert (output / media[0]["local_path"]).read_text(
            encoding="utf8"
        ) == "<h1>Pronouns</h1>__values_39A__ ɲ"
        assert chapter["media"]


def test_real_snapshot_roundtrip(tmp_path):
    location = original_source("wals")
    if not location:
        pytest.skip("Set RESEARCH_DATA_WALS_SOURCE to check the complete WALS snapshot")
    source = Path(location)
    if source.is_dir():
        source /= "StructureDataset-metadata.json"
    output = tmp_path / "prepared"
    manifest = prepare(source, output)
    if source.parent == pinned_upstream("wals") / "cldf":
        assert manifest["source"]["provenance"]["version"] == "v2020.6"
        assert (
            manifest["source"]["snapshot_commit"]
            == "81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd"
        )
        errata = output / manifest["source"]["attachments"]["errata"]
        assert errata.samefile(source.parent.parent / "ERRATA.md")
        assert "Fula corrections" in errata.read_text(encoding="utf8")
    with access.open_database("wals", path=output / "data.sqlite") as reader:
        assert assert_verbatim(reader, source) == 93486
        assert len(list(reader.languages())) == 2662
        assert len(list(reader.table("languages"))) == 3573
        assert (
            sum(row["record_kind"] != "language" for row in reader.table("languages"))
            == 911
        )
        assert {
            row["language_id"] for row in reader.languages(language_ids=["fio", "jia"])
        } == {"fio", "jia"}
        assert list(reader.observations(language_ids=["fio", "jia"])) == []
        assert len(reader.variables()) == 192
        assert len(reader.chapters()) == 152
        chapter_ids = {row["chapter_id"] for row in reader.chapters()}
        media = list(reader.table("media"))
        assert len(media) == 155
        assert all((output / row["local_path"]).is_file() for row in media)
        chapter_media = [
            row
            for row in media
            if row["chapter_id"] in chapter_ids
            and row["read_format"] in {"html", "markdown"}
        ]
        assert len(chapter_media) == 152
        assert {row["chapter_id"] for row in chapter_media} == chapter_ids
        assert {
            row["media_id"]: (row["read_format"], Path(row["local_path"]).name)
            for row in media
            if row["chapter_id"] is None
        } == {
            "genealogicallanguagelist": ("markdown", "genealogy.md"),
            "credits": ("markdown", "credits.md"),
        }
        # ERRATA.md discusses a reassignment; the published observation stays verbatim.
        fulfulde = list(
            reader.observations(variable_ids=["49A"], language_ids=["fua", "fni"])
        )
        assert [row["observation_id"] for row in fulfulde] == ["49A-fua"]
        assert fulfulde[0]["source"] == ["Arnott-1970[139-148, App. 3]"]
