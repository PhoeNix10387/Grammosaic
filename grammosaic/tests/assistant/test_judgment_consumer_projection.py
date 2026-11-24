"""Current check outcomes carry the same scope into memory and object readers."""

from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.record_views import project_findings
from grammosaic.research.records import current_judgment_checks


def entry(identity, **kwargs):
    return MemoryEntry(id=identity, kind="evidence", text=identity, **kwargs)


def check(identity, triggers, outcome="retain", **kwargs):
    return entry(
        identity,
        record_type="reason",
        judgment_review={
            "reviewed_record_id": "finding",
            "trigger_record_ids": triggers,
            "outcome": outcome,
            "reason": "The finding concerns only the observed scope.",
        },
        **kwargs,
    )


def test_latest_checks_are_scoped_per_change_and_inherited_by_correction():
    finding = entry("finding", record_type="finding", status="superseded", superseded_by="revised")
    first = check("initial", ["meaning", "scope"], "pending")
    second = check("resolved-meaning", ["meaning"])
    revised = entry("revised", record_type="finding", supersedes="finding")
    checks = current_judgment_checks([finding, first, second, revised], "revised")
    assert [
        (c.record_id, c.judgment_review.trigger_record_ids, c.judgment_review.outcome)
        for c in checks
    ] == [("initial", ["scope"], "pending"), ("resolved-meaning", ["meaning"], "retain")]
    assert first.judgment_review.trigger_record_ids == ["meaning", "scope"]


def test_withdrawn_check_does_not_survive_as_current_rationale():
    finding = entry("finding", record_type="finding")
    first = check("initial", ["meaning"], status="superseded", superseded_by="withdraw")
    withdraw = entry("withdraw", record_type="reason", supersedes="initial", action="retire")
    assert current_judgment_checks([finding, first, withdraw], "finding") == []


def test_result_reading_keeps_checks_and_filters_addressed_objections():
    finding = entry("finding", record_type="finding", targets=[{"kind": "result", "id": "result"}])
    objection = entry(
        "objection",
        record_type="reason",
        challenges_record_ids=["finding"],
        concern={
            "question": "Does this describe a within-family effect?",
            "why_it_matters": "Different scope",
            "status": "open",
            "conclusion_impact": "Unanswered",
            "next_step_or_reason": "Narrow interpretation",
        },
    )
    reviewed = check("check", ["objection"])
    records = [finding, objection, reviewed]
    finding.judgment_checks = current_judgment_checks(records, finding.id)
    (shown,) = project_findings(records, lambda t: t.id == "result", "result")
    assert shown.linked_concerns == []
    assert shown.judgment_checks == finding.judgment_checks
    assert shown.claim.text == "finding"


def test_closure_is_not_an_extra_result_finding_and_pending_is_explicit():
    target = [{"kind": "result", "id": "result"}]
    current = entry("adopted", record_type="finding", targets=target)
    pending = entry("pending", record_type="finding", targets=target, status="needs_review")
    closure = entry("closure", record_type="finding", targets=target,
                    closure_review={"outcome": "evidence_limited", "answer": "Limited answer",
                                    "stop_reason": "The current evidence suffices for this scope."})
    old = entry("old", record_type="finding", targets=target, status="superseded")
    retired = entry("retired", record_type="finding", targets=target, action="retire")
    shown = project_findings([current, pending, closure, old, retired],
                             lambda t: t.id == "result", "result")
    assert {item.id: item.status for item in shown} == {
        "adopted": "active", "pending": "needs_review"
    }
    pending_claim = next(item for item in shown if item.id == "pending").claim
    assert pending_claim.citation_status == "unresolved"


def test_stopping_assessment_does_not_satisfy_result_explanation(monkeypatch):
    from types import SimpleNamespace

    from grammosaic.assistant.workflows.delivery import ResearchDelivery

    binding = {"analysis_result": "result"}
    finding = entry("saved", record_type="finding", bindings=[binding],
                    targets=[{"kind": "result", "id": "result"}])
    monkeypatch.setattr("grammosaic.research.records.read", lambda *args: finding)
    delivery = SimpleNamespace(
        tools=SimpleNamespace(service=None),
        ctx=SimpleNamespace(owner="owner", research_id="research", results={
            "result:record": {"status": "ok", "tool": "research.record.read",
                              "data": {"value": {"id": finding.id}}},
            "result:numbers": {"status": "ok", "tool": "analysis.result",
                               "input": {"result_id": "result"}, "data": {"binding": binding}},
        }),
    )
    covered, _ = ResearchDelivery.saved_record_deliveries(delivery, {"result"})
    assert covered == {"result"}
    from grammosaic.research.memory_contracts import ClosureReview

    finding.closure_review = ClosureReview(
        outcome="evidence_limited", answer="Limited answer", stop_reason="Deliver current scope"
    )
    assert ResearchDelivery.saved_record_deliveries(delivery, {"result"}) == (set(), [])
