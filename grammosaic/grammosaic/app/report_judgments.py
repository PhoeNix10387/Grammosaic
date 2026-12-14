"""Bind individual report passages to the research judgments they actually cite."""

from typing import Literal

from pydantic import BaseModel, Field

from grammosaic.errors import InvalidInputError
from grammosaic.research.memory_contracts import record_reading


def same_original(record, observed):
    """A receipt seals the authored version, not later reviews or uses in other questions."""
    if record is None:
        return False
    if record.record_type != "finding":
        return observed == record.model_dump(mode="json")
    projection = {
        "status",
        "applicability",
        "applicability_note",
        "review_reasons",
        "superseded_by",
        "question_uses",
        "fact_checks",
        "pending_impacts",
        "judgment_checks",
    }
    return record.model_dump(mode="json", exclude=projection) == {
        k: v for k, v in observed.items() if k not in projection
    }


class ReportCitation(BaseModel):
    claim_path: str
    record_id: str
    question_id: str | None = None
    decision_id: str | None = None
    scope_limit: str | None = Field(default=None, exclude_if=lambda value: value is None)
    use: Literal["current", "historical"] = "current"

    @property
    def key(self):
        return f"{self.claim_path}:{self.record_id}"


class ReportJudgmentUpdate(BaseModel):
    claim_path: str
    record_id: str
    question_id: str | None = None
    question: str | None = None
    current_id: str
    needs_review: bool = False
    retired: bool = False
    historical: bool = False
    summary: str
    reason: str | None = None


def _position(entry, question_id):
    return next((u for u in entry.question_uses if u.question_id == question_id), None)


def bind_citations(draft, materials):
    """Resolve the paragraph once. Never infer a question from the last opened tab."""
    receipts = {i.reference: i for i in materials.evidence if i.judgment_id}
    records = {entry.id: entry for entry in materials.records}
    citations = []
    for path, part in draft.located_parts():
        ids = {ref.record_id: set() for ref in part.comparison_refs}
        for group in ("evidence_refs", "analysis_fact_refs", "source_refs"):
            for reference in getattr(part, group, ()):
                if reading := receipts.get(reference):
                    scopes = ids.setdefault(reading.judgment_id, set())
                    if reading.judgment_question_id:
                        scopes.add(reading.judgment_question_id)
        selections = {choice.record_id: choice for choice in part.judgment_uses}
        if len(selections) != len(part.judgment_uses):
            raise InvalidInputError(
                f"{path}: judgment_uses must select each cited finding at most once."
            )
        for identity in selections:
            ids.setdefault(identity, set())
        for identity in ids:
            entry = records.get(identity)
            if not entry or entry.record_type != "finding":
                raise InvalidInputError(f"{path}: cited finding {identity} is unavailable here.")
            choice = selections.get(identity)
            qid = choice.question_id if choice else None
            scopes = ids[identity]
            if scopes and (len(scopes) > 1 or (qid and qid not in scopes)):
                raise InvalidInputError(
                    f"{path}: this reading of {identity} is scoped to {', '.join(sorted(scopes))}. "
                    "Cite each distinct question in its own passage."
                )
            if scopes:
                qid = next(iter(scopes))
            uses = entry.question_uses
            if not qid and len(uses) == 1:
                qid = uses[0].question_id
            position = _position(entry, qid)
            if (uses or qid) and not position:
                options = ", ".join(f"{u.question_id} ({u.question}, {u.status})" for u in uses)
                raise InvalidInputError(
                    f"{path}: select the applicable question for {identity} via judgment_uses "
                    f"(record_id, question_id). Available applications: {options or 'unassigned'}."
                )
            citations.append(
                ReportCitation(
                    claim_path=path,
                    record_id=identity,
                    question_id=qid,
                    decision_id=position.decision_id if position else None,
                    scope_limit=position.scope_limit if position else None,
                    use=choice.use if choice else "current",
                )
            )
    return citations


def _change(citation, records):
    """Follow successors only within the application frozen for this passage."""
    qid = citation.question_id
    identity = citation.record_id
    seen = set()
    reason = None
    question = None
    pending = retired = False
    while True:
        entry = records.get(identity)
        if entry is None or identity in seen:
            pending = True
            reason = "暂时无法核对这项判断的后续记录。"
            break
        seen.add(identity)
        use = _position(entry, qid)
        if use:
            question = use.question
        elif qid or entry.question_uses:
            pending = True
            reason = "这项判断的适用问题已改变，需要重新确认本段适用的范围。"
            break
        role = record_reading(entry, question_id=qid)
        successor = entry.superseded_by or (use and use.successor)
        if role == "history" and successor:
            revised = records.get(successor)
            reason = use.reason if use else revised and revised.revision_reason
            identity = successor
            continue
        retired = role == "history"
        pending = role == "pending"
        if pending:
            reasons = [c.reason for c in (use.causes if use else entry.fact_checks)]
            reason = " ".join(dict.fromkeys(reasons or entry.review_reasons)) or reason
        elif retired:
            reason = use.reason if use else entry.revision_reason or reason
        elif use and identity == citation.record_id and use.scope_limit != citation.scope_limit:
            pending = True
            reason = use.scope_limit or "原先的适用范围已调整，请核对本段的解释。"
        break
    # A new doubt about an interpretation does not change that it was held at the time.
    if citation.use == "historical" and pending and identity == citation.record_id:
        return None
    if not (pending or retired or identity != citation.record_id):
        return None
    return ReportJudgmentUpdate(
        claim_path=citation.claim_path,
        record_id=citation.record_id,
        question_id=qid,
        question=question,
        historical=citation.use == "historical",
        current_id=identity,
        retired=retired,
        needs_review=pending and citation.use == "current",
        summary=(entry.summary or entry.content or entry.text) if entry else "",
        reason=reason,
    )


def judgment_updates(citations, entries):
    records = {entry.id: entry for entry in entries}
    return {item.key: delta for item in citations if (delta := _change(item, records)) is not None}


def check_current(citations, entries, *, report_id=None):
    """Run under the same writer lock as the draft/publication. Historical uses stay frozen."""
    active = [c for c in citations if c.use == "current"]
    changes = judgment_updates(active, entries)
    if not changes:
        return
    problems = []
    for item in changes.values():
        state = (
            "withdrawn" if item.retired else "pending review" if item.needs_review else "revised"
        )
        scope = f" in {item.question_id}" if item.question_id else ""
        problems.append(
            f"{item.claim_path}: {item.record_id}{scope} is {state}. "
            f"research.record.read(record_id='{item.current_id}'). {item.reason or ''}"
        )
    revision = (
        f"Use report_id={report_id} with targeted text_edits and citation_edits, "
        "then read the new body before publishing."
        if report_id
        else "Correct the affected passages before saving."
    )
    raise InvalidInputError(
        " ".join(problems)
        + " "
        + revision
        + " Cite a supported current finding or explicitly describe a past position using "
        "judgment_uses with its record_id and use='historical'."
    )
