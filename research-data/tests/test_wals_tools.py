"""WALS tools preserve chapter scope, source object identity and export data."""

import json
import sqlite3
from pathlib import Path

import pytest
from research_data.access import GrambankReader, open_database
from research_data.cli import main
from research_data.discovery import DiscoveryReader
from research_data.preprocessing.wals import prepare
from research_data.snapshot import prepared_digest
from research_data.source_catalog import SOURCE_FORMATS, pinned_sources
from research_data.tools import call_tool
from test_wals import make_source


@pytest.fixture
def database(tmp_path):
    source = make_source(tmp_path / "source")
    output = tmp_path / "prepared"
    prepare(source, output)
    return output / "data.sqlite"


def invoke(path, name, **args):
    result = call_tool(name, {"database": "wals", **args}, path=path)
    assert result["ok"], result
    assert result["source"]["database"] == "wals"
    return result


def test_errata_is_discoverable_separately_from_chapter_media(tmp_path):
    source = make_source(tmp_path / "cldf")
    errata = tmp_path / "ERRATA.md"
    errata.write_text("# Errata\n", encoding="utf8")
    output = tmp_path / "prepared"
    prepare(source, output)
    catalog = invoke(output / "data.sqlite", "data_catalog", kind="attachments")
    (notice,) = [r for r in catalog["items"] if r["attachment_id"] == "errata"]
    assert notice["kind"] == "file"
    assert Path(notice["path"]).samefile(errata)
    assert (output / notice["relative_path"]).samefile(errata)


def test_source_identity_is_checked_before_reading_shared_tables(database, tmp_path, capsys):
    # The host can select a path independently of the source name, including a
    # standalone file with no manifest or one in a mislabelled installation.
    path = tmp_path / "databases/grambank/prepared/data.sqlite"
    path.parent.mkdir(parents=True)
    database.rename(path)
    coverage = invoke(path, "data_read", form="coverage", variable_ids=["39A"], mode="full")
    assert coverage["rows"][0]["object_count"] == 3
    with pytest.raises(ValueError, match="grambank.*wals"):
        open_database("grambank", root=tmp_path)
    with pytest.raises(ValueError, match="grambank.*wals"):
        GrambankReader(path)
    with pytest.raises(ValueError, match="grambank.*wals"):
        DiscoveryReader("grambank", path=path)
    result = call_tool("data_read", {
        "database": "dplace", "form": "table", "table": "observations", "raw": True,
    }, path=path)
    assert not result["ok"] and "wals" in result["error"]["message"]
    assert main([
        "--database", "grambank", "--path", str(path), "read",
        "--form", "coverage", "--variables", "39A", "--mode", "full",
    ]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["error"]["code"] == "invalid_request"
    assert "wals" in result["error"]["message"] and str(path) in result["error"]["message"]


def test_format_and_locked_source_cannot_contradict_each_other(database):
    def update(key, value):
        with sqlite3.connect(database) as db:
            db.execute("DELETE FROM metadata WHERE key=?", (key,))
            if value is not None:
                db.execute("INSERT INTO metadata VALUES (?,?)", (key, json.dumps(value)))

    update("format", None)
    with pytest.raises(ValueError, match="Missing prepared source format"):
        open_database("wals", path=database)
    with pytest.raises(ValueError, match="Missing prepared source format"):
        prepared_digest(database)
    lock = pinned_sources()["wals"]
    update("source", {"provenance": lock, "snapshot_commit": lock["commit"]})
    with pytest.raises(ValueError, match="Missing prepared source format"):
        open_database("wals", path=database)
    with pytest.raises(ValueError, match="Missing prepared source format"):
        prepared_digest(database)
    update("format", "wals-prepared-v0")
    with pytest.raises(ValueError, match="Unsupported prepared source format"):
        open_database("wals", path=database)
    update("format", SOURCE_FORMATS["wals"])
    with open_database("wals", path=database) as reader:
        assert reader.database == "wals"
    assert prepared_digest(database)
    update("format", SOURCE_FORMATS["grambank"])
    with pytest.raises(ValueError, match="conflicts"):
        open_database("grambank", path=database)
    update("format", SOURCE_FORMATS["wals"])
    update("source", {"provenance": {**lock, "commit": "wrong"}})
    with pytest.raises(ValueError, match="archive and revision"):
        open_database("wals", path=database)


def test_catalog_and_complete_chapter(database):
    for kind in [
        "datasets",
        "variables",
        "languages",
        "chapters",
        "topics",
        "attachments",
        "tables",
    ]:
        result = invoke(database, "data_catalog", kind=kind)
        assert result["total"] >= 1
    languages = invoke(database, "data_catalog", kind="languages")["items"]
    assert len(languages) == 3
    assert all(not row["language_id"].startswith("family-") for row in languages)
    chapter = invoke(database, "data_describe", kind="chapter", identifier="39")["data"]
    assert chapter["content"]["text_format"] == "markdown"
    assert "__values_" not in chapter["content"]["text"]
    variable = invoke(database, "data_describe", identifier="39A")["data"]
    assert "content" not in variable


def test_language_reads_and_export(database, tmp_path):
    rows = invoke(database, "data_read", variable_ids=["39A"], mode="full")["rows"]
    assert rows[0]["code_label"] == "Other"
    assert rows[0]["code_number"] == 1
    wide = invoke(database, "data_read", form="wide", variable_ids=["39A"], mode="full")
    assert wide["row_count"] == 3
    assert "classification nodes excluded" in wide["summary"]["population"]
    cov = invoke(
        database, "data_read", form="coverage", variable_ids=["39A"], mode="full"
    )
    assert cov["rows"][0]["object_count"] == 3
    target = tmp_path / "export.jsonl"
    invoke(
        database,
        "data_read",
        variable_ids=["39A"],
        mode="export",
        output_path=str(target),
    )
    assert json.loads(target.read_text().splitlines()[0])["code_label"] == "Other"
    rejected = call_tool(
        "data_read", {"database": "wals", "collection_ids": ["x"]}, path=database
    )
    assert not rejected["ok"]


def test_long_export_does_not_silently_drop_unknown_languages(database, tmp_path):
    dest = tmp_path / "observations.csv"
    bad = call_tool(
        "data_read",
        {
            "database": "wals", "form": "long", "variable_ids": ["39A"],
            "language_ids": ["eng", "wals:eng"], "mode": "export",
            "output_path": str(dest),
        },
        path=database,
    )
    assert not bad["ok"] and bad["error"]["code"] == "invalid_request"
    assert "wals:eng" in bad["error"]["message"]
    assert not dest.exists()
    empty = invoke(
        database, "data_read", form="long", variable_ids=["39A"], language_ids=["fio"],
        mode="full",
    )
    assert empty["row_count"] == 0 and empty["rows"] == []


def test_raw_language_directory_declares_its_mixed_units_even_under_projection(database):
    query = {
        "form": "table", "table": "languages", "columns": ["language_id"],
        "raw": True, "mode": "full",
    }
    directory = invoke(database, "data_read", **query)
    assert directory["summary"]["count_unit"] == "table_row"
    kind = directory["summary"]["record_kind"]
    assert kind["column"] == "record_kind"
    assert "family-" in kind["derived_from"]
    assert "record_kind=language" in kind["language_rows"]
    assert "parent classification" in kind["parent_id"] and "roots" in kind["parent_id"]
    catalog = invoke(database, "data_catalog", kind="tables", query="languages")
    entry = next(item for item in catalog["items"] if item["table"] == "languages")
    description = invoke(database, "data_describe", kind="table", identifier="languages")["data"]
    assert entry["record_kind"] == description["record_kind"] == kind
    assert kind["derived_from"] == description["derived_columns"]["record_kind"]["description"]
    assert invoke(database, "data_catalog", kind="tables", query="roots")["items"] == []
    assert len(directory["rows"]) == 6
    assert all(list(row) == ["language_id"] for row in directory["rows"])
    languages = invoke(database, "data_read", filters={"record_kind": "language"}, **query)
    assert [row["language_id"] for row in languages["rows"]] == ["eng", "abc", "fio"]
    assert languages["summary"]["record_kind"] == kind
    raw = invoke(database, "data_read", form="table", table="languages", raw=True, mode="full")
    assert [row["language_id"] for row in raw["rows"] if not row["parent_id"]] == ["family-1"]
    assert {row["language_id"] for row in raw["rows"] if row["parent_id"] == "genus-1"} == {
        row["language_id"] for row in languages["rows"]
    }
    assert "record_kind" not in invoke(
        database, "data_read", form="table", table="observations", mode="full"
    )["summary"]


def test_source_row_requires_one_based_integers_even_in_a_list(database):
    query = {"database": "wals", "form": "table", "table": "languages", "raw": True}
    with open_database("wals", path=database) as reader:
        for bad in (True, False, 0, -1, None, "1", 1.0, 2**63, [1, True], [1, "2"]):
            filters = {"_source_row": bad}
            with pytest.raises(ValueError, match="_source_row"):
                list(reader.table("languages", filters=filters))
            failed = call_tool("data_read", {**query, "filters": filters}, path=database)
            assert failed["error"]["code"] == "invalid_request"
        with pytest.raises(KeyError, match="typo"):
            list(reader.languages(language_ids=["eng", "typo"]))
        assert list(reader.table("languages", filters={"_source_row": []})) == []
        rows = reader.table("languages", columns=["_source_row"], filters={"_source_row": [2, 1]})
        assert list(rows) == [{"_source_row": 1}, {"_source_row": 2}]


def test_cli_chapter(database, capsys):
    assert (
        main(
            [
                "--path",
                str(database),
                "--database",
                "wals",
                "describe",
                "39",
                "--kind",
                "chapter",
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["data"]["content"]["text"]


def test_zero_count_category_stays_visible(tmp_path):
    import csv

    from research_data.access import open_database

    source = make_source(tmp_path / "source")
    path = source.parent / "codes.csv"
    with path.open(newline="", encoding="utf8") as stream:
        rows = list(csv.reader(stream))
    row = rows[1].copy()
    row[rows[0].index("ID")] = "39A-unused"
    row[rows[0].index("Name")] = "Unused category"
    with path.open("a", newline="", encoding="utf8") as stream:
        csv.writer(stream).writerow(row)
    output = tmp_path / "prepared"
    prepare(source, output)
    with open_database("wals", path=output / "data.sqlite") as data:
        text = data.chapter("39")["content"]["text"]
        line = next(line for line in text.splitlines() if "Unused category" in line)
        assert line.endswith("| 0 |")
