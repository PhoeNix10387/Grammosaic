"""A question's pairing decision relates to the same frozen read through every delivery path."""

from copy import deepcopy

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.discussion_scope import inquiry_readers
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt
from grammosaic.assistant.workflows.tool_feedback import compact

SAMPLE = "sample:original"
EXACT = SAMPLE + "/exact_glottocode"


def study(question="left", scenario="chosen"):
    return inquiry_readers({
        "focus": question,
        "questions": [{"id": question, "version": 1}],
        "pairings": [{
            "sample_ref": SAMPLE,
            "basis": "adopted_scenario" if scenario else "original_sample",
            **({"scenario_ref": "pairing-scenario:" + scenario} if scenario else {}),
        }],
    })


def prompt(**frame):
    handles = EvidenceHandles()
    frame = handles.encode({"current_request": {"text": "Compare"}, "inquiry": study(), **frame})
    return HostedPrompt(frame, [], SkillRegistry(), {}, handles)


def read(ref=SAMPLE, tool="exploration.diagnose", **fields):
    return {
        "tool": tool, "status": "ok", "result_ref": "result:reading",
        "data": {"value": {
            "sample_ref": ref, "matching": {"selection": "default"},
            "selected": {"units": 10}, **fields,
        }},
    }


def return_reads(p, *results):
    p.messages("guidance", [], [])
    p.extend([{"type": "function_call", "call_id": str(i), "name": result["tool"],
               "arguments": "{}"} for i, result in enumerate(results)])
    for i, result in enumerate(results):
        p.append_output(str(i), p.handles.encode_receipt(result))
    return [m["output"] for m in p.messages("guidance", [], []) if "output" in m]


@pytest.mark.parametrize("interrupted", [True, False])
def test_recovered_reads_use_current_choices_not_the_discarded_projection(interrupted):
    p = prompt()
    original = read()
    other = read(tool="exploration.sample")
    return_reads(p, original, other)
    if interrupted:
        p.resume_after_interjection()
    p.frame["inquiry"] = p.handles.encode(study("right", "another"))
    key = "original_task_operation_receipts" if interrupted else "completed_operations"
    rebuilt = p.recover([])[-1]["content"][key]
    first, second = (op["outcome"] for op in rebuilt)
    assert first["pairing_scope"]["question_id"] == "right"
    assert first["pairing_scope"]["adopted_scenario_not_applied"] == "pairing.2"
    assert "pairing_scope" not in second
    assert "pairing_scope" not in str(p.exchanges) and original == read()
    p.frame["inquiry"] = p.handles.encode(study("right", None))
    assert "pairing_scope" not in str(p.messages("guidance", [], [])[-1]["content"][key])


def test_exact_subset_is_a_distinct_read_of_the_parent_without_assuming_effect():
    p = prompt()
    subset, again, base, unrelated = return_reads(
        p, read(EXACT), read(EXACT), read(), read("sample:other/exact_glottocode")
    )
    scope = subset["pairing_scope"]
    assert scope["computed_on"] == "sample.2"
    assert scope["filtered_from"] == "sample.1" and scope["match_filter"] == "exact_glottocode"
    assert scope["adopted_on_parent"] == "pairing.1"
    assert "adopted_scenario_not_applied" not in scope
    assert base["pairing_scope"]["computed_on"] == "sample.1"
    assert "pairing_scope" not in str([again, unrelated])


@pytest.mark.parametrize("pointer", ["", "/data", "/data/value", "/data/value/selected/units"])
def test_rereading_a_frozen_count_uses_only_the_authorized_parent(pointer):
    parent = read()
    original = deepcopy(parent)
    part = parent
    for name in pointer.split("/")[1:]:
        part = part[name]
    result = {"tool": "evidence.result", "status": "ok", "result_ref": "result:saved",
              "input": {"result_ref": parent["result_ref"] + ("#" + pointer if pointer else "")},
              "data": {"value": part}}
    visible = compact(result, result_lookup=lambda key: parent)
    (reply,) = return_reads(prompt(), visible)
    assert reply["pairing_scope"]["computed_on"] == "sample.1"
    if isinstance(part, int):
        assert reply["data"]["value"] == 10
    assert parent == original and "pairing_scope" not in str(result)
    if pointer:
        other = {**parent, "tool": "code.artifact"}
        fake = compact(result, result_lookup=lambda key: other)
        assert "pairing_scope" not in return_reads(prompt(), fake)[0]


def test_direct_question_reader_and_original_pairing_pages_exclude_scenario_comparisons():
    target = {"kind": "common_sample", "id": SAMPLE}
    trace = {"tool": "workspace.read", "status": "ok",
             "data": {"evidence": {"target": target, "original": {"count": 10}}}}
    for result in (trace, read(tool="exploration.pairing", view="quality"),
                   read(tool="exploration.pairing", view="evidence")):
        assert "pairing_scope" in return_reads(prompt(), result)[0]
    for view in ("alternatives", "changes", "overview", "members"):
        assert "pairing_scope" not in return_reads(
            prompt(), read(tool="exploration.pairing", view=view)
        )[0]


def test_language_roster_uses_the_selected_pairing_and_accepts_its_issued_alias():
    p = prompt()
    original = read(tool="exploration.pairing", view="languages")
    args = {"view": "languages", "sample_ref": SAMPLE,
            "selected_scenario": "pairing-scenario:chosen"}
    encoded = p.handles.encode(args)
    assert encoded["selected_scenario"] == "pairing.1"
    assert p.handles.decode_inputs(encoded) == args
    chosen = read(tool="exploration.pairing", view="languages",
                  selected_scenario=args["selected_scenario"])
    applied, baseline = return_reads(p, chosen, original)
    assert "pairing_scope" not in applied
    assert baseline["pairing_scope"]["adopted_scenario_not_applied"] == "pairing.1"


def test_captured_and_visible_sample_share_context_without_resending_members_on_a_switch():
    sample = {"sample_ref": SAMPLE, "count": 10, "matching": {"language_source": "grambank"}}
    attachment = {"tool": "workspace.reference", "status": "ok",
                  "data": {"kind": "common_sample", "value": sample}}
    screen = {"kind": "common_sample", "source": "screen", **sample}
    for context in ({"requested_reads": [attachment]}, {"object_readings": [screen]},
                    {"requested_reads": [attachment], "object_readings": [screen]}):
        p = prompt(**context)
        first = p.messages("guidance", [], [])[1]["content"]["research_context"]
        scope, = first["pairing_scopes"]
        assert scope["question_id"] == "left"
        assert not p.messages("guidance", [], [])
        p.frame["inquiry"] = p.handles.encode(study("right", "another"))
        changes = p.messages("guidance", [], [])[0]["content"]["research_state_changes"]
        assert "pairing_scopes" in str(changes) and "pairing.2" in str(changes)
        assert "requested_reads" not in str(changes) and "object_readings" not in str(changes)
    assert "pairing_scope" in return_reads(prompt(), attachment)[0]


def test_recovery_with_attachment_carries_one_scope_for_the_current_delivery():
    attachment = {"tool": "workspace.reference", "status": "ok",
                  "data": {"kind": "common_sample", "value": {"sample_ref": SAMPLE}}}
    p = prompt(requested_reads=[attachment])
    first, again = return_reads(p, read(), read())
    assert "pairing_scope" in first and "pairing_scope" not in again
    rebuilt = p.recover([])
    assert len(rebuilt[1]["content"]["research_context"]["pairing_scopes"]) == 1
    assert "pairing_scope" not in str(rebuilt[-1]["content"]["completed_operations"])


def test_related_sample_summary_does_not_change_other_observations_or_receipt_inputs():
    for name, value in (
        ("exploration.read", {"descriptive": {"sample_ref": SAMPLE, "common_units": 7}}),
        ("data.connections", {"summary": {"matched_sample": {"sample_ref": SAMPLE}}}),
    ):
        parent = {"tool": name, "status": "ok", "result_ref": "result:original",
                  "data": {"value": value}, "input": {"sample_ref": SAMPLE}}
        assert "pairing_scope" in return_reads(prompt(), parent)[0]
        for pointer in ("/input/sample_ref", "/data/value/observations/0"):
            other = {"tool": "evidence.result", "status": "ok", "result_ref": "result:other",
                     "input": {"result_ref": "result:original#" + pointer},
                     "data": {"value": SAMPLE}}
            copied = compact(other, result_lookup=lambda _, source=parent: source)
            assert "frozen_sample" not in copied
            assert "pairing_scope" not in return_reads(prompt(), copied)[0]
