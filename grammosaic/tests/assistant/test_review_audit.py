"""A review shares the task journal, while its messages belong to a different reader."""

import json
import zlib

import pytest

from grammosaic.assistant.tasks.evidence_delivery import audit, bind_receipts
from grammosaic.assistant.tasks.session import recent_history
from grammosaic.assistant.tasks.usage import ResearchUsage
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.research.task_admission import QuestionWaiting
from grammosaic.storage.workspace import ModelResponseRow, TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, task
from tests.fixtures.workspace import clients as clients

REVIEW = {"review_id": "review-1", "review_step": "initial", "call_id": "inner"}
REQUEST = {**REVIEW, "name": "research_review", "source": "surrogate", "input": []}


def _metrics(thread, tokens):
    return {
        "codex_thread_id": thread, "codex_resumed": False,
        "codex_thread_usage": {
            "input_tokens": tokens, "cached_input_tokens": 4, "output_tokens": 1,
        },
    }


def _running(lab):
    row = start(lab, "Check the selection")
    assert lab.runtime.store.write(row["id"], 1, "progress", {"text": "Reading"}, status="running")
    return lab.owner, lab.research["id"], row["id"]


def test_review_cannot_publish_web_title_or_enter_parent_replay(action_lab):
    lab = action_lab
    address = _running(lab)
    owner, study, identity = address
    store = lab.runtime.store
    web = {"type": "web_search_call", "status": "completed", "action": {"type": "search"}}
    assert store.write(identity, 1, "model_completed", {
        "call_id": "earlier", "response": {"output": [web], "research_title": "Parent title"},
    })
    assert store.write(identity, 1, "model_started", REQUEST)
    response = {
        "research_title": "Private review title",
        "web_calls": [{
            "action": "search", "id": "search",
            "sources": [{"url": "https://example.org/private", "snippet": "Private snippet"}],
        }],
        "output": [
            {"type": "message", "role": "assistant",
             "content": [{"type": "output_text", "text": "Private review response"}]},
            {"type": "function_call", "name": "finish"},
        ],
    }
    assert store.write(
        identity, 1, "model_completed", {**REVIEW, "response": response},
        thread_checkpoint=lambda *_: pytest.fail("Review advanced parent cursor"),
    )
    with store.database.session() as session:
        assert session.get(TaskRow, identity).payload["draft_title"]["text"] == "Parent title"
    saved = store.events(*address)[-1]["data"]
    assert saved["response"] == response and not saved["tool_narration_public"]
    assert "saved_web_sources" not in saved
    assert not store.artifacts(*address)
    public = lab.a.get(f"{lab.root}/tasks/{identity}/events")
    assert public.status_code == 200 and "Private" not in public.text
    assert all(
        event["data"]["review_step"] == "initial" and "review_id" not in event["data"]
        for event in public.json()[-2:]
    )
    assert store.write(identity, 1, "result", {"text": "Parent answer"}, status="succeeded")
    child = start(lab, "Follow up", parent_id=identity)
    history = recent_history(lab.service, owner, study, child["id"])
    assert any(web in item.get("native_web_output", []) for item in history)
    assert "Private" not in str(history)


def test_nested_review_does_not_deliver_the_original_to_pending_native_parent(action_lab):
    lab = action_lab
    address = _running(lab)
    _, study, identity = address
    store = lab.runtime.store
    handles = EvidenceHandles()
    receipt = {
        "tool": "code.artifact", "result_ref": "result:table", "status": "ok",
        "data": {"value": {
            "run_id": "run", "name": "table.csv", "sha256": "hash",
            "selection": {"row_indices": [2], "columns": ["count"], "rows": [["7"]]},
        }},
    }
    handles.register(receipt)
    assert store.write(identity, 1, "tool_completed", {
        "tool": receipt["tool"], "result_ref": receipt["result_ref"],
    }, artifact=receipt)
    emit = bind_receipts(lambda *args: store.write(identity, 1, *args), handles)
    assert emit("model_started", {"call_id": "outer", "input": [], "tool_exchange": "native"})
    callback = {"call_id": "outer", "callback_id": "cb1"}
    assert emit("native_request", {**callback, "input": {}})
    # Even a receipt-shaped input must not inherit the parent alias or count as
    # delivered to the parent while its callback is still waiting.
    messages = [
        {"type": "function_call_output", "output": json.dumps(item)}
        for item in (handles.encode_receipt(receipt), receipt)
    ]
    assert emit("model_started", {**REQUEST, "input": messages})
    event = store.events(*address)[-1]
    archived = store.model_request(*address, event["id"])
    assert archived["input"] == messages and "receipt_refs" not in archived
    assert emit("model_completed", {**REVIEW, "response": {}, "metrics": _metrics("new", 23)})
    assert store.evidence_delivery(*address) == []
    usage = ResearchUsage(store.database)
    assert usage.total(study) == (23, False)
    assert emit("native_feedback", {**callback, "input": {"results": [receipt]}})
    assert store.evidence_delivery(*address)[0]["status"] == "unknown"
    assert emit("model_completed", {
        "call_id": "outer", "response": {},
        "metrics": {**_metrics("parent", 37), "codex_feedback_ids": ["cb1"]},
    })
    assert usage.total(study) == (60, False)
    [reading] = store.evidence_delivery(*address)
    assert reading["call_id"] == "outer" and reading["status"] == "delivered"
    with store.database.session() as session:
        gaps = []
        assert audit(session, study, identity, through_event_id=event["id"], gaps=gaps) == []
        assert not gaps


def test_recovery_preserves_review_attempt_and_reconciles_late_usage_once(action_lab):
    lab = action_lab
    address = _running(lab)
    _, study, identity = address
    store = lab.runtime.store
    assert store.write(identity, 1, "model_started", {
        "name": "parent", "source": "surrogate", "call_id": "outer", "input": [],
    })
    assert store.write(identity, 1, "model_started", REQUEST)
    assert not store.recover(task_ids=[identity])
    assert task(lab, identity)["status"] == "interrupted"
    parent, review = [
        event["data"] for event in store.events(*address)
        if event["kind"] == "external_call_unknown"
    ]
    assert "review_id" not in parent and parent["call_id"] == "outer"
    assert review.items() >= REVIEW.items() and review["automatic_replay"] is False
    usage = ResearchUsage(store.database)
    assert usage.total(study) == (0, True)
    late = {**REVIEW, "metrics": _metrics("new", 23), "response": {"research_title": "Private"}}
    assert not store.write(identity, 1, "model_completed", late)
    for _ in range(2):
        store.late_audit(identity, 1, "model_completed", late)
    assert usage.total(study) == (23, True)
    store.late_audit(identity, 1, "model_failed", {
        "call_id": "outer", "metrics": _metrics("parent", 37), "outcome": "unknown",
    })
    assert usage.total(study) == ResearchUsage(store.database).total(study) == (60, False)
    assert not task(lab, identity)["result"]


def test_queued_interjection_blocks_review_redispatch_but_keeps_first_receipt(action_lab):
    lab = action_lab
    address = _running(lab)
    _, study, identity = address
    store = lab.runtime.store
    assert store.write(identity, 1, "model_started", REQUEST)
    queued = start(lab, "Stop the comparison")
    assert not store.write(queued["id"], 1, "model_started", REQUEST)
    assert store.write(identity, 1, "model_completed", {
        **REVIEW, "metrics": _metrics("new", 23), "response": {},
    })
    with pytest.raises(QuestionWaiting):
        store.write(identity, 1, "model_started", {
            **REQUEST, "call_id": "another", "review_step": "after_calculation",
        })
    assert ResearchUsage(store.database).total(study) == (23, False)
    assert store.events(*address)[-1]["kind"] == "model_completed"


def test_failure_archive_and_usage_gap_are_separate_from_unsent_attempt(action_lab):
    lab = action_lab
    address = _running(lab)
    _, study, identity = address
    store = lab.runtime.store
    usage = ResearchUsage(store.database)
    assert store.write(identity, 1, "model_started", REQUEST)
    assert store.write(identity, 1, "model_failed", {
        **REVIEW, "outcome": "not_sent", "metrics": {"codex_not_sent": True},
    })
    assert usage.total(study) == (0, False)
    assert store.write(identity, 1, "model_started", {**REQUEST, "call_id": "retry"})
    body = b'{"invalid":"Private response"}'
    assert store.write(identity, 1, "model_failed", {
        **REVIEW, "call_id": "retry", "outcome": "unknown", "response_body": body,
        "metrics": {"codex_usage_incomplete": True},
    })
    failure = store.events(*address)[-1]
    assert "Private" not in str(failure) and failure["data"]["review_id"] == "review-1"
    with store.database.session() as session:
        archive = session.get(ModelResponseRow, failure["id"])
        assert zlib.decompress(archive.compressed) == body
    assert usage.total(study) == (0, True)
