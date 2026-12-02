"""Current check outcomes carry the same scope into memory and object readers."""

from types import SimpleNamespace

from grammosaic.assistant.workflows.delivery import ResearchDelivery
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


def test_result_delivery_groups_exact_readings_of_each_current_finding(monkeypatch):
    def binding(identity):
        return {
            "analysis_contract": "binary-model",
            "analysis_plan": "saved-plan",
            "analysis_revision": 1,
            "analysis_input_job": "frozen-input-job",
            "analysis_input_id": "frozen-input",
            "analysis_result": identity,
            "analysis_content_result_id": f"content-{identity}",
        }

    result_a, result_b = binding("result-a"), binding("result-b")
    current = entry(
        "current",
        record_type="finding",
        bindings=[result_a, result_b],
        targets=[
            {"kind": "result", "id": "result-a"},
            {"kind": "result", "id": "content-result-b"},
        ],
    )
    old = current.model_copy(
        update={"id": "old", "status": "superseded", "superseded_by": current.id}
    )
    pending = current.model_copy(update={"id": "pending", "status": "needs_review"})
    findings = {item.id: item for item in (current, old, pending)}
    reads = []

    def read(_service, owner, research, identity):
        assert owner == "owner" and research == "study"
        reads.append(identity)
        return findings[identity]

    def record(tool, identity):
        return {"status": "ok", "tool": tool, "data": {"value": {"id": identity}}}

    def result(value):
        return {
            "status": "ok",
            "tool": "analysis.result",
            "input": {"result_id": value["analysis_result"]},
            "data": {"binding": value},
        }

    monkeypatch.setattr("grammosaic.research.records.read", read)
    delivery = ResearchDelivery()
    delivery.tools = SimpleNamespace(service=None)
    delivery.ctx = SimpleNamespace(
        owner="owner",
        research_id="study",
        results={
            "record-save": record("research.record.save", "current"),
            "result-a-one": result(result_a),
            "result-a-two": result(result_a),
            "record-read": record("research.record.read", "current"),
            "result-b": result(result_b),
            "changed": result({**result_b, "analysis_input_id": "replacement-input"}),
            "superseded-record": record("research.record.read", "old"),
            "pending-record": record("research.record.read", "pending"),
        },
    )
    covered, items = delivery.saved_record_deliveries({"result-a", "result-b"})
    assert covered == {"result-a", "result-b"}
    assert [item.id for item in items] == ["record:current"]
    assert set(items[0].evidence_refs) == {
        "record-save", "record-read", "result-a-one", "result-a-two", "result-b",
    }
    assert len(items[0].evidence_refs) == 5
    assert reads == ["current", "old", "pending"]



def test_linked_chart_concerns_use_the_same_run_file_and_mark_scope_as_memory():
    def target(run, file=None, marks=None):
        return {"kind": "code", "id": run, "artifact_name": file, "selection_ids": marks}

    finding = entry("finding", record_type="finding", targets=[target("one", "sample.view.json", ["A", "B"])])
    scope = {
        "selected": target("one", "sample.view.json", ["B", "C"]),
        "other-marks": target("one", "sample.view.json", ["D"]),
        "whole-file": target("one", "sample.view.json"),
        "run-wide": target("one"),
        "other-file": target("one", "other.view.json"),
        "same-name-other-run": target("two", "sample.view.json", ["B"]),
    }
    concerns = [
        entry(identity, record_type="reason", challenges_record_ids=["finding"], targets=[where],
              concern={"question": "Does the finding hold here?", "why_it_matters": "Sample scope",
                       "status": "open", "conclusion_impact": "Check support", "next_step_or_reason": "Read original rows"})
        for identity, where in scope.items()
    ]
    # The reader may admit several runs in an analysis; applicability is determined
    # using the finding's own address, independently of the page showing it.
    (shown,) = project_findings([finding, *concerns], lambda item: item.kind == "code", "code")
    assert {row.id for row in shown.linked_concerns} == {"selected", "whole-file", "run-wide"}
