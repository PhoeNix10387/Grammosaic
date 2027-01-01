from types import SimpleNamespace

import pytest

from grammosaic.app.report_rendering import (
    render_records,
    render_report,
)
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.report_contracts import ReportMaterials


def test_report_records_render_markdown_without_executing_source_html():
    entry = MemoryEntry(
        id="candidate",
        kind="suggestion",
        text="Original stored record",
        content="## Original concept\n\n- **Variable**: GB030\n\n<script>alert(1)</script>"
        "\n\n[unsafe](javascript:alert(1))",
    )
    rendered = render_records([entry])
    assert "<h2>Original concept</h2>" in rendered
    assert "<strong>Variable</strong>: GB030" in rendered
    assert "<script>" not in rendered
    assert 'href="javascript:' not in rendered
    assert "Original stored record" not in rendered


def test_report_record_keeps_hypothesis_and_proposed_check_distinct_from_results():
    entry = MemoryEntry(
        id="candidate",
        kind="suggestion",
        record_type="finding",
        judgment_kind="hypothesis",
        research_question="Does the relationship hold within families?",
        text="The pooled pattern may reflect family composition.",
        concern={
            "question": "Is there enough within-family support?",
            "why_it_matters": "The pooled pattern alone does not answer the conditional question.",
            "status": "open",
            "conclusion_impact": "Within-family interpretation remains unresolved.",
            "next_step_or_reason": "Inspect contrasting observations within each family.",
            "expected_answer_change": (
                "Sparse support would narrow the answer to the pooled sample."
            ),
        },
    )
    rendered = render_records([entry])
    assert "待检验解释" in rendered
    assert entry.research_question in rendered
    assert entry.concern.expected_answer_change in rendered
    assert "研究疑点 · 待处理" in rendered
    assert "资料／计算发现" not in rendered


def test_report_records_preserve_review_reason_and_original_conditions():
    entry = MemoryEntry(
        id="review",
        kind="evidence",
        text="原判断",
        status="needs_review",
        review_reasons=["原判断引用的依据无法读取。"],
        qualification="只适用于原样本",
        limitations=["不能推断因果"],
        reconsider_when="新增组内对照或测量定义改变时",
    )
    rendered = render_records([entry])
    assert "待核实" in rendered
    assert "原判断引用的依据无法读取。" in rendered
    assert "只适用于原样本" in rendered
    assert "不能推断因果" in rendered
    assert "何时重新评估：新增组内对照或测量定义改变时" in rendered


def test_authored_report_excludes_invalid_judgments_but_preserves_record_snapshot():
    from grammosaic.research.report_content import ReportDraft

    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        delegations=[],
        records=[
            MemoryEntry(
                id="review",
                kind="evidence",
                text="原解释",
                status="needs_review",
                qualification="仅限原语言样本",
                limitations=["依据已被修正"],
                review_reasons=["原判断的依据或适用条件记录不完整，需要核实。"],
            ),
            MemoryEntry(
                id="retired",
                kind="evidence",
                text="Obsolete wording must stay in history",
                status="superseded",
                action="retire",
            ),
        ],
        narrative=ReportDraft(
            title="研究报告",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(text="当前答复", basis="inference", qualification="", evidence_refs=[])
                    ],
                }
            ],
        ),
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials)
    html = report.html
    assert "待核实的研究判断" not in html
    assert "原解释" not in html
    assert "原判断的依据或适用条件记录不完整，需要核实。" not in html
    assert "仅限原语言样本" not in html
    assert "依据已被修正" not in html
    assert "Obsolete wording must stay in history" not in html
    assert materials.model_dump(mode="json") == before
    assert report.materials.records == materials.records


@pytest.mark.parametrize("authored", [False, True])
def test_report_retains_current_scientific_uncertainties_without_repeating_closure(authored):
    from grammosaic.research.report_content import ReportDraft

    concern = dict(
        question="Unquantified sensitivity",
        why_it_matters="May change the answer",
        status="unavailable",
        conclusion_impact="Current estimate is conditional",
        next_step_or_reason="New sensitivity calculation requires authorization",
    )
    entries = [
        MemoryEntry(
            id="closure",
            kind="decision",
            text="Closure record body",
            closure_review=dict(
                outcome="evidence_limited",
                answer="Closure answer only for the record",
                stop_reason="Administrative stopping rationale",
                remaining_uncertainties=["Unmeasured confounding remains"],
            ),
        ),
        MemoryEntry(id="concern", kind="open_question", text="Concern body", concern=concern),
    ]
    for state in ("addressed", "not_applicable"):
        entries.append(
            MemoryEntry(
                id=state,
                kind="open_question",
                text=state,
                concern={**concern, "question": f"Resolved {state}", "status": state},
            )
        )
    for state in ("needs_review", "superseded"):
        entries.append(
            MemoryEntry(
                id=state,
                kind="open_question",
                text=state,
                status=state,
                concern={**concern, "question": f"Invalid {state}"},
            )
        )
    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        delegations=[],
        records=entries,
        closure_record_id="closure",
        narrative=ReportDraft(
            title="Current report",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(
                            text="Authored answer",
                            basis="inference",
                            qualification="Original scope",
                            evidence_refs=[],
                        )
                    ],
                },
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(
                            text="Authored limitation",
                            basis="inference",
                            qualification="",
                            evidence_refs=[],
                        )
                    ],
                },
            ],
        )
        if authored
        else None,
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials)
    assert "Unmeasured confounding remains" in report.html
    assert "Unquantified sensitivity" in report.html
    assert "Current estimate is conditional" in report.html
    assert "New sensitivity calculation requires authorization" in report.html
    if authored:
        assert "Authored answer" in report.html and "Authored limitation" in report.html
        assert "Original scope" in report.html
        assert "Closure answer only for the record" not in report.html
        assert "Administrative stopping rationale" not in report.html
        assert "Resolved addressed" not in report.html
        assert "Resolved not_applicable" not in report.html
        assert "Invalid needs_review" in report.html
        assert "Invalid superseded" not in report.html
        assert report.html.index("Unmeasured confounding remains") < report.html.index("</body>")
    else:
        assert "Closure answer only for the record" in report.html
        assert "Administrative stopping rationale" in report.html
        assert "Resolved addressed" in report.html
    assert materials.model_dump(mode="json") == before
    assert report.materials.records == materials.records


@pytest.mark.parametrize("state", ["active", "needs_review"])
def test_narrative_does_not_present_incomplete_or_invalid_closure_as_finished(state):
    from grammosaic.research.report_content import ReportDraft

    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        delegations=[],
        records=[
            MemoryEntry(
                id="closure",
                kind="decision",
                text="Stale closure body",
                status=state,
                closure_review=dict(
                    outcome="incomplete",
                    answer="Closure answer",
                    stop_reason="Stop reason",
                    remaining_uncertainties=["Original closure uncertainty"],
                ),
            )
        ],
        closure_record_id="closure",
        narrative=ReportDraft(
            title="Report",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(
                            text="Authored answer",
                            basis="inference",
                            qualification="",
                            evidence_refs=[],
                        )
                    ],
                }
            ],
        ),
    )
    html = render_report(materials).html
    if state == "active":
        assert "本次研究尚未完成；本报告为阶段性报告。" in html
        assert "Original closure uncertainty" in html
    else:
        assert "原结束判断需要重新审视" in html
        assert "Original closure uncertainty" not in html
    assert "Stale closure body" not in html
    assert "Closure answer" not in html and "Stop reason" not in html


def test_authored_report_does_not_append_current_or_pending_records():
    from grammosaic.research.report_content import ReportDraft

    review = dict(
        reviewed_record_id="old",
        trigger_record_ids=["guidance:scope"],
        outcome="revise",
        reason="Saved pooled results cannot establish within-family relationships.",
    )
    current = MemoryEntry(
        id="current",
        kind="evidence",
        record_type="finding",
        judgment_kind="interpretation",
        text="The saved estimate describes the pooled sample.",
        summary="Saved pooled association with limited scope.",
        supersedes="old",
        action="correct",
        qualification="Within-family relationships remain unanswered.",
        judgment_review=review,
        judgment_checks=[dict(record_id="current", judgment_review=review)],
        status="needs_review",
        review_reasons=["An independent objection remains unresolved."],
        pending_impacts=[
            dict(
                trigger_record_id="new-material-change",
                kind="material_adoption",
                reason="代码分析采用的材料含义已变化。",
            )
        ],
    )
    materials = ReportMaterials(
        research=dict(
            id="research", title="Study", question="Question", notes="", version=1, bag=[]
        ),
        delegations=[],
        records=[
            MemoryEntry(
                id="old",
                kind="evidence",
                record_type="finding",
                text="Every family has the same relationship.",
                status="superseded",
            ),
            current,
        ],
        narrative=ReportDraft(
            title="Interim report",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(
                            text="Current limited answer",
                            basis="inference",
                            qualification="",
                            evidence_refs=[],
                        )
                    ],
                }
            ],
        ),
    )
    before = materials.model_dump(mode="json")
    report = render_report(materials)
    assert current.summary not in report.html
    assert current.text not in report.html
    assert 'class="current-judgments"' not in report.html
    assert 'class="pending-judgments"' not in report.html
    assert "An independent objection remains unresolved." not in report.html
    assert "Every family has the same relationship." not in report.html
    assert report.materials.model_dump(mode="json") == before
    rendered = render_records([current])
    assert current.text in rendered and current.summary not in rendered
    assert rendered.count(current.review_reasons[0]) == 1
    assert rendered.count(current.pending_impacts[0].reason) == 1
    assert "new-material-change" not in rendered


def test_report_pending_check_shows_human_rationale_without_raw_trigger():
    review = dict(
        reviewed_record_id="finding",
        trigger_record_ids=["trigger-private-id"],
        outcome="pending",
        reason="A within-family contrast is still unavailable.",
    )
    entry = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="Limited pooled result",
        status="needs_review",
        judgment_checks=[dict(record_id="check-private-id", judgment_review=review)],
    )
    html = render_records([entry])
    assert "检查处置：仍待检查" in html
    assert html.count(review["reason"]) == 1
    assert "trigger-private-id" not in html
    assert "check-private-id" not in html


def test_pending_causes_follow_the_cited_question_only():
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates

    def usage(name, status, causes):
        return dict(
            question_id="private-" + name, question=name, record_id="finding",
            scope_basis="current", decision_id="private-choice", origin=dict(actor="user"),
            decision="apply", status=status, reason="采用原解释。", causes=causes,
        )

    objection = dict(id="private-objection", kind="objection", reason="组内样本不足。")
    entry = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="总体估计。",
        status="needs_review",
        pending_impacts=[dict(
            kind="material_adoption", trigger_record_id="private-material",
            reason="工作材料已改变。",
        )],
        question_uses=[
            usage("总体", "current", []),
            usage("组内", "pending", [objection]),
            usage("已撤回", "history", []),
        ],
    )
    html = render_records([entry])
    assert "「组内」待核实" in html and html.count(objection["reason"]) == 1
    assert "「总体」待核实" not in html and "已撤回" not in html
    assert "工作材料已改变。" not in html and "private-" not in html
    citations = [
        ReportCitation(claim_path=f"p_{i:016x}", record_id=entry.id, question_id=use.question_id)
        for i, use in enumerate(entry.question_uses[:2], start=1)
    ]
    updates = judgment_updates(citations, [entry])
    assert set(updates) == {citations[1].key}
    assert updates[citations[1].key].reason == objection["reason"]


def test_unassigned_judgment_combines_fact_and_other_pending_reasons_once():
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates

    entry = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="总体估计。",
        status="needs_review", review_reasons=["原件无法读取。"],
        fact_checks=[dict(id="private-fact", kind="fact", reason="原表已更正。")],
        pending_impacts=[dict(
            kind="supporting_record", trigger_record_id="private-change",
            reason="依据已修订。",
        )],
        judgment_checks=[dict(
            record_id="private-check",
            judgment_review=dict(
                reviewed_record_id="finding", trigger_record_ids=["private-objection"],
                outcome="pending", reason="仍需核对组内样本。",
            ),
        )],
    )
    citation = ReportCitation(claim_path="p_0000000000000001", record_id=entry.id)
    update = judgment_updates([citation], [entry])[citation.key]
    for value in (render_records([entry]), update.reason):
        for reason in ("原件无法读取。", "原表已更正。", "依据已修订。", "仍需核对组内样本。"):
            assert value.count(reason) == 1
        assert "private-" not in value


def test_pending_closure_can_accompany_interim_report_but_cannot_complete_research():
    from grammosaic.app.reports import closure_record
    from grammosaic.errors import InvalidInputError

    entry = MemoryEntry(
        id="closure", kind="decision", text="Limited current answer", status="needs_review",
        closure_review=dict(outcome="evidence_limited", answer="Limited answer",
                            stop_reason="Awaiting decisive information"),
    )
    assert closure_record([entry], "closure", complete=False) == entry
    with pytest.raises(InvalidInputError, match="need review"):
        closure_record([entry], "closure", complete=True)


def test_report_hides_objection_only_when_all_challenged_findings_are_checked():
    from bs4 import BeautifulSoup

    from grammosaic.app.report_narrative import render_narrative, research_limits
    from grammosaic.research.report_content import ReportDraft
    from grammosaic.research.report_judgments import ReportCitation

    concern = dict(
        question="Does family composition explain the pooled relationship?",
        why_it_matters="Two findings use the same pooled sample.",
        status="open",
        conclusion_impact="Within-family interpretation remains unanswered.",
        next_step_or_reason="Check the scope of both findings.",
    )
    objection = MemoryEntry(
        id="objection", kind="open_question", text="Exact objection",
        concern=concern, challenges_record_ids=["first", "second"],
    )
    standalone = MemoryEntry(
        id="standalone", kind="open_question", text="Question",
        concern={**concern, "question": "An independent research question remains."},
    )

    def finding(identity, *, checked, outcome="retain"):
        return MemoryEntry(
            id=identity, kind="evidence", text="Conditional finding", record_type="finding",
            judgment_checks=[dict(
                record_id="check-" + identity,
                judgment_review=dict(
                    reviewed_record_id=identity, trigger_record_ids=["objection"],
                    outcome=outcome, reason="The wording is limited to the pooled sample.",
                ),
            )] if checked else [],
        )

    first = finding("first", checked=True)
    second = finding("second", checked=False)
    materials = SimpleNamespace(records=[objection, standalone, first, second])
    assert concern["question"] in research_limits(materials)

    def local_notes(identity):
        # Inspect the published use, excluding the report-wide discussion.
        materials.evidence = []
        materials.narrative = ReportDraft(
            title="Two findings",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        dict(
                            text="The pooled comparison remains.",
                            basis="inference",
                            qualification="Pooled sample only.",
                            evidence_refs=["read#/data/value"],
                            judgment_uses=[{"record_id": identity}],
                        )
                    ],
                }
            ],
        )
        path = materials.narrative.blocks[0].claims[0].id
        materials.judgment_citations = [ReportCitation(record_id=identity, claim_path=path)]
        doc = BeautifulSoup(render_narrative(materials, "today"), "html.parser")
        answer = doc.find(id=path)
        assert answer.select_one("[data-cited-judgment]")["data-cited-judgment"] == identity
        return doc.select_one(".report-article").get_text()

    assert concern["question"] not in local_notes("first")
    assert concern["question"] in local_notes("second")
    assert standalone.concern.question not in local_notes("second")
    materials.records[-1] = finding("second", checked=True, outcome="pending")
    assert concern["question"] in research_limits(materials)
    assert concern["question"] in local_notes("second")
    materials.records[-1] = finding("second", checked=True)
    assert concern["question"] not in research_limits(materials)
    assert concern["question"] not in local_notes("second")
    assert standalone.concern.question in research_limits(materials)
    assert objection.concern.status == "open"


def test_report_full_records_embed_routine_check_once_but_keep_substantive_reason():
    review = dict(
        reviewed_record_id="finding", trigger_record_ids=["objection"],
        outcome="retain", reason="The pooled estimate retains its original scope.",
    )
    finding = MemoryEntry(
        id="finding", kind="evidence", record_type="finding", text="Pooled finding",
        judgment_checks=[dict(record_id="check", judgment_review=review)],
    )
    reason = MemoryEntry(
        id="check", kind="decision", record_type="reason", text="Routine check body",
        judgment_review=review,
    )
    before = reason.model_dump(mode="json")
    html = render_records([finding, reason])
    assert html.count(review["reason"]) == 1
    assert "Routine check body" not in html
    assert reason.model_dump(mode="json") == before
    for extra in [
        dict(motivates=[dict(kind="analysis", id="next-analysis")]),
        dict(
            closure_review=dict(
                outcome="evidence_limited",
                answer="Conditional answer",
                stop_reason="No further information available",
            )
        ),
        dict(
            concern=dict(
                question="Remaining question",
                why_it_matters="May change scope",
                status="open",
                conclusion_impact="Answer remains conditional",
                next_step_or_reason="Read a decisive contrast",
            )
        ),
    ]:
        substantive = MemoryEntry.model_validate({**before, **extra})
        rendered = render_records([finding, substantive])
        assert "Routine check body" in rendered
        assert rendered.count(review["reason"]) == 1
