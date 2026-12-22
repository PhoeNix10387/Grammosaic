"""WALS readable definitions and source-preserving analysis views."""

import csv
import json
from pathlib import Path

import pytest
from research_data.access import DuplicateObservationError, open_database
from research_data.preprocessing.wals import prepare
from research_data.tools import call_tool
from snapshot_paths import original_source
from test_wals import make_source


def _check_selected_source_columns(path, variable, target):
    arguments = {
        "database": "wals",
        "language_ids": ["eng"],
        "variable_ids": [variable],
    }
    coverage = call_tool(
        "data_read",
        arguments | {"form": "coverage", "columns": ["_source_row"]},
        path=path,
    )
    assert coverage["error"]["code"] == "invalid_request"
    assert (
        "_source_row is unavailable for form=coverage" in coverage["error"]["message"]
    )

    names = [variable, "language_id"]
    arguments |= {"form": "wide", "columns": names}
    preview = call_tool("data_read", arguments | {"mode": "preview"}, path=path)
    assert preview["ok"], preview
    assert [c["field"] for c in preview["columns"]] == names
    assert list(preview["rows"][0]) == names
    export = call_tool(
        "data_read",
        arguments
        | {"mode": "export", "output_format": "csv", "output_path": str(target)},
        path=path,
    )
    assert export["ok"], export
    with target.open(newline="", encoding="utf8") as stream:
        assert next(csv.reader(stream)) == names


def test_selected_source_columns(tmp_path):
    source = make_source(tmp_path / "source")
    out = tmp_path / "prepared"
    prepare(source, out)
    _check_selected_source_columns(out / "data.sqlite", "39A", tmp_path / "wide.csv")


def test_missing_duplicate_and_population(tmp_path):
    source = make_source(tmp_path / "source")
    metadata = json.loads(source.read_text())
    for table in metadata["tables"]:
        if table["url"] == "values.csv":
            next(c for c in table["tableSchema"]["columns"] if c["name"] == "Value")[
                "null"
            ] = ["", "?"]
    source.write_text(json.dumps(metadata))
    with (source.parent / "values.csv").open(
        "a", newline="", encoding="utf8"
    ) as stream:
        csv.writer(stream).writerows(
            [
                ["m1", "abc", "39A", "?", "", "", "", ""],
                ["m2", "eng", "39B", "", "", "", "", ""],
                ["dup", "eng", "39A", "01", "39A-1", "", "", ""],
            ]
        )
    out = tmp_path / "prepared"
    prepare(source, out)
    with open_database("wals", path=out / "data.sqlite") as data:
        cov = {r["variable_id"]: r for r in data.coverage()}
        assert cov["39A"]["object_count"] == 3
        assert cov["39A"]["recorded_object_count"] == 2
        assert cov["39A"]["nonmissing_object_count"] == 1
        assert cov["39A"]["missing_only_object_count"] == 1
        assert cov["39A"]["unrecorded_object_count"] == 1
        assert cov["39A"]["repeated_object_count"] == 1
        assert (
            data.coverage(["39A"], language_ids=["fio"])[0]["unrecorded_object_count"]
            == 1
        )
        assert data.coverage(["39A"], language_ids=[])[0]["object_count"] == 0
        assert data.coverage([]) == []
        for method in [data.coverage, data.wide, data.observations]:
            with pytest.raises(ValueError, match="Classification"):
                method(["39A"], language_ids=["eng", "family-1"])
            with pytest.raises(KeyError):
                method(["39A", "unknown"])
        assert not list(data.observations(["39A"], language_ids=["fio"]))
        with pytest.raises(DuplicateObservationError) as exc:
            data.wide(["39A"])
        assert exc.value.conflicts[0]["observation_ids"] == ["o1", "dup"]
        labels = data.wide(["39B"], representation="label")["rows"]
        assert labels == [
            {"language_id": "eng", "39B": None},
            {"language_id": "abc", "39B": "No gender"},
            {"language_id": "fio", "39B": None},
        ]
        raw = data.wide(["39A"], language_ids=["abc"], representation="raw")["rows"]
        assert raw[0]["39A"] == "?"
        obs = next(iter(data.observations(["39A"], ["eng"])))
        assert obs["code_label"] == "Other"
        assert obs["code_description"] == "Full explanation of Other"
        assert obs["code_number"] == 1
        assert obs["source_missing"] == 0
        assert "source_missing" not in next(data.table("observations", raw=True))


def test_chapter_readable_and_not_in_variable_response(tmp_path):
    source = make_source(tmp_path / "source")
    html = source.parent / "docs/chapter_39.html"
    # Locate the actual fixture chapter file.
    with (source.parent / "media.csv").open() as stream:
        media = next(csv.DictReader(stream))
    html = source.parent / media["Download_URL"].removeprefix("file:/")
    html.write_text(
        "<h1>Pronouns ɲ</h1><p>A <em>meaningful</em> distinction.</p>"
        "<ul><li>First</li><li>Second</li></ul>"
        "<table><tr><th>Form</th><th>Gloss</th></tr><tr><td>ɲa</td><td>1SG</td></tr></table>"
        '<p><a href="https://example.org/source">Reference</a></p>'
        '<img src="data:image/png;base64,AAAA" alt="Pronoun figure">'
        "__values_39A__ __values_39B__",
        encoding="utf8",
    )
    out = tmp_path / "prepared"
    prepare(source, out)
    with open_database("wals", path=out / "data.sqlite") as data:
        chapter = data.chapter("39")
        text = chapter["content"]["text"]
        for value in [
            "Pronouns ɲ",
            "meaningful",
            "First",
            "Second",
            "ɲa",
            "1SG",
            "https://example.org/source",
            "Other",
            "No gender",
        ]:
            assert value in text
        assert "__values_" not in text and "base64" not in text
        assert len(list(data.table("chapter_texts"))) == 2
        definition = data.describe("39A")
        assert "content" not in definition
        assert definition["chapter_read"] == {"chapter_id": "39"}
        assert definition["coverage"][0]["object_count"] == 3


def test_real_readable_chapters_and_wide(tmp_path):
    source = original_source("wals")
    if not source:
        pytest.skip("Set RESEARCH_DATA_WALS_SOURCE for real snapshot")
    out = tmp_path / "prepared"
    prepare(Path(source), out)
    with open_database("wals", path=out / "data.sqlite") as data:
        texts = list(data.table("chapter_texts"))
        assert len(texts) == 152
        assert all(
            r["text"].strip()
            and "__values_" not in r["text"]
            and "data:image" not in r["text"]
            for r in texts
        )
        cov = {r["variable_id"]: r for r in data.coverage()}
        assert sum(r["unrecorded_object_count"] for r in cov.values()) == 434629
        for variable, count in [("5A", 567), ("31A", 257), ("39A", 200), ("39B", 71)]:
            assert cov[variable]["object_count"] == 2662
            assert cov[variable]["nonmissing_object_count"] == count
            assert cov[variable]["source_missing_observation_count"] == 0
        wide = data.wide(["31A", "5A"], representation="label")["rows"]
        assert len(wide) == 2662
        assert sum(r["31A"] == "No gender" for r in wide) == 145
        assert sum(r["5A"] == "Other" for r in wide) == 242
        assert data.chapter("39")["variable_ids"] == ["39A", "39B"]
        assert len(data.chapter("144")["variable_ids"]) == 25
    _check_selected_source_columns(out / "data.sqlite", "81A", tmp_path / "wide.csv")
