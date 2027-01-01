"""Changes a reader can verify from the particular edition or original they opened."""

import hashlib
import json
from collections import defaultdict
from functools import cache

from pydantic import Field
from sqlalchemy import select

from grammosaic.errors import ConflictError, GrammosaicError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.comparison_members import ContributionChange, contribution_change
from grammosaic.research.inquiry_graph import GraphComparison, comparison_reading
from grammosaic.research.judgment_state import remaining_evidence
from grammosaic.research.member_changes import MembershipChange, compare_members
from grammosaic.research.records import read_records
from grammosaic.research.report_editions import ReportEditionRef
from grammosaic.research.report_evidence import visible_report
from grammosaic.storage.workspace import InquiryRevisionRow, ReportRow


class MatchedComparison(Model):
    before: GraphComparison
    after: GraphComparison
    contributions: ContributionChange | None = Field(default=None, exclude_if=lambda v: not v)
    limitation: str | None = Field(default=None, exclude_if=lambda v: not v)
    members: list[MembershipChange] | None = Field(default=None, exclude_if=lambda v: v is None)


class ComparisonEdition(Model):
    record_id: str
    title: str
    statement: str
    scope: str | None
    chart: inquiry.AnalysisReading | None
    report_id: str | None
    separate: list[GraphComparison] = Field(default_factory=list)


class ReadingUpdate(Model):
    id: str
    question_id: str
    question: str
    reason: str
    before: ComparisonEdition
    after: ComparisonEdition
    matched: list[MatchedComparison] = Field(default_factory=list)
    separate_reason: str | None = Field(default=None, exclude_if=lambda v: not v)


def _supporting_code(record, position):
    """Only a positive use can connect two readings through a shared analysis."""
    roles = position.evidence_roles
    sources = remaining_evidence(record.evidence_objects, roles)
    sources.extend(item.source for item in roles if item.role == "support")
    return [source for source in sources if source.kind == "code"]


def _chart(record, position):
    views = {}
    for item in _supporting_code(record, position):
        if (not (item.artifact_name or "").endswith(".view.json")
                or item.pointer or item.version):
            continue
        ref = inquiry.AnalysisReading(
            run_id=item.id, artifact_name=item.artifact_name,
            selection_ids=item.selection_ids, member_focus=item.member_focus,
        )
        views[ref.key()] = ref
    if len(views) == 1:
        return next(iter(views.values()))


def _edition(record, position, report_id):
    return ComparisonEdition(
        record_id=record.id,
        title=record.title or "",
        statement=record.summary or record.content or record.text,
        scope=record.evidence_scope,
        chart=_chart(record, position),
        report_id=report_id,
    )


def _groups(record):
    groups = defaultdict(list)
    for index, comparison in enumerate(record.key_comparisons):
        if source := getattr(comparison, "member_source", None):
            # A declared definition survives a new heading or weight rule. A new
            # unit, coding or reference direction does not.
            groups["declared", comparison.kind, source.definition()].append(index)
            continue
        key = (
            comparison.kind,
            comparison.outcome,
            comparison.weighting,
            comparison.focal.label,
            comparison.reference.label if comparison.reference else None,
        )
        groups[key].append(index)
    return groups


def _measurement_versions(record):
    return {
        (target.id, target.version)
        for target in (*record.targets, *record.evidence_objects)
        if target.kind == "measurement"
    }


def compare(update, before, after, members, load=None):
    """Allow side-by-side reading with less evidence than quantitative attribution."""
    left, right = _groups(before), _groups(after)
    aligned = [key for key in left if len(left[key]) == len(right.get(key, ())) == 1]
    if _measurement_versions(before) != _measurement_versions(after):
        aligned = []
        update.separate_reason = "两版所引测量或定义版本不同，需分别核对所问的现象。"
    elif len(aligned) < max(sum(map(len, left.values())), sum(map(len, right.values()))):
        update.separate_reason = (
            "同一口径下有多项结果，无法唯一对应。"
            if any(len(v) > 1 for v in [*left.values(), *right.values()])
            else "未确认两版采用相同定义、观察单位和参照，分别保留原结果。"
        )
    for key in aligned:
        i, j = left[key][0], right[key][0]
        old, new = before.key_comparisons[i], after.key_comparisons[j]
        rows = None
        changes = warning = None
        if old.member_source and new.member_source and load:
            try:
                changes = contribution_change(old, new, load)
            except (GrammosaicError, ValueError, KeyError, IndexError, OSError, ArithmeticError):
                warning = "无法用原表核实两版的逐项贡献。这里只列出各自保存的结果。"
        elif not old.weighting and update.before.chart and update.after.chart:
            rows = members(old, new, update.before.chart, update.after.chart)
        if not changes and not warning and old.scope != new.scope:
            warning = "两版描述的范围不同。成员进出可单独核对，不能据此判定数值变化的原因。"
        update.matched.append(
            MatchedComparison(
                before=comparison_reading(i, old),
                after=comparison_reading(j, new),
                members=rows,
                contributions=changes,
                limitation=warning,
            )
        )
    for edition, record, groups in ((update.before, before, left), (update.after, after, right)):
        edition.separate = [
            comparison_reading(index, record.key_comparisons[index])
            for key, indices in groups.items()
            if key not in aligned
            for index in indices
        ]


def _analyses(record, position, question):
    originals = _supporting_code(record, position)
    return {
        use.analysis_id
        for use in question.uses
        if use.table
        and use.role not in ("reference", "challenge", "limit")
        and any(o.covers(use.table.target()) for o in originals)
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
                        _analyses(old, scope, original) & _analyses(new, use, question.content)
                    ):
                        continue
                yield question, old, scope, new, use


def _updates(session, study, report_id, target, source_edition):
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
    for identity, _, _, edition, citations in inquiry.delivered_links(
        session, study.id, work=source_edition
    ):
        if identity == report_id:
            references = citations
        # Reuse of a finding by another work isn't a revision of the open document.
        if report_id and (
            not source_edition or not edition or edition.number <= source_edition.number
        ):
            continue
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
            (o.id, o.artifact_name) == target for o in _supporting_code(old, scope)
        ):
            continue
        after = (question.id, new.id, use.decision_id)
        if report_id and any(
            c.use == "current" and (c.question_id, c.record_id, c.decision_id) == after
            for c in references
        ):
            continue
        published = delivered.get(after)
        address = [question.id, scope.decision_id, use.decision_id, published]
        key = hashlib.sha256(json.dumps(address).encode()).hexdigest()
        yield (
            ReadingUpdate(
                id=key,
                question_id=question.id,
                question=question.content.text,
                reason=scope.scope_limit or scope.reason,
                before=_edition(old, scope, report_id),
                after=_edition(new, use, published),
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
        source_edition = None
        if report_id:
            published = session.execute(select(ReportRow.payload["edition"]).where(
                ReportRow.research_id == rid, ReportRow.id == report_id, visible_report()
            )).one_or_none()
            if not published:
                raise NotFoundError("研究中找不到这份报告。")
            source_edition = ReportEditionRef.project(published[0])
        results = list(_updates(session, study, report_id, (run_id, artifact_name), source_edition))
    if not detail:
        return [item for item, _, _ in results]
    for item, old, new in results:
        if detail == item.id:
            from grammosaic.research.code import artifact_rows

            @cache
            def original(run, filename):
                table = artifact_rows(service, owner, rid, run, filename, None)
                return (
                    {name: i for i, name in enumerate(table.columns)},
                    dict(zip(table.row_indices, table.rows, strict=True)),
                )

            compare(
                item,
                old,
                new,
                lambda *args: compare_members(service, owner, rid, *args),
                lambda source: original(source.run_id, source.artifact_name),
            )
            return [item]
    raise ConflictError("这项判断的依据已有变化，请重新查看。")
