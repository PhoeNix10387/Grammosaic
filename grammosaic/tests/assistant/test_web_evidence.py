"""Returned web observations remain scoped, owned receipts rather than generated prose."""

import json
from copy import deepcopy

import pytest

from grammosaic.assistant.tasks.web_sources import web_artifacts, web_index
from grammosaic.assistant.tools.contracts import ToolResult


def test_web_receipts_keep_snippet_and_opaque_page_separate():
    response = {
        "id": "response-one",
        "output": [
            {
                "type": "web_search_call",
                "id": "search-one",
                "status": "completed",
                "action": {
                    "type": "search",
                    "sources": [
                        {
                            "url": "https://wals.info/",
                            "title": "WALS",
                            "snippet": "Actual returned snippet",
                        }
                    ],
                },
            },
            {
                "type": "web_search_call",
                "id": "page-one",
                "status": "completed",
                "action": {"type": "open_page", "url": "https://wals.info/"},
                "page": {"title": "WALS"},
                "signature": "OPAQUE",
            },
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Generated claims are not source text",
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url": "https://example.org/",
                                "title": "Citation",
                            }
                        ],
                    }
                ],
            },
        ],
    }
    before = deepcopy(response)
    results = web_artifacts(
        response, research_id="owned", resources={"literature": "version"}
    )
    assert results == web_artifacts(
        response, research_id="owned", resources={"literature": "version"}
    )
    assert response == before
    assert len({r["result_ref"] for r in results}) == 3
    for result in results:
        ToolResult.model_validate(result)
        assert result["research_id"] == "owned"
        assert "OPAQUE" not in json.dumps(result)
        assert "Generated claims" not in json.dumps(result)
    snippet, page, citation = [r["data"]["value"] for r in results]
    assert snippet["content"] == {"snippet": "Actual returned snippet"}
    assert page["reading"]["scope"] == "citation_only"
    assert page["reading"]["action"] == "open_page"
    assert page["reading"]["full_text_available"] is False
    assert page["content"] == {}
    assert citation["reading"]["scope"] == "citation_only"
    assert citation["content"] == {}
    assert [web_index(item)["reading_kind"] for item in results] == [
        "web_discovery", "source_metadata", "source_metadata"
    ]
    assert snippet["reading"]["text_origins"] == {"snippet": "search_result_excerpt"}
    assert web_index(results[0])["source"]["url"] == "https://wals.info/"


def test_failed_and_invalid_sources_are_not_successful_reads():
    response = {
        "output": [
            {
                "type": "web_search_call",
                "status": "failed",
                "action": {"type": "search", "sources": [{"url": "https://example.org"}]},
            },
            {
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "search",
                    "sources": [
                        {"url": "javascript:alert(1)"},
                        {"title": "Missing URL"},
                        {"url": "https://[broken"},
                        {"url": "https://invalid host/path"},
                    ],
                },
            },
        ]
    }
    assert web_artifacts(response, research_id="owned") == []


@pytest.mark.parametrize(
    ("action", "kind", "scope"),
    [
        ({"type": "search", "query": "demonstratives"}, "search", "search_snippet"),
        ({"type": "openPage"}, "open_page", "citation_only"),
        ({"type": "findInPage", "pattern": "stem"}, "find_in_page", "citation_only"),
        ({"type": "other"}, "other", "citation_only"),
    ],
)
def test_native_web_receipts_preserve_the_observed_reading_scope(action, kind, scope):
    """Replay the four CLI event shapes without relying on a private session export."""
    from grammosaic.platform.codex_web import WebSearch

    url = "https://wals.info/chapter/42"
    item = {
        "type": "Extension", "kind": "web.search", "id": "call-one",
        "query": "demonstratives",
        "action": {**action, **({"url": url} if kind in {"open_page", "find_in_page"} else {})},
        "results": [{
            "ref_id": "ref-one", "url": url, "title": "Demonstratives",
            "snippet": "A line of text", "signature": "opaque", "authors": ["unverified"],
        }],
    }
    web = WebSearch(enabled=True)
    web.observe(item, done=False)
    web.observe(item, done=True)
    web.observe(item, done=True)
    response = {"web_calls": list(web.completed.values())}
    [result] = web_artifacts(response, research_id="isolated-probe")
    ToolResult.model_validate(result)
    value = result["data"]["value"]
    assert value["source"]["url"] == url
    assert value["source"]["authors"] == []
    assert value["reading"]["action"] == kind
    assert value["reading"]["scope"] == scope
    assert value["reading"]["full_text_available"] is False
    assert value["content"] == ({"snippet": "A line of text"} if kind == "search" else {})
    assert "opaque" not in json.dumps(result)


def test_empty_native_search_creates_no_evidence_from_query_text():
    from grammosaic.platform.codex_web import WebSearch

    web = WebSearch(enabled=True)
    web.observe(
        {"id": "no-hits", "action": {"type": "search", "query": "grammar"}, "results": []},
        done=True,
    )
    response = {"web_calls": list(web.completed.values())}
    assert web.metrics()["codex_web_actions"] == 1
    assert web_artifacts(response, research_id="isolated-probe") == []


def test_native_receipts_saved_atomically_in_owned_artifact_store(tools):
    from uuid import uuid4

    from sqlalchemy import select

    from grammosaic.app.storage import EventRow, TaskRow
    from grammosaic.assistant.tasks.session import saved_evidence
    from grammosaic.assistant.tasks.store import StartTask, TaskStore
    from tests.fixtures.assistant.tools import begin

    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    research = tools.service.get(ctx.owner, ctx.research_id)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(operation_id=uuid4().hex, expected_version=research["version"], question="Read"),
    )
    response = {
        "id": "saved-native",
        "output": [
            {
                "type": "web_search_call",
                "id": "page",
                "status": "completed",
                "action": {"type": "open_page", "url": "https://example.com"},
                "page": {"title": "Example Domain"},
                "signature": "ONLY_RAW_REPLAY",
            }
        ],
    }
    assert store.write(task["id"], 1, "model_completed", {"response": response})
    reference = web_artifacts(response, research_id=ctx.research_id)[0]["result_ref"]
    artifact = saved_evidence(tools.service, ctx.owner, ctx.research_id, reference)
    assert artifact["research_id"] == ctx.research_id
    assert artifact["result_ref"] == reference
    assert "ONLY_RAW_REPLAY" not in json.dumps(artifact)
    with store.database.session() as session:
        event = session.scalars(
            select(EventRow).where(EventRow.task_id == task["id"]).order_by(EventRow.id.desc())
        ).first()
        assert event.payload["data"]["response"] == response
        assert event.payload["data"]["saved_web_sources"][0]["result_ref"] == reference
        row = session.get(TaskRow, task["id"])
        row.status = "stopped"
        session.commit()
    response["id"] = "cancelled-native"
    assert not store.write(task["id"], 1, "model_completed", {"response": response})


from tests.fixtures.assistant.tools import tools as tools  # noqa: E402, F401


def test_visible_native_citations_preserve_unicode_offsets_and_original_items():
    from grammosaic.assistant.workflows.web_citations import visible_message

    item = {
        "type": "message",
        "role": "assistant",
        "content": [
            {
                "type": "output_text",
                "text": "中文😀事实。后续说明。",
                "annotations": [
                    {
                        "type": "url_citation",
                        "start_index": 0,
                        "end_index": 5,
                        "url": "https://example.org/a",
                        "title": "来源甲",
                    },
                    {
                        "type": "url_citation",
                        "start_index": 0,
                        "end_index": 5,
                        "url": "https://example.org/b(x)",
                        "title": "来源[乙]",
                    },
                    {
                        "type": "url_citation",
                        "start_index": 0,
                        "end_index": 5,
                        "url": "https://example.org/a",
                        "title": "重复",
                    },
                ],
            }
        ],
    }
    original = deepcopy(item)
    assert (
        visible_message(item)
        == "中文😀事实 [来源甲](https://example.org/a) [来源\\[乙\\]](https://example.org/b%28x%29)。后续说明。"
    )
    assert item == original


def test_visible_native_citations_reject_unsafe_urls_and_tolerate_invalid_offsets():
    from grammosaic.assistant.workflows.web_citations import visible_message

    item = {
        "content": [
            {
                "type": "output_text",
                "text": "https://example.org/",
                "annotations": [
                    {
                        "type": "url_citation",
                        "start_index": -1,
                        "end_index": 999,
                        "url": "https://example.org/",
                        "title": "原文",
                    },
                    {
                        "type": "url_citation",
                        "start_index": 0,
                        "end_index": 5,
                        "url": "javascript:alert(1)",
                    },
                    {
                        "type": "url_citation",
                        "start_index": 0,
                        "end_index": 5,
                        "url": "https://example.org/\nattack",
                    },
                ],
            }
        ]
    }
    assert visible_message(item) == "https://example.org/ [原文](https://example.org/)"


def test_stage_event_uses_same_visible_citations_without_modifying_raw_event():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.session import event_view
    from grammosaic.assistant.workflows.web_citations import visible_message

    message = {
        "type": "message",
        "role": "assistant",
        "content": [
            {
                "type": "output_text",
                "text": "事实。",
                "annotations": [
                    {
                        "type": "url_citation",
                        "url": "https://example.org/",
                        "title": "来源",
                        "start_index": 0,
                        "end_index": 2,
                    }
                ],
            }
        ],
    }
    event = SimpleNamespace(
        id=1,
        task_id="task",
        generation=1,
        payload={
            "kind": "model_completed",
            "data": {"response": {"output": [message, {"type": "function_call"}]}},
        },
    )
    original = deepcopy(event.payload)
    assert event_view(event)["text"] == visible_message(message)
    assert event.payload == original

def test_page_evidence_keeps_returned_text_separate_from_work_completeness():
    from grammosaic.app.evidence.references import web_reading_metadata
    from grammosaic.assistant.tasks.writing_sources import source_entries

    page = {
        "source": {"kind": "web", "title": "A title", "url": "https://example.org/paper"},
        "reading": {"scope": "page_read", "full_text_available": False},
        "content": {"text": "A genuine passage."},
    }
    receipt = {"tool": "literature.web", "status": "ok", "data": {"value": page}, "result_ref": "R"}
    assert web_index(receipt)["reading"] == {"scope": "page_read", "work_coverage": "unverified"}
    assert source_entries({"R": receipt})["R"]["reading"]["work_coverage"] == "unverified"
    assert page["reading"]["full_text_available"] is False
    page["content"] = {"passages": ["# A title"]}
    assert web_reading_metadata(page) == {"scope": "title_only"}
    assert not source_entries({"R": receipt})
