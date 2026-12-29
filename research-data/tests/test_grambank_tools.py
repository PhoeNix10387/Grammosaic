"""Grambank agent and CLI contracts over an isolated synthetic source store."""

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest
from research_data import access, tools
from research_data.preprocessing.grambank import prepare
from snapshot_paths import original_source
from test_grambank import FILES, make_source


@pytest.fixture
def tool_store(tmp_path):
    source = make_source(tmp_path / "cldf")
    (source.parent / "sources.bib").write_text(
        "@book{ref, title={Source}}\n", encoding="utf8"
    )
    (source.parent.parent / "README.md").write_text(
        "Synthetic source documentation\n", encoding="utf8"
    )
    output = tmp_path / "prepared"
    prepare(source, output)
    return source, output / "data.sqlite"


def invoke(path, name="data_read", **arguments):
    result = tools.call_tool(name, {"database": "grambank", **arguments}, path=path)
    json.dumps(result, allow_nan=False)
    return result


def read(path, **arguments):
    result = invoke(path, **arguments)
    assert result["ok"], result
    assert result["source"]["database"] == "grambank"
    return result


def test_language_table_preserves_published_levels(tool_store):
    _, path = tool_store
    catalog = invoke(path, "data_catalog", kind="tables")
    entry = next(item for item in catalog["items"] if item["table"] == "languages")
    assert "record_kind" not in entry
    result = read(path, form="table", table="languages", mode="full")
    population = result["summary"]["population"]
    assert entry["population"] == population
    assert "language_level_id" in population
    assert {row["level"] for row in result["rows"]} == {"language", "dialect", "family"}
    assert all(row["level"] in population for row in result["rows"])


def test_schemas_discovery_and_definitions(tool_store):
    _, path = tool_store
    definitions = {tool["name"]: tool for tool in tools.TOOL_DEFINITIONS}
    assert set(definitions) == {"data_catalog", "data_describe", "data_read"}
    assert (
        "languages"
        in definitions["data_catalog"]["parameters"]["properties"]["kind"]["enum"]
    )
    assert (
        "language"
        in definitions["data_describe"]["parameters"]["properties"]["kind"]["enum"]
    )
    assert "language_ids" in definitions["data_read"]["parameters"]["properties"]
    for kind in ("variables", "languages", "tables", "attachments"):
        response = invoke(path, "data_catalog", kind=kind)
        assert response["ok"] and response["source"]["database"] == "grambank"
    description = invoke(path, "data_describe", identifier="GB001")
    assert description["ok"]
    assert (
        description["data"]["variable"]["description"]
        == "# Full definition\n\nBinary **details**."
    )
    assert (
        description["data"]["analysis_groups"] and description["data"]["coding_groups"]
    )
    derived = invoke(path, "data_catalog", kind="variables", query="Derived name only")
    assert derived["items"] == []
    dialect = invoke(path, "data_describe", kind="language", identifier="d1")
    assert dialect["ok"] and "d1" in json.dumps(dialect["data"])
    attachments = invoke(path, "data_catalog", kind="attachments")["items"]
    assert {row["attachment_id"] for row in attachments} == {"sources", "readme"}
    for item in attachments:
        assert Path(item["path"]).is_file() and item["kind"] == "file"
        assert item["read"]
    source = invoke(path, "data_describe", kind="source")["data"]
    assert source["resolved_attachments"] == attachments


def test_pages_replay_and_overview(tool_store):
    _, path = tool_store
    overview = read(path)
    assert overview["row_count"] == 3 and "rows" not in overview
    full = read(path, mode="full", limit=1)
    assert len(full["rows"]) == full["row_count"] == 3
    page = read(path, mode="preview", limit=1, language_ids=["l1", "d1"])
    rows = page["rows"][:]
    while page["read_again"]:
        replay = page["read_again"]
        assert replay["arguments"]["database"] == "grambank"
        assert replay["arguments"]["language_ids"] == ["l1", "d1"]
        page = invoke(path, replay["tool"], **replay["arguments"])
        assert page["ok"], page
        rows.extend(page["rows"])
    assert rows == read(path, mode="full", language_ids=["l1", "d1"])["rows"]
    page = invoke(path, "data_catalog", kind="languages", limit=1)
    items = page["items"][:]
    while page["read_again"]:
        replay = page["read_again"]
        page = invoke(path, replay["tool"], **replay["arguments"])
        items.extend(page["items"])
    assert {row["language_id"] for row in items} == {"l1", "d1", "f1"}


def test_repeated_wide_fields_and_mixed_unknown_members(tool_store):
    _, path = tool_store
    with pytest.raises(ValueError, match="unique"):
        tools.data_read(
            database="grambank", form="wide", variable_ids=["GB001"],
            columns=["GB001", "GB001"], path=path,
        )
    with access.open_database("grambank", path=path) as reader:
        with pytest.raises(KeyError, match="typo"):
            list(reader.languages(language_ids=["l1", "typo"]))
        with pytest.raises(ValueError, match="unique"):
            list(reader.observations(columns=["code_label", "code_label"]))


def test_identity_labels_missing_and_subset_coverage(tool_store):
    _, path = tool_store
    language = read(path, language_ids=["l1"], mode="full")
    assert [row["observation_id"] for row in language["rows"]] == ["o1"]
    first = language["rows"][0]
    assert (first["code_id"], first["code_value"], first["code_label"]) == (
        "GB001-0",
        "0",
        "Absent",
    )
    dialect = read(path, language_ids=["d1"], mode="full")["rows"][0]
    assert dialect["source_missing"] == 1 and dialect["value_raw"] is None
    raw = read(
        path,
        form="table",
        table="observations",
        filters={"observation_id": "o2"},
        raw=True,
        mode="full",
    )
    assert raw["rows"][0]["value_raw"] == "?"
    wide = read(path, form="wide", variable_ids=["GB001"], mode="full")
    assert wide["rows"] == [
        {"language_id": "l1", "GB001": "GB001-0"},
        {"language_id": "d1", "GB001": None},
        {"language_id": "f1", "GB001": None},
    ]
    label = read(
        path,
        form="wide",
        variable_ids=["GB001"],
        representation="label",
        language_ids=["l1"],
        mode="full",
    )
    assert label["rows"] == [{"language_id": "l1", "GB001": "Absent"}]
    with access.open_database("grambank", path=path) as reader:
        expected = tools.json_safe(reader.coverage(["GB001"], language_ids=["d1"]))
    assert (
        read(
            path,
            form="coverage",
            variable_ids=["GB001"],
            language_ids=["d1"],
            mode="full",
        )["rows"]
        == expected
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"collection_ids": ["x"]},
        {"society_ids": ["x"]},
        {"form": "table", "table": "languages", "language_ids": ["l1"]},
        {"form": "long", "filters": {"language_id": "l1"}},
    ],
)
def test_incompatible_filters_rejected(tool_store, arguments):
    result = invoke(tool_store[1], **arguments)
    assert not result["ok"] and result["error"]["code"] == "invalid_request"


def test_duplicate_recovery_preserves_scope(tmp_path):
    source = make_source(tmp_path / "cldf")
    with (source.parent / "values.csv").open(
        "a", newline="", encoding="utf8"
    ) as stream:
        csv.writer(stream).writerow(
            ["duplicate", "l1", "GB001", "1", "GB001-1", "", "", "c1"]
        )
    output = tmp_path / "prepared"
    prepare(source, output)
    path = output / "data.sqlite"
    conflict = invoke(path, form="wide", variable_ids=["GB001"], language_ids=["l1"])
    assert not conflict["ok"] and conflict["error"]["code"] == "duplicate_observations"
    replay = conflict["read_again"]
    assert replay["arguments"]["database"] == "grambank"
    assert replay["arguments"]["language_ids"] == ["l1"]
    recovered = invoke(path, replay["tool"], **{**replay["arguments"], "mode": "full"})
    assert {row["observation_id"] for row in recovered["rows"]} == {"o1", "duplicate"}


@pytest.mark.parametrize("output_format", ["jsonl", "csv"])
def test_wide_export_is_complete(tool_store, tmp_path, output_format):
    _, path = tool_store
    target = tmp_path / f"wide.{output_format}"
    exported = read(
        path,
        form="wide",
        variable_ids=["GB001"],
        representation="raw",
        mode="export",
        limit=1,
        output_path=str(target),
        output_format=output_format,
    )
    assert exported["row_count"] == 3
    metadata = json.loads(Path(exported["artifact"]["metadata_path"]).read_text())
    assert metadata["source"]["database"] == "grambank"
    if output_format == "jsonl":
        rows = [json.loads(line) for line in target.read_text().splitlines()]
    else:
        with target.open(newline="", encoding="utf8") as stream:
            rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and rows[1]["GB001"] == "?"
    expected = read(
        path, form="wide", variable_ids=["GB001"], representation="raw", mode="full"
    )["rows"]
    if output_format == "jsonl":
        assert rows == expected
    else:
        assert rows == [
            {
                "language_id": row["language_id"],
                "GB001": row["GB001"] if row["GB001"] is not None else "\\N",
            }
            for row in expected
        ]


def test_dplace_rejects_language_scope(tmp_path):
    from research_data.preprocessing.dplace import prepare as prepare_dplace
    from test_dplace import make_source as dplace_source

    source = dplace_source(tmp_path / "source")
    output = tmp_path / "prepared"
    prepare_dplace(source, output)
    response = tools.call_tool(
        "data_read", {"language_ids": ["l1"]}, path=output / "data.sqlite"
    )
    assert not response["ok"] and response["error"]["code"] == "invalid_request"


def test_cli_parity(tool_store):
    _, path = tool_store

    def run(*arguments):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "research_data.cli",
                "--path",
                str(path),
                "--database",
                "grambank",
                *arguments,
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr + result.stdout
        return json.loads(result.stdout)

    assert run("catalog", "--kind", "languages") == invoke(
        path, "data_catalog", kind="languages"
    )
    assert run("describe", "d1", "--kind", "language") == invoke(
        path, "data_describe", identifier="d1", kind="language"
    )
    assert run("read", "--languages", "d1", "--mode", "full") == read(
        path, language_ids=["d1"], mode="full"
    )
    assert run("read", "--form", "wide", "--variables", "GB001") == read(
        path, form="wide", variable_ids=["GB001"]
    )


def test_optional_real_export_matches_independent_source(tmp_path):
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
    path = output / "data.sqlite"
    target = tmp_path / "gb059.csv"
    exported = read(
        path,
        form="wide",
        variable_ids=["GB059"],
        representation="raw",
        mode="export",
        limit=1,
        output_format="csv",
        output_path=str(target),
    )
    # Parse original CSV directly, independently of the reader/pivot implementation.
    with (source.parent / FILES["observations"]).open(
        newline="", encoding="utf8"
    ) as stream:
        original = {
            row["Language_ID"]: row["Value"]
            for row in csv.DictReader(stream)
            if row["Parameter_ID"] == "GB059"
        }
    with (source.parent / FILES["languages"]).open(
        newline="", encoding="utf8"
    ) as stream:
        languages = [row["ID"] for row in csv.DictReader(stream)]
    with target.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    assert exported["row_count"] == len(rows) == len(languages)
    assert rows == [
        {"language_id": language, "GB059": original.get(language, "\\N")}
        for language in languages
    ]
