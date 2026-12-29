"""Only installed source metadata owns the host's local file locations."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from research_literature.search import knowledge_base

from grammosaic.app import assistant_http as http
from grammosaic.assistant.tasks.runtime import AssistantRuntime, DurableTools
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.code import CodeCommand, execute
from grammosaic.research.publication import resolve_source, source_reference
from tests.fixtures.assistant.tools import begin, call, start
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


@pytest.fixture
def study(tools):
    ctx = begin(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    task = start(runtime, ctx.research, "Read original fields.")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]

    def emit(kind, data, **kwargs):
        return runtime.store.write(ctx.task_id, ctx.task_generation, kind, data, **kwargs)

    assert emit("started", {}, status="running")
    worker = DurableTools(runtime, task, ctx.task_generation, emit)
    yield worker, ctx
    worker.close()
    runtime.close()


def saved(tools, ctx, result, pointer):
    fresh = tools.begin(ctx.owner, ctx.research_id)
    reference = result.result_ref + "#/data/value/" + pointer
    return call(tools, fresh, "evidence.result", result_ref=reference).data["value"]


def test_json_artifact_keeps_original_names_in_fields_pointers_and_saved_observations(study):
    tools, ctx = study
    source = {"source_path": "WALS → 81A", "pdf_path": "book / ch. 1"}
    payload = {"estimate": 0.5, **source, "meta": [{"source": source, "view": ["language"]}]}
    script = (
        f"from pathlib import Path\nPath('outputs/values.json').write_text({json.dumps(payload)!r})"
    )
    run = execute(
        tools.service,
        ctx.owner,
        ctx.research_id,
        CodeCommand(
            operation_id=str(uuid4()),
            title="Original fields",
            language="python",
            code=script,
        ),
    )
    assert run.status == "succeeded", run.stderr
    target = {"run_id": run.id, "name": "values.json"}

    def read(**selection):
        return call(tools, ctx, "code.artifact", **target, **selection)

    assert json.loads(read().data["value"]["content"]) == payload
    fields = read(json_fields=[*payload, "absent"])
    assert fields.data["value"]["missing_fields"] == ["absent"]
    assert fields.data["value"]["fields"] == payload
    assert compact(fields.model_dump())["data"]["value"]["fields"] == payload
    assert saved(tools, ctx, fields, "fields") == payload
    for name, value in source.items():
        assert read(json_fields=[name]).data["value"]["fields"] == {name: value}
        assert read(pointer="/" + name).data["value"]["part"] == value
    part = read(pointer="/meta/0")
    assert part.data["value"]["part"] == payload["meta"][0]
    assert saved(tools, ctx, part, "part/source/pdf_path") == source["pdf_path"]


def test_coding_columns_agree_across_pages_whole_table_projection_and_evidence(study):
    tools, ctx = study
    records = [
        {"id": "A", "source_path": "WALS → 81A", "pdf_path": "ch. 1"},
        {"id": "B", "source_path": "WALS → 82A", "pdf_path": "ch. 2"},
    ]
    fields = {"id": "Key", "source_path": "Variable", "pdf_path": "Chapter"}
    entry = {
        "kind": "coding",
        "title": "Source labels",
        "statement": "Original chapter labels.",
        "table": {
            "unit": "variable",
            "key": ["id"],
            "fields": fields,
            "origin": {"kind": "manual", "records": records},
        },
    }
    result = call(tools, ctx, "knowledge.save", operation_id=str(uuid4()), entries=[entry])
    table = result.data["value"]["items"][0]["id"]
    metadata = call(tools, ctx, "knowledge.read", id=table)
    assert metadata.data["value"]["table"]["fields"] == fields

    def read(**selection):
        return call(tools, ctx, "knowledge.rows", id=table, **selection)

    whole = read().data["value"]
    assert whole["columns"] == list(fields)
    assert [r["values"] for r in whole["records"]] == records
    first = read(limit=1).data["value"]
    second = read(offset=first["next_offset"], limit=1)
    assert first["records"] + second.data["value"]["records"] == whole["records"]
    assert saved(tools, ctx, second, "records/0/values") == records[1]
    selected = read(fields=["pdf_path"], rows=[1]).data["value"]
    assert selected["records"][0]["values"] == {"id": "B", "pdf_path": "ch. 2"}


def test_library_readers_hide_only_the_host_source_paths(study, monkeypatch):
    tools, ctx = study
    private = {"source_path": "/private/original.pdf", "pdf_path": "/private/original.pdf"}
    source = {"document_id": "doc", "work_id": "work", "file_sha256": "a" * 64, **private}
    data = {"source_path": "WALS → 81A", "pdf_path": "book / ch. 1"}
    unit = {"id": "unit:1", "text": "Wording", "raw": data}
    hit = {"source": source, "hit": {"document_id": "doc"}, "context": {"hit": unit}}
    library = SimpleNamespace(
        release={},
        lexical=lambda **kw: [hit],
        hybrid=lambda **kw: [hit],
        read=lambda **kw: {"source": source, "content": unit},
        contents=lambda **kw: {"source": source, "units": [unit]},
        quote=lambda **kw: {"source": source, "raw": data, **kw},
    )
    monkeypatch.setattr(tools, "library", lambda: library)
    monkeypatch.setattr(tools, "resource_versions", lambda: {"literature": "edition"})
    for name in ("literature.keyword", "literature.hybrid"):
        search = call(tools, ctx, name, query="Wording")
        item = search.data["items"][0]
        assert not private.keys() & item["source"].keys()
        assert item["context"]["hit"]["raw"] == data
    directory = call(tools, ctx, "literature.contents", document_id="doc")
    quote = call(
        tools,
        ctx,
        "literature.quote",
        document_id="doc",
        unit_id="unit:1",
        start=0,
        end=1,
        text_sha256="a" * 64,
    )
    body = call(tools, ctx, "literature.read", document_id="doc", identity="unit:1")
    for result in (directory, quote, body):
        assert not private.keys() & result.data["value"]["source"].keys()
        assert "/private/" not in result.model_dump_json()
    assert saved(tools, ctx, body, "content/raw") == data
    assert saved(tools, ctx, body, "source") == body.data["value"]["source"]
    reread = call(tools, ctx, "literature.read", source_ref=body.result_ref)
    assert reread.data == body.data
    assert private.items() <= source.items()


def test_http_and_source_reference_keep_the_same_public_reading(clients, monkeypatch, tmp_path):
    client, _, config = clients
    study_id = create(client)["id"]
    path = str(tmp_path / "local.pdf")
    source = {"document_id": "doc", "pdf_path": path, "source_path": path}
    content = {"hit": {"id": "unit:1", "source_path": "81A", "pdf_path": "ch. 1"}}

    def library(root):
        return nullcontext(
            SimpleNamespace(
                accepts_reading=lambda release, doc: release == "edition" and doc == "doc",
                reading_context=lambda doc, identity: {"source": source, "content": content},
            )
        )

    monkeypatch.setattr(knowledge_base, "LiteratureKnowledgeBase", library)
    monkeypatch.setattr(http, "LiteratureKnowledgeBase", library)
    params = {"release": "edition", "identity": "unit:1"}
    result = client.get(f"/api/researches/{study_id}/sources/doc", params=params)
    assert result.status_code == 200
    public = {"source": {"document_id": "doc"}, "content": content}
    assert result.json() == {"release": "edition", **public}
    reference = source_reference({"document_id": "doc", **params})
    assert resolve_source(reference, config) == public
    assert source["source_path"] == source["pdf_path"] == path
