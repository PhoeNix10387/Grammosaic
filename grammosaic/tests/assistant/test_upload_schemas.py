"""Structural declarations travel with the actual manifest, never with a guessed join."""

import json
from uuid import uuid4

from grammosaic.assistant.tasks.context import _upload_directory
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.data.sources.table_schemas import declared_tables, locate_tables
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def manifest():
    return {
        "tables": [
            {
                "url": "../records%20a.csv",
                "dialect": {"delimiter": "\t"},
                "tableSchema": {
                    "primaryKey": ["site", "item"],
                    "columns": [
                        {"name": "site"},
                        {"name": "item"},
                        {"name": "links", "separator": ";", "null": ["", "NA"]},
                        {"name": "reading", "description": "private detailed note"},
                    ],
                    "foreignKeys": [
                        {
                            "columnReference": ["site", "links"],
                            "reference": {
                                "resource": "labels.csv",
                                "columnReference": ["site", "label"],
                            },
                        },
                    ],
                },
            },
            {"url": {"@id": "labels.csv"}, "tableSchema": {"primaryKey": "label"}},
        ],
    }


def test_list_and_preview_read_only_structural_declarations_from_the_right_archive(clients):
    client, _, config = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    package = packed(
        ("edition/info/source.json", json.dumps(manifest()).encode()),
        ("edition/records a.csv", b"site\titem\tlinks\treading\nx\t001\ta;b\tNA\n"),
        ("edition/info/labels.csv", b"site,label\nx,a\nx,b\n"),
        ("other/labels.csv", b"label\nnot_this\n"),
    )
    old = send(client, rid, package).json()["files"]
    new = send(client, rid, package).json()["files"]
    entry = _upload_directory(old + new, rid)[0]
    assert entry["manifests"] == [
        {"file_id": old[0]["id"], "path": "edition/info/source.json", "declared_tables": 2}
    ]
    tools = ResearchTools(client.app.state.research, config)
    ctx = tools.begin(owner, rid)
    receipt = tools.call(ctx, "research.files", {"archive_id": entry["id"], "limit": 1})
    assert receipt.status == "ok", receipt
    assert receipt.data["value"]["next_offset"] == 1
    value = compact(receipt.model_dump(mode="json"))["data"]["value"]
    assert "private detailed note" not in json.dumps(value)
    assert "schema_note" in value
    (schema,) = value["table_schemas"]
    assert schema["sha256"] == old[0]["sha256"] == new[0]["sha256"]
    assert schema["manifest_id"] == old[0]["id"] != new[0]["id"]
    source, target = schema["tables"]
    assert source["candidate_file_id"] == old[1]["id"]
    assert target["candidate_file_id"] == old[2]["id"]
    assert source["delimiter"] == "\t" and source["primary_key"] == ["site", "item"]
    assert source["separators"] == [{"column": "links", "separator": ";"}]
    assert source["null_markers"] == [{"column": "links", "null": ["", "NA"]}]
    assert source["foreign_keys"] == [
        {
            "columns": ["site", "links"],
            "resource": "labels.csv",
            "target_columns": ["site", "label"],
        }
    ]
    assert target["primary_key"] == ["label"]
    opened = tools.call(ctx, "research.files", {"file_id": old[0]["id"]})
    assert opened.data["value"]["table_schemas"] == [schema]
    assert opened.data["value"]["source"]["sha256"] == schema["sha256"]
    assert client.get(f"/api/researches/{rid}/files/{old[0]['id']}/content").json()[
        "table_declarations"
    ] == declared_tables(manifest())


def test_unresolved_or_ambiguous_upload_is_never_silently_selected():
    metadata = {"id": "m", "sha256": "s", "filename": "data.json"}
    copies = [{"id": v, "filename": "labels.csv"} for v in ("a", "b")]
    tables = [
        {"url": url}
        for url in (
            "labels.csv",
            "unknown.csv",
            "https://site/labels.csv",
            "../labels.csv",
            "//site/test",
            "%2Flabels.csv",
            "file:///tmp/labels.csv",
            "http://[invalid",
        )
    ]
    resolved = locate_tables(metadata, tables, copies)["tables"]
    assert [r["local_match"] for r in resolved] == ["ambiguous", "not_found"] + ["unresolved"] * 6
    top = {"@context": [{"@base": "https://site/"}], "url": "labels.csv", "tableSchema": {}}
    assert (
        locate_tables(metadata, declared_tables(top), copies[:1])["tables"][0]["local_match"]
        == "unresolved"
    )
    assert not declared_tables({"tables": [{"url": "test"}, "ordinary"]})
    assert not declared_tables([{"url": "data.csv", "tableSchema": {}}])
    assert not declared_tables({"url": "data.csv", "tableSchema": "other.json"})


def test_changed_manifest_does_not_supply_stale_headers_or_block_other_sources(clients):
    client, _, config = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    metadata = client.post(
        f"/api/researches/{rid}/files",
        params={"filename": "files.json", "purpose": "data", "operation_id": uuid4().hex},
        content=json.dumps(manifest()).encode(),
        headers={"Content-Type": "application/octet-stream"},
    ).json()
    path = config.runtime_root / "uploads" / rid / metadata["id"] / "original"
    path.chmod(0o600)
    path.write_bytes(b"{}")
    send(client, rid, packed(("list.csv", b"name\nok\n")))
    tools = ResearchTools(client.app.state.research, config)
    result = tools.call(tools.begin(owner, rid), "research.files", {})
    assert result.status == "ok" and "table_schemas" not in result.data["value"]
    assert result.data["value"]["unavailable_manifests"] == [
        {"file_id": metadata["id"], "error": "conflict"}
    ]
    assert len(result.data["value"]["files"]) == 2
