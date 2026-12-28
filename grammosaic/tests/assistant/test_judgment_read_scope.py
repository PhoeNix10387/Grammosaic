"""Only question versions actually supplied to this decision can bind an assessment."""

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt


def prompt(hosted, state=None):
    frame = {"inquiry": {
        "focus": "other",
        "questions": [{"id": q, "version": 1} for q in ("one", "two", "other")],
    }}
    if hosted:
        return HostedPrompt(frame, [], SkillRegistry(), state or {}, EvidenceHandles())
    return SessionPrompt(frame, [], SkillRegistry())


def show(surface):
    surface.messages("guidance", [], [])
    return surface.direction_seen["decisions"]


def read(surface, question, decision, *, status="current", version=1):
    before = surface.direction_seen
    surface.extend([{
        "type": "function_call", "name": "workspace__read",
        "call_id": decision, "arguments": "{}",
    }])
    surface.append_output(decision, {
        "tool": "workspace.read", "status": "ok", "result_ref": "result:" + decision,
        "data": {"judgments": {
            "question_id": question, "version": version,
            "answers": [{
                "record_id": "shared", "question_id": question, "decision_id": decision,
                "statement": "The same claim may serve different questions.",
                "status": status,
            }],
        }},
    })
    assert surface.direction_seen == before
    return show(surface)


@pytest.mark.parametrize("hosted", [False, True])
def test_repeat_read_replaces_only_its_question_and_history_never_authorizes(hosted):
    surface = prompt(hosted)
    assert show(surface) == {}
    assert read(surface, "one", "first") == {"one": {"shared": "first"}}
    assert read(surface, "two", "second", status="pending") == {
        "one": {"shared": "first"}, "two": {"shared": "second"},
    }
    assert read(surface, "one", "third") == {
        "one": {"shared": "third"}, "two": {"shared": "second"},
    }
    assert not read(surface, "one", "retired", status="history").get("one")
    assert not read(surface, "two", "changed", version=2).get("two")
    assert surface.direction_seen["versions"]["two"] == 1
    assert surface.direction_seen["focus"] == "other"


def test_cli_judgment_read_survives_ordinary_steps_but_not_compaction_or_new_thread():
    surface = prompt(True)
    show(surface)
    read(surface, "one", "first")
    surface.extend([])
    assert show(surface) == {"one": {"shared": "first"}}
    assert show(prompt(True, surface.state)) == {}
    read(surface, "one", "unsent")
    surface.discard_unsent()
    assert surface.direction_seen["decisions"] == {"one": {"shared": "first"}}
    surface.extend([])
    surface.state["compacted"] = True
    assert show(surface) == {}
    assert read(surface, "one", "fresh") == {"one": {"shared": "fresh"}}
    surface.extend([])
    surface.recover([])
    assert surface.direction_seen["decisions"] == {}


def test_local_compact_locator_requires_reopening_the_reading():
    surface = prompt(False)
    show(surface)
    read(surface, "one", "first")
    read(surface, "two", "second")
    assert "one" not in read(surface, "two", "third")
    assert surface.select_readings(["result:first"]) == []
    assert show(surface)["one"] == {"shared": "first"}


@pytest.mark.parametrize("interrupted", [False, True])
def test_cli_recovery_authorizes_only_the_reissued_batch(interrupted):
    surface = prompt(True)
    show(surface)
    read(surface, "one", "old")
    read(surface, "two", "recent")
    if interrupted:
        surface.resume_after_interjection()
    surface.recover([])
    assert surface.direction_seen["decisions"] == {"two": {"shared": "recent"}}


def test_report_snapshot_and_failed_reads_cannot_bind_a_decision():
    from grammosaic.assistant.tasks.discussion_scope import observe_judgments

    reads = {}
    snapshot = {"question_id": "one", "version": 1, "answers": [{
        "question_id": "one", "record_id": "shared", "status": "current", "decision_id": "old",
    }]}
    for tool, status in (("workspace.report.read", "ok"), ("evidence.result", "ok"),
                         ("workspace.read", "error")):
        observe_judgments(reads, "call", {
            "tool": tool, "status": status, "data": {"judgments": snapshot},
        })
    assert not reads
