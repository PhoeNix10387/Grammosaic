"""Changes a reader can verify from the particular edition or original they opened."""

import hashlib
import json
from collections import defaultdict

from pydantic import Field
from sqlalchemy import select

from grammosaic.app.storage import InquiryRevisionRow, ReportRow
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.inquiry_graph import GraphComparison, comparison_reading
from grammosaic.research.member_changes import MembershipChange, compare_members
from grammosaic.research.records import read_records


class MatchedComparison(Model):
    before: GraphComparison
    after: GraphComparison
    members: list[MembershipChange] | None = Field(default=None, exclude_if=lambda v: v is None)


class ComparisonEdition(Model):
    record_id: str
    title: str
    statement: str
    scope: str | None
    chart: inquiry.AnalysisFile | None
    report_id: str | None
    separate: list[GraphComparison] = Field(default_factory=list)


class ReadingUpdate(Model):
    id: str
    question: str
    reason: str
    before: ComparisonEdition
    after: ComparisonEdition
    matched: list[MatchedComparison] = Field(default_factory=list)


def _chart(record):
    views = {
        (item.id, item.artifact_name)
        for item in record.evidence_objects
        if item.kind == "code" and (item.artifact_name or "").endswith(".view.json")
    }
    if len(views) == 1:
        run_id, name = views.pop()
        return inquiry.AnalysisFile(run_id=run_id, artifact_name=name)


def _edition(record, report_id):
    return ComparisonEdition(
        record_id=record.id,
        title=record.title or "",
        statement=record.summary or record.content or record.text,
        scope=record.evidence_scope,
        chart=_chart(record),
        report_id=report_id,
    )


def _groups(record):
    groups = defaultdict(list)
    for index, comparison in enumerate(record.key_comparisons):
        key = (
            comparison.kind,
            comparison.outcome,
            comparison.weighting,
            comparison.focal.label,
            comparison.reference.label if comparison.reference else None,
        )
        groups[key].append(index)
    return groups


def compare(update, before, after, members):
    """Do not compare different weights, reversed contrasts or ambiguous pairs.

    No new difference between editions is calculated. Each point estimate
    and within-edition difference comes from its own frozen table.
    """
    left, right = _groups(before), _groups(after)
    aligned = [key for key in left if len(left[key]) == len(right.get(key, ())) == 1]
    for key in aligned:
        i, j = left[key][0], right[key][0]
        old, new = before.key_comparisons[i], after.key_comparisons[j]
        rows = None
        if not old.weighting and update.before.chart and update.after.chart:
            rows = members(old, new, update.before.chart, update.after.chart)
        update.matched.append(
            MatchedComparison(
                before=comparison_reading(i, old),
                after=comparison_reading(j, new),
                members=rows,
            )
        )
    for edition, record, groups in ((update.before, before, left), (update.after, after, right)):
        edition.separate = [
            comparison_reading(index, record.key_comparisons[index])
            for key, indices in groups.items()
            if key not in aligned
            for index in indices
        ]


def _analyses(record, question):
    files = {(o.id, o.artifact_name) for o in record.evidence_objects if o.kind == "code"}
    return {
        use.analysis_id
        for use in question.uses
        if use.table
        and use.role not in ("reference", "challenge", "limit")
        and (use.table.run_id, use.table.artifact_name) in files
    }


def _pairs(entries, events, items, prior):
    # A narrowed result can still hold in its original population. Only show
    # another result as related when its application is linked to this same
    # revision and its evidence actually cites the question's comparison.
    index = {item.id: item for item in items if item.content.kind == "question"}
    changes = {event.id: event for event in events}
    by_question = defaultdict(list)
    for entry in entries:
        for use in entry.question_uses:
            if use.question_id in index:
                by_question[use.question_id].append((entry, use))
    for qid, uses in by_question.items():
        question = index[qid]
        for old, scope in uses:
            event = changes.get(scope.decision_id)
            if not event or (not scope.successor and scope.decision != "narrow"):
                continue
            for new, use in uses:
                if new.id == old.id or use.status != "current" or use.scope_limit:
                    continue
                if scope.successor:
                    if new.id != scope.successor:
                        continue
                else:
                    applied = changes.get(use.decision_id)
                    previous = changes.get(event.decision.previous_id)
                    if (
                        not applied
                        or not event.question_version
                        or applied.question_version != event.question_version
                        or not previous
                        or use.decision != "apply"
                    ):
                        continue
                    original = prior.get((qid, previous.question_version))
                    if not original or not (
                        _analyses(old, original) & _analyses(new, question.content)
                    ):
                        continue
                yield question, old, scope, new, use


def _updates(session, study, report_id, target):
    events = judgment_evolution.changes(session, study.id)
    if not any(c.decision.kind in {"narrow", "revise"} for c in events):
        return
    records = read_records(session, study, decisions=events)
    row = InquiryRevisionRow
    originals = {e.decision.previous_id for e in events if e.decision.kind == "narrow"}
    versions = {(e.decision.question_id, e.question_version) for e in events if e.id in originals}
    prior = (
        {
            (subject, version): inquiry.ResearchQuestion.model_validate(content)
            for subject, version, content in session.execute(
                select(row.subject_id, row.version, row.payload["content"]).where(
                    row.research_id == study.id,
                    row.payload["content"]["kind"].as_string() == "question",
                )
            )
            if (subject, version) in versions
        }
        if versions
        else {}
    )
    pairs = list(_pairs(records, events, inquiry.current_items(session, study.id), prior))
    if not pairs:
        return
    delivered = {}
    references = []
    for identity, _, _, citations in inquiry.delivered_links(session, study.id):
        if identity == report_id:
            references = citations
        for citation in citations:
            if citation.use == "current" and citation.question_id and citation.decision_id:
                key = (citation.question_id, citation.record_id, citation.decision_id)
                delivered.setdefault(key, identity)
    for question, old, scope, new, use in pairs:
        if report_id:
            if not any(
                c.use == "current"
                and c.record_id == old.id
                and c.question_id == question.id
                and c.decision_id
                and c.decision_id != scope.decision_id
                for c in references
            ):
                continue
        elif not any(
            o.kind == "code" and (o.id, o.artifact_name) == target for o in old.evidence_objects
        ):
            continue
        published = delivered.get((question.id, new.id, use.decision_id))
        if published and published == report_id:
            continue
        address = [question.id, scope.decision_id, use.decision_id, published]
        key = hashlib.sha256(json.dumps(address).encode()).hexdigest()
        yield (
            ReadingUpdate(
                id=key,
                question=question.content.text,
                reason=scope.scope_limit or scope.reason,
                before=_edition(old, report_id),
                after=_edition(new, published),
            ),
            old,
            new,
        )


def reading_updates(
    service, owner, rid, *, report_id=None, run_id=None, artifact_name=None, detail=None
):
    if not (
        (bool(report_id) and not run_id and not artifact_name)
        or (not report_id and run_id and artifact_name)
    ):
        raise InvalidInputError("请选择一份报告或一项已保存的分析成果。")
    with service.database.session() as session:
        study = service.owned(session, owner, rid)
        if report_id:
            from grammosaic.app.reports import visible_report

            if not session.scalar(
                select(ReportRow.id).where(
                    ReportRow.research_id == rid, ReportRow.id == report_id, visible_report()
                )
            ):
                raise NotFoundError("研究中找不到这份报告。")
        results = list(_updates(session, study, report_id, (run_id, artifact_name)))
    if not detail:
        return [item for item, _, _ in results]
    for item, old, new in results:
        if detail == item.id:
            compare(item, old, new, lambda *args: compare_members(service, owner, rid, *args))
            return [item]
    raise ConflictError("这项判断的依据已有变化，请重新查看。")
