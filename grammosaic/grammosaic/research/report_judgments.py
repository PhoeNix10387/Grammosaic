"""Bind individual report passages to the research judgments they actually cite."""

from collections import defaultdict
from functools import cached_property
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from grammosaic.errors import InvalidInputError
from grammosaic.research.judgment_state import ReviewCause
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
    # One decision can be confirmed after a passage is delivered. Only mixed
    # editions may need two different snapshots of that very same decision.
    snapshot: int = Field(default=0, ge=0, exclude_if=lambda i: i == 0)
    scope_limit: str | None = Field(default=None, exclude_if=lambda value: value is None)
    use: Literal["current", "historical"] = "current"

    @property
    def key(self):
        return f"{self.claim_path}:{self.record_id}"

    def application(self, record):
        """Read only the decision this citation used, including in a mixed edition."""
        matches = [
            use for use in record.question_uses
            if self.record_id == record.id == use.record_id
            and use.question_id == self.question_id and use.decision_id == self.decision_id
        ]
        return matches[self.snapshot] if self.snapshot < len(matches) else None


class DeliveredCitations:
    """Read the edition together with decisions made when its own reply finished.

    A finding can be cited before the reply applies it to a question. Only the
    originating task's explicit, unambiguous application can complete that link.
    Keep the archived citation intact, even after reassessment or use elsewhere.
    """

    def __init__(self, session, research_id):
        self.session = session
        self.research_id = research_id

    @cached_property
    def applications(self):
        from grammosaic.storage.workspace import JudgmentChangeRow as Change
        from grammosaic.storage.workspace import TaskRow, TurnChangeRow

        origin, decision = Change.payload["origin"], Change.payload["decision"]
        # Continue can reuse both the task ID and the original message. Only
        # the turn's creation record distinguishes its decisions after a restart.
        created_here = select(TurnChangeRow.id).where(
            TurnChangeRow.research_id == self.research_id,
            TurnChangeRow.task_id == TaskRow.id,
            TurnChangeRow.generation == TaskRow.generation,
            TurnChangeRow.payload["table"].as_string() == Change.__tablename__,
            TurnChangeRow.payload["id"].as_string() == Change.id,
            TurnChangeRow.payload["created"].as_boolean().is_(True),
        ).exists()
        rows = self.session.execute(
            select(
                origin["task_id"].as_string(), decision["record_id"].as_string(),
                decision["question_id"].as_string(), Change.id,
            ).join(TaskRow, TaskRow.id == origin["task_id"].as_string()).where(
                Change.research_id == self.research_id,
                TaskRow.research_id == self.research_id,
                (TaskRow.generation == 1) | created_here,
                origin["actor"].as_string() == "assistant",
                decision["kind"].as_string() == "apply",
            )
        )
        by_finding = defaultdict(list)
        for task, record, question, event in rows:
            by_finding[task, record].append((question, event))
        return by_finding

    def read(self, raw, task_id):
        citations = [ReportCitation.model_validate(item) for item in raw or ()]
        for i, c in enumerate(citations):
            if not task_id or c.question_id or c.use == "historical":
                continue
            uses = self.applications.get((task_id, c.record_id), ())
            if len(uses) == 1:
                question, event = uses[0]
                citations[i] = c.model_copy(update={"question_id": question, "decision_id": event})
        return citations


class ReportJudgmentUpdate(BaseModel):
    claim_path: str
    record_id: str
    question_id: str | None = None
    question: str | None = None
    current_id: str
    needs_review: bool = False
    retired: bool = False
    historical: bool = False
    unresolved: bool = Field(default_factory=bool, exclude_if=lambda value: not value)
    title: str | None = Field(default=None, exclude_if=lambda value: not value)
    causes: list[ReviewCause] = Field(default_factory=list, exclude_if=lambda value: not value)
    summary: str
    reason: str | None = None


class ReportPassage(BaseModel):
    """A single reading stop, including every affected citation of this edition."""

    status: Literal["review", "unresolved", "revised", "retired"]
    citations: dict[str, ReportJudgmentUpdate]
    evidence_changes: list[ReviewCause] = Field(default_factory=list, exclude_if=lambda v: not v)


def affected_passages(
    changes: dict[str, ReportJudgmentUpdate],
    evidence: dict[str, list[ReviewCause]] | None = None,
) -> dict[str, ReportPassage]:
    by_path = defaultdict(dict)
    for key, change in changes.items():
        by_path[change.claim_path][key] = change
    for path in evidence or ():
        by_path.setdefault(path, {})
    passages = {}
    for path, links in by_path.items():
        direct = (evidence or {}).get(path, [])
        # One paragraph can mention a revision and a separate open question.
        # Pick a single navigation category. The two readings remain distinct.
        if any(c.needs_review for c in links.values()) or any(
            c.kind in {"fact", "material"} for c in direct
        ):
            status = "review"
        elif any(c.unresolved for c in links.values()) or direct:
            status = "unresolved"
        elif all(c.retired for c in links.values()):
            status = "retired"
        else:
            status = "revised"
        mentioned = {(c.id, c.kind) for link in links.values() for c in link.causes}
        passages[path] = ReportPassage(
            status=status, citations=links,
            evidence_changes=[c for c in direct if (c.id, c.kind) not in mentioned],
        )
    return passages


def _position(entry, question_id):
    return next((u for u in entry.question_uses if u.question_id == question_id), None)


def bind_citations(draft, materials):
    """Resolve the paragraph once. Never infer a question from the last opened tab."""
    receipts = {i.reference: i for i in materials.evidence if i.judgment_id}
    records = {entry.id: entry for entry in materials.records}
    citations = []
    for path, part in draft.located_parts():
        ids = {ref.record_id: set() for ref in part.comparison_refs}
        for group in ("evidence_refs", "result_refs", "source_refs"):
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
                    scope_limit=position.citation_limit if position else None,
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
    pending = retired = unresolved = False
    causes = []
    while True:
        entry = records.get(identity)
        if entry is None or identity in seen:
            unresolved = True
            reason = "暂时无法核对这项判断的后续记录。"
            break
        seen.add(identity)
        use = _position(entry, qid)
        if use:
            question = use.question
        elif (qid or entry.question_uses) and not entry.superseded_by and entry.action != "retire":
            unresolved = True
            reason = (
                "暂时无法核实这项判断在原问题下的使用记录。"
                if qid else "暂时无法确定这项判断在交付时用于哪个研究问题。"
            )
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
            causes = use.causes if use else entry.fact_checks
            reasons = [c.reason for c in causes]
            if not use:
                reasons.extend(entry.review_summary)
            reason = " ".join(dict.fromkeys(reasons)) or reason
        elif retired:
            reason = use.reason if use else entry.revision_reason or reason
        elif use and identity == citation.record_id and use.citation_limit != citation.scope_limit:
            pending = True
            reason = use.citation_limit or "原先的适用范围已调整，请核对本段的解释。"
        break
    # A new doubt about an interpretation does not change that it was held at the time.
    if citation.use == "historical" and (pending or unresolved) and identity == citation.record_id:
        return None
    if not (pending or retired or unresolved or identity != citation.record_id):
        return None
    return ReportJudgmentUpdate(
        claim_path=citation.claim_path,
        record_id=citation.record_id,
        question_id=qid,
        question=question,
        historical=citation.use == "historical",
        current_id=identity,
        retired=retired,
        unresolved=unresolved,
        title=records[citation.record_id].title if citation.record_id in records else None,
        causes=causes,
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
            "unresolved" if item.unresolved else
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
