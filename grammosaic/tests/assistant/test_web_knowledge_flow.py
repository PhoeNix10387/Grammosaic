"""Native web observations travel through owned knowledge and explicit scientific adoption."""

from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.app import reports
from grammosaic.app.storage import EventRow, MemoryRow
from grammosaic.assistant.tasks.store import StartTask, TaskCommand, TaskStore
from grammosaic.assistant.tasks.web_sources import web_artifacts
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.errors import NotFoundError
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.fixture
def native_response():
    # Same wire shape as batch1 responses-web-only/read-only; no provider calls.
    return {
        "id": "native-batch1-inline",
        "output": [
            {
                "type": "web_search_call",
                "id": "search",
                "status": "completed",
                "action": {
                    "type": "search",
                    "queries": ["WALS Online official website"],
                    "sources": [
                        {
                            "type": "url",
                            "url": "https://wals.info/",
                            "title": "Welcome to WALS Online",
                            "snippet": (
                                "WALS Online is a publication of the Max Planck Institute "
                                "for Evolutionary Anthropology."
                            ),
                        }
                    ],
                },
            },
            {
                "type": "web_search_call",
                "id": "page",
                "status": "completed",
                "action": {"type": "open_page", "url": "https://example.com"},
                "page": {"url": "https://example.com", "title": "Example Domain"},
                "signature": "RAW_REPLAY_ONLY",
            },
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Official WALS Online website: https://wals.info/",
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": "https://wals.info/",
                                "title": "Welcome to WALS Online",
                                "start_index": 0,
                                "end_index": 45,
                            }
                        ],
                    }
                ],
            },
        ],
    }


def start(tools, ctx, store, parent=None):
    study = tools.service.get(ctx.owner, ctx.research_id)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=study["version"],
            question="Retain and examine the returned source.",
            parent_id=parent,
        ),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    return task


def retained(tools, native_response):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(tools, ctx, store)
    original = deepcopy(native_response)
    assert store.write(
        ctx.task_id, ctx.task_generation, "model_completed", {"response": native_response}
    )
    assert native_response == original
    receipts = web_artifacts(native_response, research_id=ctx.research_id)
    return ctx, store, receipts


def persist(store, ctx, result):
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {"tool": result.tool, "status": result.status, "result_ref": result.result_ref},
        artifact=result.model_dump(mode="json"),
    )
    return result


def test_cli_receipts_remain_readable_without_a_live_connection(tools):
    response = {
        "web_calls": [
            {
                "id": "lookup",
                "action": "search",
                "query": "article",
                "sources": [
                    {
                        "url": "https://example.org/article",
                        "title": "Article",
                        "snippet": "A result.",
                    },
                ],
            },
            {
                "id": "open",
                "action": "open_page",
                "sources": [
                    {"url": "https://example.org/article", "title": "Article"},
                    {"url": "https://user:pass@example.org/not-a-source"},
                ],
            },
        ],
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "Model answer"}]}
        ],
    }
    ctx, store, receipts = retained(tools, response)
    search, opened = receipts
    assert search["result_ref"] != opened["result_ref"]
    assert search["input"]["query"] == "article"
    for receipt in receipts:
        ref = receipt["result_ref"]
        saved = store.artifact(ctx.owner, ctx.research_id, ctx.task_id, ref)
        assert saved["data"] == receipt["data"]
        value = call(tools, ctx, "literature.read", source_ref=ref).data["value"]
        assert value["content"] == ({"snippet": "A result."} if receipt is search else {})
        assert value["reading"]["scope"] == (
            "search_snippet" if receipt is search else "citation_only"
        )
        with pytest.raises(NotFoundError):
            store.artifact("bob", ctx.research_id, ctx.task_id, ref)


def test_retry_uses_current_web_permission_even_with_the_original_research_input(tools):
    import json

    from grammosaic.app.research.contracts import EditResearch
    from grammosaic.assistant.tasks.runtime import AssistantRuntime
    from grammosaic.platform.codex_cli import CodexClient
    from tests.fixtures.assistant.native import current_frame

    observed = []

    class Probe(CodexClient):
        def __init__(self):
            super().__init__(native_web=True)
            self.executable = "probe"

        async def _run(self, prompt, schema, timeout):
            request = json.loads(prompt.split("Grammosaic request:\n", 1)[1])
            observed.append((self.web.mode, request))
            return {"text": "No public search requested.", "calls": []}, {
                "codex_thread_id": str(uuid4()),
                "codex_resumed": False,
                "codex_thread_usage": {
                    "input_tokens": 50,
                    "cached_input_tokens": 5,
                    "output_tokens": 4,
                },
            }

    ctx = begin(tools)
    runtime = AssistantRuntime(
        tools.service, tools.config.model_copy(update={"web_provider": "codex"}), Probe
    )
    store = runtime.store
    try:
        start(tools, ctx, store)
        task = store.get(ctx.owner, ctx.research_id, ctx.task_id)
        assert tools.service.get(ctx.owner, ctx.research_id)["web_search_enabled"]
        stopped = store.command(
            ctx.owner,
            ctx.research_id,
            "stop",
            TaskCommand(operation_id=uuid4().hex, expected_version=task["version"]),
            task["id"],
        )
        study = tools.service.get(ctx.owner, ctx.research_id)
        tools.service.command(
            ctx.owner,
            "edit",
            EditResearch(
                operation_id=uuid4().hex,
                expected_version=study["version"],
                web_search_enabled=False,
                **{k: study[k] for k in ("title", "question", "notes")},
            ),
            ctx.research_id,
        )
        retry = store.command(
            ctx.owner,
            ctx.research_id,
            "continue",
            TaskCommand(operation_id=uuid4().hex, expected_version=stopped["version"]),
            task["id"],
        )
        runtime._execute(ctx.owner, ctx.research_id, retry)
        assert store.get(ctx.owner, ctx.research_id, task["id"])["status"] == "succeeded"
        ((mode, request),) = observed
        assert mode == "disabled"
        assert current_frame(request["input"])["source_access"]["provider_web_tools"] is False
        assert "web__search" not in str(request["tools"])
    finally:
        runtime.close()


def test_web_receipt_to_shelf_next_task_record_and_report(
    tools, native_response, monkeypatch, tmp_path
):
    ctx, store, receipts = retained(tools, native_response)
    # Saved web reading must work even when no installed literature release exists.
    monkeypatch.setattr(
        tools,
        "config",
        tools.config.model_copy(update={"literature_root": tmp_path / "uninstalled-library"}),
    )
    snippet_ref, page_ref = [item["result_ref"] for item in receipts]
    initial = tools.service.get(ctx.owner, ctx.research_id)
    assert initial["literature"] == []
    assert call(tools, ctx, "research.memory").data["value"]["entries"] == []
    reading = persist(store, ctx, call(tools, ctx, "literature.read", source_ref=snippet_ref))
    assert reading.data["value"]["reading"]["scope"] == "search_snippet"
    assert reading.resource_versions == {}
    assert "publication" in reading.data["value"]["content"]["snippet"]
    page = call(tools, ctx, "literature.read", source_ref=page_ref)
    assert page.data["value"]["reading"]["scope"] == "citation_only"
    assert page.data["value"]["content"] == {}
    # A second read resolves the same owned source even without an installed library.
    assert tools.source_read(ctx, "literature.read", {"source_ref": snippet_ref}) == reading
    first_add = call(tools, ctx, "workspace.literature.add", source_ref=snippet_ref)
    shelf = tools.service.get(ctx.owner, ctx.research_id)["literature"]
    assert len(shelf) == 1 and shelf[0]["source_ref"] == snippet_ref
    assert shelf[0]["origin"] == "web" and shelf[0]["reading_scope"] == "search_snippet"
    repeated = call(tools, ctx, "workspace.literature.add", source_ref=snippet_ref)
    receipt = first_add.data["value"]["retained_source"]
    assert repeated.data["value"]["retained_source"] == receipt
    assert receipt["activity_source"] == {"kind": "literature", "id": shelf[0]["work_id"]}
    reader = receipt["read"]
    original = call(tools, ctx, reader["tool"], **reader["arguments"]).data["value"]["source"]
    assert original["source_ref"] == shelf[0]["source_ref"]
    assert original["work_id"] == shelf[0]["work_id"]
    assert call(tools, ctx, "research.memory").data["value"]["entries"] == []
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "result",
        {"status": "answered", "text": "Source retained."},
        status="succeeded",
    )
    next_ctx = tools.begin(ctx.owner, ctx.research_id)
    start(tools, next_ctx, store)
    context = call(tools, next_ctx, "research.context")
    assert snippet_ref in str(context.data)
    assert next_ctx.results.get(snippet_ref) is None
    reread = persist(
        store, next_ctx, call(tools, next_ctx, "literature.read", source_ref=snippet_ref)
    )
    assert reread.data == reading.data
    record = call(
        tools,
        next_ctx,
        "research.record.save",
        operation_id=uuid4().hex,
        record_type="finding",
        title="WALS source identity",
        summary="The returned snippet identifies the WALS publisher.",
        content="Source metadata was read; no typological generalization is inferred.",
        basis="source",
        qualification="Search snippet only; full page text has not been supplied.",
        evidence_refs=[reread.result_ref],
    )
    assert record.data["value"]["basis"] == "source"
    from grammosaic.app.relationships.service import RelationshipService

    tools.service.relationships = RelationshipService(
        tools.service, tools.config, tools.service.preparations, executor=None
    )
    report = call(
        tools,
        next_ctx,
        "workspace.report.generate",
        report={
            "title": "WALS source note",
            "answer": {
                "text": "The returned snippet identifies the WALS publisher.",
                "basis": "source",
                "qualification": "Search snippet only; full page text has not been supplied.",
                "evidence_refs": [reread.result_ref],
            },
        },
    )
    document = reports.read_report(
        tools.service, next_ctx.owner, next_ctx.research_id, report.data["value"]["id"]
    )
    assert "https://wals.info/" in document.html
    assert "Welcome to WALS Online" in document.html
    assert "RAW_REPLAY_ONLY" not in document.model_dump_json()
    assert document.materials.evidence[0].reference == reread.result_ref
    with store.database.session() as session:
        entries = list(
            session.scalars(select(MemoryRow).where(MemoryRow.research_id == ctx.research_id))
        )
        assert len(entries) == 1
        event = session.scalars(
            select(EventRow).where(
                EventRow.task_id == ctx.task_id,
                EventRow.payload["kind"].as_string() == "model_completed",
            )
        ).first()
        assert event.payload["data"]["response"] == native_response


def test_web_judgment_support_survives_distant_continuation_and_correction(
    tools, native_response, monkeypatch, tmp_path
):
    from grammosaic.assistant.tasks.memory import current_memory

    ctx, store, receipts = retained(tools, native_response)
    monkeypatch.setattr(
        tools,
        "config",
        tools.config.model_copy(update={"literature_root": tmp_path / "absent-library"}),
    )
    source_ref = receipts[0]["result_ref"]
    reading = persist(store, ctx, call(tools, ctx, "literature.read", source_ref=source_ref))
    original = call(
        tools,
        ctx,
        "research.record.save",
        operation_id=uuid4().hex,
        record_type="finding",
        title="Publisher stated in snippet",
        summary="The saved snippet identifies the WALS publisher.",
        content="This observation is based on the supplied search snippet.",
        basis="source",
        qualification="Search snippet only.",
        evidence_refs=[reading.result_ref],
    ).data["value"]
    # Neither the immediate parent nor the new task owns the original reading.
    for _ in range(2):
        assert store.write(
            ctx.task_id,
            ctx.task_generation,
            "result",
            {"status": "answered", "text": "Saved."},
            status="succeeded",
        )
        parent = ctx.task_id
        ctx = tools.begin(ctx.owner, ctx.research_id)
        start(tools, ctx, store, parent=parent)
    assert reading.result_ref not in ctx.results
    memory = current_memory(tools.service, ctx.owner, ctx.research_id, ctx.task_id, [])
    supplied = next(item for item in memory["entries"] if item["id"] == original["id"])
    assert supplied["evidence_refs"] == [reading.result_ref]
    exact = call(tools, ctx, "evidence.result", result_ref=supplied["evidence_refs"][0])
    assert exact.data["value"]["data"]["value"] == reading.data["value"]
    corrected = call(
        tools,
        ctx,
        "research.record.save",
        operation_id=uuid4().hex,
        record_type="finding",
        action="correct",
        supersedes=original["id"],
        title="Qualified publisher observation",
        summary="The snippet names a publisher; the current page was not verified.",
        content="Keep the retained observation distinct from current page verification.",
        basis="source",
        qualification="No page body or current publication status was verified.",
        evidence_refs=[reading.result_ref],
    ).data["value"]
    directory = {
        item["id"]: item
        for item in current_memory(tools.service, ctx.owner, ctx.research_id, ctx.task_id, [])[
            "entries"
        ]
    }
    assert directory[original["id"]]["reading_role"] == "history"
    assert "summary" not in directory[original["id"]]
    assert "qualification" not in directory[original["id"]]
    assert directory[corrected["id"]]["evidence_refs"] == [reading.result_ref]
    assert directory[corrected["id"]]["qualification"] == corrected["qualification"]
    assert directory[corrected["id"]]["reading_role"] == "current"


@pytest.mark.parametrize("absent_library", [False, True])
@pytest.mark.parametrize("after_stop", [False, True])
def test_runtime_continuation_indexes_native_web_sources(
    tools, native_response, monkeypatch, tmp_path, absent_library, after_stop
):
    from grammosaic.assistant.tasks import reviewers
    from grammosaic.assistant.tasks.runtime import AssistantRuntime
    from tests.fixtures.assistant.native import current_frame, response

    monkeypatch.setattr(reviewers, "refresh", lambda *args, **kwargs: [])
    def unexpected_directory(*args, **kwargs):
        pytest.fail("Opening an ordinary turn scanned a research-wide directory")

    monkeypatch.setattr("grammosaic.assistant.tasks.writing_sources.saved_source_entries", unexpected_directory)
    monkeypatch.setattr("grammosaic.research.code.pairing_directory", unexpected_directory)
    ctx, store, receipts = retained(tools, native_response)
    persist(
        store,
        ctx,
        call(tools, ctx, "literature.read", source_ref=receipts[0]["result_ref"]),
    )
    if after_stop:
        original = store.get(ctx.owner, ctx.research_id, ctx.task_id)
        stopped = store.command(
            ctx.owner, ctx.research_id, "stop",
            TaskCommand(operation_id=uuid4().hex, expected_version=original["version"]),
            ctx.task_id,
        )
    else:
        assert store.write(
            ctx.task_id,
            ctx.task_generation,
            "result",
            {"status": "answered", "text": "Sources retained."},
            status="succeeded",
        )
    frames = []

    class Script:
        client = None

        async def respond(self, **kwargs):
            frame = current_frame(kwargs["input"])
            frames.append(frame)
            sources = [
                item for item in frame["saved_evidence"] if item.get("tool") == "literature.web"
            ]
            assert len(sources) == len(receipts)
            assert {item["reading"]["scope"] for item in sources} == {"search_snippet", "citation_only"}
            assert all(
                item["reading_kind"] == (
                    "web_discovery" if item["reading"]["scope"] == "search_snippet"
                    else "web_source" if item.get("available_for_writing") else "source_metadata"
                ) for item in sources
            )
            assert {item["source"]["url"] for item in sources} == {
                "https://wals.info/",
                "https://example.com",
            }
            assert all("full_text_available" not in item["reading"] for item in sources)
            assert any(item.get("tool") == "literature.read" for item in frame["saved_evidence"])
            return response(
                {
                    "step": {
                        "kind": "finish",
                        "disposition": "answer",
                        "text": "Saved sources remain discoverable.",
                    }
                }
            ), {}

        async def close(self):
            pass

    config = (
        tools.config.model_copy(update={"literature_root": tmp_path / "absent-library"})
        if absent_library
        else tools.config
    )
    runtime = AssistantRuntime(tools.service, config, lambda: Script())
    try:
        if after_stop:
            task = store.command(
                ctx.owner, ctx.research_id, "continue",
                TaskCommand(operation_id=uuid4().hex, expected_version=stopped["version"]),
                ctx.task_id,
            )
            assert task["id"] == ctx.task_id
            assert task["generation"] == stopped["generation"] + 1
        else:
            next_ctx = tools.begin(ctx.owner, ctx.research_id)
            task = start(tools, next_ctx, store, parent=ctx.task_id)
        runtime._execute(ctx.owner, ctx.research_id, task)
        final = store.get(ctx.owner, ctx.research_id, task["id"])
        assert final["status"] == "succeeded", store.events(ctx.owner, ctx.research_id, task["id"])
        assert len(frames) == 1
    finally:
        runtime.close()


def test_native_receipts_enforce_research_and_reviewer_supplied_location_boundaries(
    tools, native_response
):
    ctx, store, receipts = retained(tools, native_response)
    ref = receipts[0]["result_ref"]
    other = begin(tools)
    assert tools.call(other, "literature.read", {"source_ref": ref}).status == "error"
    with pytest.raises(NotFoundError):
        store.artifact("bob", ctx.research_id, ctx.task_id, ref)
    supplied = ref + "#/data/value/content/snippet"
    reviewer = Invocation(
        ctx.owner,
        ctx.research_id,
        tools.service.get(ctx.owner, ctx.research_id),
        worker_scope={
            "review": {"facts": {"nodes": {"web": {"evidence_refs": [supplied]}}}},
            "review_stage": "independent",
        },
    )
    assert tools._resolve_reference(reviewer, supplied).startswith("WALS Online")
    with pytest.raises(ToolFailure, match="supplied evidence"):
        tools._resolve_reference(reviewer, ref)
    with pytest.raises(ToolFailure, match="supplied evidence"):
        tools._resolve_reference(reviewer, ref + "#/data/value/source")
    assert reviewer.loaded_evidence_refs == {ref}


def test_standalone_passage_can_be_adopted_reviewed_and_cited(tools):
    from grammosaic.app.report_narrative import literature_sources
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    start(tools, ctx, store)
    ref = "result:standalone-page"
    artifact = {
        "tool": "web.fetch", "result_ref": ref, "research_id": ctx.research_id,
        "status": "ok", "input": {}, "data": {"value": {
            "url": "https://example.org/article", "title": "Source title",
            "passages": ["First paragraph.", "Specific passage."],
        }},
    }
    assert store.write(ctx.task_id, ctx.task_generation, "tool_completed",
                       {"tool": "web.fetch", "status": "ok", "result_ref": ref}, artifact=artifact)
    last = store.events(ctx.owner, ctx.research_id, ctx.task_id)[-1]
    assert last["data"]["web_sources"] == [
        {
            "url": "https://example.org/article",
            "title": "Source title",
            "scope": "page_read",
        },
    ]
    selected = ref + "#/data/value/passages/1"
    reading = call(tools, ctx, "literature.read", source_ref=selected)
    assert reading.data["value"]["content"] == {"passages": ["Specific passage."]}
    call(tools, ctx, "workspace.literature.add", source_ref=selected)
    assert tools.service.get(ctx.owner, ctx.research_id)["literature"][0]["reading_scope"] == "page_read"
    call(tools, ctx, "research.record.save", operation_id=uuid4().hex, record_type="finding",
         title="Source judgment", summary="A supported claim.", content="A supported claim.",
         basis="source", evidence_refs=[selected])
    assert store.write(ctx.task_id, ctx.task_generation, "result", {"status": "answered", "text": "Saved."}, status="succeeded")
    next_ctx = tools.begin(ctx.owner, ctx.research_id)
    start(tools, next_ctx, store)
    assert selected in str(call(tools, next_ctx, "research.memory").data)
    directory = call(tools, next_ctx, "evidence.sources")
    entry = next(row for row in directory.data["items"] if row["result_ref"] == ref)
    assert entry["reading"]["scope"] == "page_read"
    assert entry["source"]["url"] == "https://example.org/article"
    assert "Specific passage." not in str(entry)
    original = call(tools, next_ctx, "evidence.result", **entry["read"]["arguments"])
    assert original.data["value"]["data"]["value"]["passages"][1] == "Specific passage."
    assert call(tools, begin(tools), "evidence.sources").data["items"] == []
    wrapped = persist(store, next_ctx, call(tools, next_ctx, "evidence.result", result_ref=selected))
    projected = tools._report_evidence(next_ctx, wrapped.result_ref)
    assert literature_sources([projected]) == [([wrapped.result_ref], ["Source title", "https://example.org/article"])]
    reviewer = Invocation(ctx.owner, ctx.research_id, tools.service.get(ctx.owner, ctx.research_id),
                          worker_scope={"review": {"facts": {"nodes": {"web": {"evidence_refs": [selected]}}}},
                                        "review_stage": "independent"})
    assert tools._resolve_reference(reviewer, selected) == "Specific passage."
    with pytest.raises(ToolFailure, match="supplied evidence"):
        tools._resolve_reference(reviewer, ref)
