"""WALS tools preserve chapter scope, source object identity and export data."""

import json

import pytest
from test_wals import make_source

from research_data.cli import main
from research_data.preprocessing.wals import prepare
from research_data.tools import call_tool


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
