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


def test_active_sample_keeps_scientific_payload_and_can_reopen_exact_reading():
    w = EvidenceWindow()
    event = reading("E1", {"variables": [{"scope": "nouns", "effective_category_rules": {"?": "missing"}}],
                           "descriptive": {"common_units": 7, "candidate_units": 9, "conditions": ["per language"]}},
                    "exploration.read")
    event.update(projection="descriptive_statistics", detail_reads={"/x": {"records": 3}},
                 reading_note="First reading.")
    put(w, event)
    assert shown(w, event) == event
    w.begin_batch()
    compact = shown(w, event)
    assert compact["original_read"]["arguments"]["result_ref"] == "E1#/data/value"
    assert compact["data"] == event["data"] and "detail_reads" not in compact
    assert w.select(["E1#/data/value"]) == []
    assert shown(w, event) == event


def test_cross_domain_reads_keep_scoped_counts_and_the_selected_original_until_replaced():
    w = EvidenceWindow()
    column = {"column_id": "adopted", "unit": "source row", "scope": {"region": "A"},
              "source_code_counts": [{"code": "yes", "source_cell_counts": [{"value": "1", "observations": 4}]}],
              "coverage": {"observed_units": 7, "unobserved_units": 2}}
    sample = reading("sample", {"variables": [column], "descriptive": {"common_units": 6, "total_weight": 6}},
                     "exploration.read")
    sample["projection"] = "descriptive_statistics"
    source = reading("passage", {"text": "Verified wording. " * 40}, "evidence.result")
    source["projection"] = "selected_search_passage"
    put(w, sample)
    put(w, source)
    for ref in ("a", "b", "c"):
        w.begin_batch()
        put(w, reading(ref, {"text": "Unrelated details. " * 50}))
    counts = shown(w, sample)["distribution_counts"]
    assert counts["source_code_counts"] == column["source_code_counts"]
    assert counts["scope"] == column["scope"] and counts["coverage"] == column["coverage"]
    assert counts["sample"]["common_units"] == 6
    assert shown(w, source)["data"] == source["data"]
    w.begin_batch()
    put(w, {**source, "result_ref": "different passage"})
    put(w, reading("next distribution", {"variables": []}, "exploration.read"))
    assert "data" not in shown(w, source) and "distribution_counts" not in shown(w, sample)
    assert shown(w, source)["original_read"]


def test_linked_sample_keeps_code_meaning_when_its_source_definition_leaves_the_desk():
    w = EvidenceWindow()
    definition = reading("definition", {"measurement": {"id": "m", "definition": "Long source text. " * 99,
        "name": "Attestation", "value_domain": {"categories": [{"code": "0", "description": "absent"}]}},
        "interpretations": [{"statement": "Only nouns.", "limitations": ["Not verbs."]}]}, "measurement.read")
    put(w, definition)
    w.begin_batch()
    sample = reading("sample", {"variables": [{"meaning_from": {"call_id": "definition",
        "result_ref": "definition", "fields": ["measurement", "interpretation_summary"]}}]}, "exploration.read")
    put(w, sample)
    w.begin_batch()
    put(w, reading("passage", {"text": "Unrelated passage."}))
    kept = shown(w, definition)
    assert "Long source text" not in str(kept)
    fields = kept["linked_column_meaning"]
    assert fields["measurement"]["value_domain"]["categories"][0]["description"] == "absent"
    assert fields["interpretation_summary"][0]["limitations"] == ["Not verbs."]
    w.begin_batch()
    put(w, reading("other", {"text": "Another passage."}))
    assert "linked_column_meaning" not in shown(w, definition)
    w.select(["sample"])
    assert shown(w, definition)["linked_column_meaning"] == fields
    w.select(["definition"])
    assert shown(w, definition) == definition


def test_navigation_is_consumed_only_by_a_decision_and_remains_rediscoverable():
    from grammosaic.assistant.tasks.session import SessionPrompt

    prompt = SessionPrompt({}, [], None)
    receipt = {"opened_tools": ["literature.keyword"], "catalogue": {"results": [
        {"query": "compare", "choose": ["open:model comparison", "open:compare samples"], "groups": []}
    ]}}
    prompt.append_output("c1", receipt, navigation=True)
    def projected():
        return json.loads(next(prompt.outgoing_exchanges())["output"])
    prompt.extend([{"type": "reasoning"}])
    assert projected() == receipt
    prompt.extend([{"type": "function_call", "call_id": "c2"}])
    assert projected() == {"opened_tools": ["literature.keyword"], "rediscover": ["discover:compare"],
                           "choices": {"compare": receipt["catalogue"]["results"][0]["choose"]}}
    assert json.loads(prompt.exchanges[0]["output"]) == receipt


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

def test_requested_source_code_stays_readable_while_validating_its_result():
    w = EvidenceWindow()
    event = reading("E3", "original script body\n" * 100, "evidence.result")
    origin = "E1#/data/value/code"
    put(w, event, arguments={"result_ref": origin})
    w.begin_batch()
    put(w, reading("table", {"value": "Count according to the saved script."}))
    assert shown(w, event)["data"]["value"] == event["data"]["value"]
    w.begin_batch()
    put(w, reading("other", {"value": "Unrelated observation."}))
    retired = shown(w, event)
    assert "data" not in retired
    assert retired["original_read"]["arguments"]["result_ref"] == origin
    assert w.select([origin]) == []
    assert shown(w, event)["data"] == event["data"]


def test_retired_script_preserves_the_exact_execution_and_source_without_its_body():
    w = EvidenceWindow()
    execute = {
        "tool": "code.execute",
        "arguments": {
            "analysis_id": "ac",
            "inherit_inputs_from_run_id": "r1",
            "workspace_snapshot": {
                "entry": "analysis.R",
                "files": [
                    {"name": "analysis.R", "revision": "a"},
                    {"name": "helper.R", "revision": "b"},
                ],
            },
        },
    }
    source = {"tool": "code.workspace", "arguments": {
        "name": "analysis.R", "revision": "a", "action": "read",
    }}
    event = reading("E1", {"name": "analysis.R", "revision": "a", "text": "unneeded lines\n" * 300,
                           "execute": execute, "read": source}, "code.workspace")
    put(w, event)
    assert shown(w,event) == event
    for i in range(3):
        w.begin_batch()
        put(w,reading(f"unrelated{i}", {"value": i}))
    retired = shown(w,event)
    assert "unneeded lines" not in str(retired)
    saved = retired["object_facts"]["saved_code"]
    assert saved["execute"] == execute and saved["read"] == source
    assert w.select([retired["original_read"]["arguments"]["result_ref"]]) == []
    assert shown(w,event) == event
