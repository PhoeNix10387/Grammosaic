"""Evidence supplied to the next decision and the immutable source have different lifetimes."""

import asyncio
import json
from copy import deepcopy

import pytest

from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.working_evidence import EvidenceWindow
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def reading(ref, value, tool="source.excerpt"):
    return {"tool": tool, "status": "ok", "result_ref": ref, "data": {"value": value}}


def shown(window, event):
    ref = event["result_ref"]
    return json.loads(window.project(ref, json.dumps(event, ensure_ascii=False)))


def put(window, event, **kwargs):
    window.observe(event["result_ref"], event, **kwargs)


def test_sources_survive_comparison_and_retire_only_on_their_own_successful_binding():
    w = EvidenceWindow()
    wording = "Quotation from a particular edition. " * 45
    a, b, c = [reading(f"E{i}", wording) for i in range(1, 4)]
    for original in (a, b):
        put(w, original)
    w.begin_batch()
    put(w, c)
    w.begin_batch()
    for original in (a, b, c):
        assert shown(w, original) == original
    failed = reading("E4", {"status": "failed", "source_refs": ["E1"]}, "record.write")
    put(w, failed, is_read=False)
    unchanged = reading("E5", {"action": "noop", "source_refs": ["E1"]}, "record.write")
    unchanged["data"]["feedback"] = {"effective": False}
    put(w, unchanged, is_read=False)
    assert shown(w, a) == a
    correction = reading(
        "E6",
        {
            "id": "j2",
            "summary": "Only this edition qualifies.",
            "supersedes": ["j1"],
            "evidence_refs": ["E1"],
        },
        "record.write",
    )
    put(w, correction, is_read=False)
    assert shown(w, a)["used_in"] == "E6"
    assert shown(w, a)["original_read"]["arguments"]["result_ref"] == "E1#/data/value"
    assert shown(w, b) == b and shown(w, c) == c
    w.begin_batch()
    assert shown(w, correction)["data"]["value"] == correction["data"]["value"]


def test_extended_selection_recovers_issued_body_and_survives_unrelated_acquisitions():
    w = EvidenceWindow()
    events = [reading(f"E{i}", {"row": i, "wording": "A sentence. " * 100}) for i in range(5)]
    original = deepcopy(events)
    for event in events:
        w.begin_batch()
        put(w, event)
    assert "data" not in shown(w, events[0])
    assert w.select(["E0", "E1#/data/value", "unknown"]) == ["unknown"]
    for event in events[:2]:
        assert shown(w, event) == event
    w.begin_batch()
    put(w, reading("E6", {"x": "unrelated"}))
    assert shown(w, events[0]) == events[0]
    assert w.select([]) == []
    assert "data" not in shown(w, events[0])
    w.handoff({"E4", "E6"})
    assert w.select(["E0"]) == ["E0"]
    assert original == events


def test_two_entries_can_share_an_exact_source_but_identical_wording_alone_cannot():
    w = EvidenceWindow()
    value = {"n": 7, "scope": "observed records", "text": "Source words. " * 75}
    a, b = reading("E1", value), reading("E2", value)
    for e in (a, b):
        put(w, e)
    w.begin_batch()
    reread = reading("E3", value, "evidence.result")
    put(w, reread, arguments={"result_ref": "E1#/data/value"})
    assert shown(w, reread) == reread
    assert shown(w, a)["same_observation_in"] == "E3"
    assert shown(w, b) == b
    w.begin_batch()
    filtered = reading("E4", {**value, "n": 4}, "evidence.result")
    put(w, filtered, arguments={"result_ref": "E1#/data/value"})
    assert shown(w, filtered) == filtered
    assert shown(w, reread) == reread
    assert w.select(["E1"]) == []
    assert shown(w, a) == a


def test_first_view_is_repeatable_until_an_accepted_decision_and_failed_feedback_is_intact():
    w = EvidenceWindow()
    value = {"code": "x" * 2000}
    direct = reading("E1", value)
    diagnostic = {**reading("E2", {}), "status": "error", "error": {"message": "Missing edition"}}
    put(w, direct)
    put(w, diagnostic)
    for _ in range(3):
        assert shown(w, direct) == direct
    for i in range(3, 6):
        w.begin_batch()
        put(w, reading(f"E{i}", {"different": i}))
    assert "data" not in shown(w, direct)
    assert shown(w, diagnostic) == diagnostic


def test_an_operational_overview_cannot_keep_a_whole_explicit_read_alive():
    w = EvidenceWindow()
    stdout = "Reasons for the observed distribution. " * 160
    report = reading(
        "E2",
        {
            "id": "run",
            "status": "succeeded",
            "stdout": stdout,
            "environment": {"packages": ["package"] * 250},
        },
        "code.read",
    )
    source = reading("E1", {"text": "Wording in the original manuscript. " * 100})
    put(w, source)
    w.begin_batch()
    put(w, report, arguments={"return_stdout": True})
    assert shown(w, report) == report
    w.begin_batch()
    other = reading("E3", {"other": "a different question"})
    put(w, other)
    assert shown(w, report)["data"]["value"]["stdout"] == stdout
    assert shown(w, source) == source
    w.begin_batch()
    put(w, reading("E4", {"side": "another source"}))
    location = shown(w, report)
    assert stdout not in json.dumps(location)
    assert location["stdout_read"]["arguments"]["result_ref"] == "E2#/data/value/stdout"
    assert w.select(["E2"]) == []
    assert shown(w, report) == report


def test_native_selection_can_accompany_a_normal_read_and_reports_unavailable_handles(tools):
    agent = ResearchAgent(tools, begin(tools), TaskRequirements(allowed_tools=["research.context"]))

    def call(identity, name, arguments):
        return {
            "type": "function_call",
            "call_id": identity,
            "name": name,
            "arguments": json.dumps(arguments),
        }

    class Client:
        n = 0
        ref = None

        async def respond(self, **request):
            self.n += 1
            outputs = {
                m["call_id"]: json.loads(m["output"])
                for m in request["input"]
                if m.get("type") == "function_call_output"
            }
            if self.n == 1:
                return {"output": [call("initial", "research__context", {})]}, {}
            if self.n == 2:
                self.ref = outputs["initial"]["result_ref"]
                return {
                    "output": [
                        call(
                            "retain", "tools", {"names": [], "keep_readings": [self.ref, "missing"]}
                        ),
                        call("another", "research__context", {}),
                    ]
                }, {}
            assert self.n == 3
            assert outputs["retain"]["kept_readings"] == [self.ref]
            assert outputs["retain"]["not_in_segment"] == ["missing"]
            assert outputs["another"]["status"] == "ok"
            return response({"step": {"kind": "answer", "text": "The comparison is ready."}}), {}

    client = Client()
    result = asyncio.run(agent.run(client, {"current_request": {"text": "Compare the readings."}}))
    assert result["text"] == "The comparison is ready."
    assert client.n == 3


@pytest.mark.parametrize("payload_key", ["items", "value"])
def test_later_request_size_is_independent_of_the_size_of_an_unused_new_reader(payload_key):
    def later_output(repetitions):
        w = EvidenceWindow()
        original = {
            "tool": "new_domain.source_read",
            "status": "ok",
            "result_ref": "E1",
            "data": {payload_key: [{"text": "同一条原文" * repetitions, "edition": "a"}]},
        }
        put(w, original)
        assert shown(w, original) == original
        for ref in ("E2", "E3", "E4"):
            w.begin_batch()
            put(w, reading(ref, {"text": "Independent material " * 40}))
        cold = shown(w, original)
        assert cold["original_read"]["arguments"] == {"result_ref": f"E1#/data/{payload_key}"}
        w.select(["E1"])
        assert shown(w, original) == original
        return cold

    assert later_output(100) == later_output(20000)
