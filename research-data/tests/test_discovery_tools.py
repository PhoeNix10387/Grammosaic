"""The three existing tools expose bounded discovery and complete exports."""

import csv
import json
import sqlite3

import pytest
from research_data import tools
from research_data.cli import build_parser
from research_data.discovery import DiscoveryReader
from research_data.preprocessing.discovery import prepare
from test_discovery import synthetic_discovery


@pytest.fixture
def prepared(tmp_path):
    path = synthetic_discovery(tmp_path)
    with sqlite3.connect(path) as conn:
        source = json.loads(
            conn.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        )
        source["metadata_path"] = "source/metadata.json"
        conn.execute("UPDATE metadata SET value=? WHERE key='source'", (json.dumps(source),))
    prepare("wals", path=path)
    return path


def invoke(path, name="data_read", **kwargs):
    return tools.call_tool(name, {"database": "wals", **kwargs}, path=path)


def test_bounded_catalog_and_complete_describe(prepared, monkeypatch):
    def no_document(*args):
        raise AssertionError("catalog/overview loaded a document body")

    monkeypatch.setattr(DiscoveryReader, "document", no_document)
    catalog = invoke(prepared, "data_catalog", kind="measurements", limit=1)
    assert catalog["ok"] and catalog["total"] == 2
    assert "description" not in catalog["items"][0]
    assert "codes" not in catalog["items"][0]
    assert catalog["items"][0]["read"]["arguments"]["kind"] == "measurement"
    assert (
        invoke(prepared, "data_catalog", **catalog["read_again"]["arguments"])["items"][0][
            "variable_id"
        ]
        == "B"
    )
    for kind in ["documents", "sections"]:
        assert invoke(prepared, "data_catalog", kind=kind)["ok"]
        overview = invoke(prepared, form="discovery", discovery_kind=kind)
        assert overview["ok"] and "rows" not in overview
    described = invoke(prepared, "data_describe", kind="measurement", identifier="A")
    assert len(described["data"]["codes"]) == 828
    assert described["data"]["description"].startswith("# Summary")


def test_full_preview_exports_and_readonly(prepared, tmp_path):
    original = {
        path: path.read_bytes() for path in [prepared, prepared.with_name("discovery.sqlite")]
    }
    full = invoke(
        prepared, form="discovery", discovery_kind="codes", variable_id="A", mode="full", limit=1
    )
    assert full["ok"] and len(full["rows"]) == 828
    page = invoke(
        prepared,
        form="discovery",
        discovery_kind="codes",
        variable_id="A",
        mode="preview",
        limit=827,
    )
    last = invoke(prepared, **page["read_again"]["arguments"])
    assert page["rows"] + last["rows"] == full["rows"]
    destination = tmp_path.parent / (tmp_path.name + "-consumer")
    destination.mkdir()
    for fmt in ["jsonl", "csv"]:
        target = destination / ("codes." + fmt)
        result = invoke(
            prepared,
            form="discovery",
            discovery_kind="codes",
            variable_id="A",
            mode="export",
            output_format=fmt,
            output_path=str(target),
            limit=1,
        )
        assert result["ok"], result
        if fmt == "jsonl":
            assert [json.loads(line) for line in target.read_text().splitlines()] == full["rows"]
        else:
            with target.open() as stream:
                assert len(list(csv.DictReader(stream))) == 828
        assert not invoke(
            prepared,
            form="discovery",
            discovery_kind="codes",
            mode="export",
            output_path=str(target),
        )["ok"]
    for kind in ["documents", "sections", "links", "measurements"]:
        result = invoke(prepared, form="discovery", discovery_kind=kind, mode="full")
        assert result["ok"] and result["row_count"] == len(result["rows"])
        if kind in ["documents", "sections"]:
            assert all("text" in row for row in result["rows"])
    assert all(path.read_bytes() == content for path, content in original.items())


def test_no_implicit_build_and_invalid_selectors(tmp_path, prepared):
    bare_dir = tmp_path / "bare"
    bare_dir.mkdir()
    bare = synthetic_discovery(bare_dir)
    assert not invoke(bare, "data_catalog", kind="measurements")["ok"]
    assert not bare.with_name("discovery.sqlite").exists()
    invalid = [
        dict(discovery_kind="bad"),
        dict(discovery_kind="documents", query="ignored"),
        dict(discovery_kind="codes", dataset_id="ignored"),
        dict(discovery_kind="measurements", language_ids=["x"]),
        dict(discovery_kind="sections", columns=["text"]),
        dict(discovery_kind="codes", raw=True),
        dict(discovery_kind="codes", include_ancestors=False),
        dict(discovery_kind="codes", database="edge"),
    ]
    for selection in invalid:
        assert not invoke(prepared, form="discovery", **selection)["ok"], selection
    assert not invoke(
        prepared, "data_catalog", kind="measurements", society_collection_id="ignored"
    )["ok"]
    assert not invoke(prepared, "data_read", form="table", variable_id="ignored")["ok"]
    assert not invoke(prepared, "data_read", form="discovery", discovery_kind="codes", bogus=True)[
        "ok"
    ]


def test_empty_discovery_export_retains_field_order(prepared, tmp_path):
    selection = {"form": "discovery", "discovery_kind": "measurements"}
    fields = [col["field"] for col in invoke(prepared, **selection)["columns"]]
    path = tmp_path.parent / (tmp_path.name + "-empty.csv")
    result = invoke(
        prepared, **selection, mode="export", query="no such measurement",
        output_path=str(path), output_format="csv",
    )
    assert result["ok"] and result["row_count"] == 0
    with path.open(newline="", encoding="utf8") as stream:
        assert list(csv.reader(stream)) == [fields]


def test_cli_discovery_options():
    parsed = build_parser().parse_args(
        [
            "read",
            "--form",
            "discovery",
            "--discovery-kind",
            "sections",
            "--variable-id",
            "A",
            "--document-id",
            "doc",
            "--mode",
            "full",
        ]
    )
    assert parsed.form == "discovery" and parsed.document_id == "doc"
    assert len(tools.TOOL_DEFINITIONS) == 3


def test_public_source_directory_represents_prepared_sources_and_discovery_adapters():
    from importlib.resources import files

    from research_data.discovery_tools import _supported
    from research_data.source_catalog import source_directory
    from research_data.source_tools import ASSOCIATIONS, DATABASES

    capabilities = {entry["source"]: entry for entry in source_directory()}
    pinned = json.loads((files("research_data.preprocessing") / "public_sources.json").read_text())
    assert set(capabilities) == pinned.keys() == DATABASES.difference(ASSOCIATIONS)
    for source, entry in capabilities.items():
        if entry["measurement_discovery"]:
            _supported(source)
        else:
            with pytest.raises(ValueError, match="Discovery supports"):
                _supported(source)
    assert capabilities["autotyp"] == {
        "source": "autotyp", "raw_tables": True, "measurement_discovery": False, "object_lookup": True,
    }
    assert capabilities["wals"]["measurement_discovery"]
    assert not capabilities["edge"]["object_lookup"]
