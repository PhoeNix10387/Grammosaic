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
    finding = entry("finding", record_type="finding", targets=[{"kind": "code", "id": "result"}])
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
    (shown,) = project_findings(records, lambda t: t.id == "result", "code")
    assert shown.linked_concerns == []
    assert shown.judgment_checks == finding.judgment_checks
    assert shown.claim.text == "finding"


def test_closure_is_not_an_extra_result_finding_and_pending_is_explicit():
    target = [{"kind": "code", "id": "result"}]
    current = entry("adopted", record_type="finding", targets=target)
    pending = entry("pending", record_type="finding", targets=target, status="needs_review")
    closure = entry("closure", record_type="finding", targets=target,
                    closure_review={"outcome": "evidence_limited", "answer": "Limited answer",
                                    "stop_reason": "The current evidence suffices for this scope."})
    old = entry("old", record_type="finding", targets=target, status="superseded")
    retired = entry("retired", record_type="finding", targets=target, action="retire")
    shown = project_findings(
        [current, pending, closure, old, retired], lambda t: t.id == "result", "code"
    )
    assert {item.id: item.status for item in shown} == {
        "adopted": "active", "pending": "needs_review"
    }
    pending_claim = next(item for item in shown if item.id == "pending").claim
    assert pending_claim.citation_status == "unresolved"


def test_shared_judgment_projects_once_per_file_and_retains_original_targets():
    def original(run, item):
        return {
            "kind": "code",
            "id": run,
            "artifact_name": "values.science.json",
            "pointer": f"/items/{item}",
        }

    originals = [original("first", 1), original("first", 2), original("second", 1)]
    shared = entry(
        "shared",
        record_type="finding",
        evidence_objects=originals,
        targets=[originals[0]],
        evidence_refs=["result:one", "result:two"],
    )
    pending = entry(
        "pending", record_type="finding", evidence_objects=[originals[2]], status="needs_review"
    )
    for run, expected in [("first", ["shared"]), ("second", ["pending", "shared"]), ("other", [])]:
        shown = project_findings([shared, pending], lambda t, run=run: t.id == run, "code")
        assert [item.id for item in shown] == expected
        if shown:
            assert next(x for x in shown if x.id == "shared").claim.evidence_refs == [
                "result:one",
                "result:two",
            ]
    assert [t.model_dump(exclude_none=True) for t in shared.evidence_objects] == originals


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
