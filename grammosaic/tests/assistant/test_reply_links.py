"""Delivery links retain original locations independently of a thread's short aliases."""

import pytest

from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import evidence_links
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import RecordTarget
from tests.fixtures.assistant.source_receipts import source, task
from tests.fixtures.assistant.tools import begin, tools  # noqa: F401


@pytest.mark.parametrize("kind", ["answer", "finish"])
def test_inline_citation_survives_delivery_and_points_back_to_the_answer(tools, kind):  # noqa: F811
    store = TaskStore(tools.service, tools.config)
    ctx = begin(tools)
    task(tools, ctx, store)
    root = source(ctx, store, "literature.contents", {
        "source": {"title": "An original study"},
        "units": [{"text": "A neighbouring paragraph."}, {"text": "Selected text.", "page": 8}],
    })
    agent = ResearchAgent(tools, ctx)
    ptr = "/data/value/units/1/text"
    href = agent.handles.references[root] + "#" + ptr
    step = {"kind": kind, "text": f"[原文]({href}) [缺页](E1#/data/value/units/2/text)"}
    if kind == "finish":
        step["disposition"] = "answer"
    result = agent.apply(Decision.model_validate({"step": step}))
    assert store.write(ctx.task_id, ctx.task_generation, "result", result, status="succeeded")
    ctx_ids = ctx.owner, ctx.research_id
    agent.handles.locations.clear()
    for reply in (store.get(*ctx_ids, ctx.task_id, include_products=True), *store.list(*ctx_ids)):
        assert list(reply["reply_links"]) == [href]
        assert "inline_links" not in reply["result"]
        target = reply["reply_links"][href]
        assert target["kind"] == "evidence"
        passage = RecordTarget.model_validate(target["location"])
        assert passage == RecordTarget(kind="passage", id=root, pointer=ptr)
    trace = read_trace(tools.service, *ctx_ids, passage)
    assert trace.original["reading"]["location"]["page"] == 8
    assert trace.original["content"]["text"] == "Selected text."
    answer = RecordTarget(kind="task", id=ctx.task_id)
    [used] = [link for link in trace.uses if link.target == answer]
    assert used.label == "助手答复"
    assert used.detail == "Check the cited works."
    [link] = [item for item in read_trace(tools.service, *ctx_ids, answer).inputs
              if item.target == passage]
    assert link.detail == "原文"


def test_link_requires_issued_alias_and_owned_original_across_a_reread():
    ptr = "/data/value/units/0/text"
    parent = {"tool": "literature.contents", "status": "ok", "result_ref": "result:parent",
              "research_id": "study", "data": {"value": {"units": [{"text": "original"}]}}}
    reader = {"tool": "evidence.result", "status": "ok", "result_ref": "result:reader",
              "research_id": "study", "object_ref": "result:parent#" + ptr,
              "data": {"value": "original"}}
    other = {**parent, "research_id": "other", "result_ref": "result:other"}
    results = {r["result_ref"]: r for r in (parent, reader, other)}
    handles = EvidenceHandles()
    handles.register(reader)
    handles.register(other)
    handles.register_history("result:parent#" + ptr)
    text = (
        "[引文](E1#/data/value) [同一出处](H1) [错误研究](E2) [不存在](E9) "
        "[猜的](result:parent) [日志](E1#/input) `[示例](E1)`"
    )
    links = evidence_links("study", text, handles, results.__getitem__)
    assert set(links) == {"E1#/data/value", "H1"}
    assert links["E1#/data/value"] == links["H1"]
    assert links["H1"]["id"] == parent["result_ref"]
    assert links["H1"]["location"]["pointer"] == ptr
    assert not evidence_links("study", text, handles, {reader["result_ref"]: reader}.get)
