"""A discussion index over the same immutable messages, decisions and work as the graph."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Literal

from pydantic import Field
from sqlalchemy import func, select

from grammosaic.app import storage as s
from grammosaic.platform.contracts import Model
from grammosaic.research import inquiry, judgment_evolution
from grammosaic.research.activities import _overview
from grammosaic.research.delivery import DeliveryArtifact, saved_visualization_readings
from grammosaic.research.history_reading import (
    HistoryReadingSource,
    _excerpt,
    _moment,
    _text,
    discussion_messages,
    history_filter,
)
from grammosaic.research.judgment_state import Reading
from grammosaic.research.memory_contracts import record_reading
from grammosaic.research.objects import RecordTarget
from grammosaic.research.records import read_records


class TurnScope(Model):
    question_id: str
    status: Reading
    reason: str | None = None
    successor: str | None = None


class TurnNote(Model):
    id: str
    kind: Literal[
        "question",
        "clarify",
        "adopt",
        "apply",
        "correct_fact",
        "challenge",
        "retain",
        "narrow",
        "revise",
        "coexist",
        "withdraw",
        "finding",
        "reason",
        "expert_guidance",
    ]
    at: str | None = None
    actor: Literal["assistant", "user"] | None = None
    question_id: str | None = None
    text: str
    reason: str | None = None
    previous: str | None = None
    excerpt: str | None = None
    question_at_time: str | None = None
    qualification: str | None = None
    basis: RecordTarget | None = None
    replacement: RecordTarget | None = None
    analysis_id: str | None = None
    record_id: str | None = None
    previous_id: str | None = None
    scopes: list[TurnScope] = Field(default_factory=list)
    status: Literal["current", "pending", "history", "context", "closure"] | None = None


class HistoryTurn(Model):
    id: str
    at: str | None = None
    question_ids: list[str] = Field(default_factory=list)
    sources: list[HistoryReadingSource] = Field(default_factory=list)
    views: list[DeliveryArtifact] = Field(default_factory=list)
    notes: list[TurnNote] = Field(default_factory=list)
    later: list[TurnNote] = Field(default_factory=list)
    matches: list[str] = Field(default_factory=list)


class HistoryTurns(Model):
    turns: list[HistoryTurn]
    total: int
    next_offset: int | None = None


def _tasks(session, research_id):
    task = s.TaskRow
    p = task.payload
    return {
        row.id: row
        for row in session.execute(
            select(
                task.id,
                task.generation,
                p["origin"].as_string().label("origin"),
                p["parent_id"].as_string().label("parent"),
                p["session_context"]["continuation_from"]["task_id"].as_string().label("resume"),
                p["session_context"]["continuation_from"]["generation"]
                .as_integer()
                .label("resume_generation"),
                p["withdrawn_from_generation"].as_integer().label("withdrawn_from"),
                p["inquiry_id"].as_string().label("question"),
                func.json_extract(p, "$.worker").is_not(None).label("worker"),
                p["withdrawn"].as_boolean().label("withdrawn"),
            ).where(task.research_id == research_id)
        )
    }


def _scopes(entry):
    return [
        TurnScope(
            question_id=use.question_id,
            status=use.status,
            successor=use.successor,
            reason=use.explanation(),
        )
        for use in entry.question_uses
    ]


def _statement(entry):
    return entry.summary or entry.content or entry.text


def _annotations(session, research_id, entries, decisions):
    row = s.InquiryRevisionRow
    previous = {}
    wording = {}
    for rev in session.scalars(
        select(row)
        .where(row.research_id == research_id, inquiry.visible_revision())
        .order_by(row.subject_id, row.version)
    ):
        item = inquiry._item(rev)
        if item.content.kind != "question":
            continue
        wording[item.id, item.version] = item.content.text
        old = previous.get(item.id)
        previous[item.id] = item.content.text
        if old is not None and not item.clarification:
            continue  # Layout, wording and analysis links are not scientific corrections.
        yield (
            item.origin.task_id,
            item.origin.message_event_id,
            TurnNote(
                id=f"{item.id}:{item.version}",
                kind="clarify" if item.clarification else "question",
                at=item.updated_at,
                actor=item.origin.actor,
                question_id=item.id,
                text=item.content.text,
                previous=old,
                reason=item.clarification,
            ),
        )
    for entry in entries.values():
        if not entry.record_type and not entry.created_at:
            continue
        origin = entry.origin
        yield (
            entry.source_task or (origin and origin.task_id),
            (entry.source_message_event_id or (origin and origin.message_event_id)),
            TurnNote(
                id=entry.id,
                kind=entry.record_type or "finding",
                at=entry.created_at,
                actor=origin and origin.actor,
                text=_statement(entry),
                record_id=entry.id,
                previous_id=entry.supersedes,
                qualification=entry.qualification,
                previous=_statement(entries[entry.supersedes])
                if entry.supersedes in entries
                else None,
                scopes=_scopes(entry),
                status=None if entry.question_uses else record_reading(entry),
            ),
        )
    for event in decisions:
        change = event.decision
        original_id = getattr(change, "record_id", None)
        resulting_id = getattr(change, "resulting_record_id", None)
        entry = entries.get(resulting_id or original_id)
        prior = entries.get(original_id) if resulting_id else None
        condition = getattr(change, "condition", None)
        question = getattr(change, "question_id", None)
        yield (
            event.origin.task_id,
            event.origin.message_event_id,
            TurnNote(
                id=event.id,
                kind=change.kind,
                actor=event.origin.actor,
                at=event.created_at,
                question_id=question,
                question_at_time=wording.get((question, event.question_version)),
                qualification=entry and entry.qualification,
                basis=change.source
                if change.kind == "correct_fact"
                else getattr(change, "basis", None),
                replacement=getattr(change, "replacement", None),
                analysis_id=getattr(change, "analysis_id", None),
                text=_statement(entry) if entry else condition or event.reason,
                reason=event.reason if entry or condition else None,
                record_id=entry and entry.id,
                previous_id=prior and prior.id,
                previous=prior and _statement(prior),
                scopes=_scopes(entry) if entry else [],
            ),
        )


def _turns(session, record, needle):
    rid = record.id
    messages = discussion_messages(session, rid)
    tasks = _tasks(session, rid)
    decisions = judgment_evolution.changes(session, rid)
    entries = {e.id: e for e in read_records(session, record, decisions=decisions)}
    overview = _overview(
        session,
        record,
        limit=None,
        messages=messages.values(),
        include_operations=False,
        entries=list(entries.values()),
    )
    activities = {a.id: a.title for a in overview.activities}
    groups = {}
    search = defaultdict(list)
    anchors = defaultdict(dict)
    for event in sorted(messages.values(), key=lambda m: m.id):
        if event.kind == "message" and event.source not in ("host_continuation", "background"):
            anchors[event.task_id][event.generation] = event.id

    def locate(task_id, fallback, at, *, message_id=None, generation=None):
        # A user follow-up can have a parent too. Only an explicit continuation
        # inherits the originating discussion, never the nearest timestamp.
        visited = set()
        task = tasks.get(task_id)
        while task and task.id not in visited:
            if (
                task.withdrawn
                or task.worker
                or (task.withdrawn_from and generation and generation >= task.withdrawn_from)
            ):
                return None
            visited.add(task.id)
            if anchors[task.id] or task.origin != "host_continuation":
                break
            generation = task.resume_generation
            task = tasks.get(task.resume or task.parent)
        anchor = messages.get(str(message_id))
        if (
            not anchor
            or anchor.kind != "message"
            or anchor.source in ("host_continuation", "background")
        ):
            anchor = None
            if task:
                candidates = anchors[task.id]
                if generation is not None:
                    keys = [g for g in candidates if g <= generation]
                    if keys:
                        anchor = messages[str(candidates[max(keys)])]
                elif len(candidates) == 1:
                    anchor = messages[str(next(iter(candidates.values())))]
        key = f"message:{anchor.id}" if anchor else fallback
        turn = groups.setdefault(key, HistoryTurn(id=key, at=anchor.at if anchor else at))
        if task and task.question and task.question not in turn.question_ids:
            turn.question_ids.append(task.question)
        return turn

    owners = {
        (kind, identity): a["id"]
        for a in record.payload.get("analyses", [])
        for kind, field in (("code", "code_run_ids"), ("visualization", "visualization_ids"))
        for identity in a.get(field, [])
    }
    views = {}
    for src in overview.sources:
        kind, identity = src.ref.kind, src.ref.id
        if kind == "visualization":
            views[identity] = src
        if kind in {"task", "operation", "job", "revision", "record"}:
            continue
        event = messages.get(identity) if kind == "message" else None
        if (
            event
            and event.kind == "message"
            and event.source in ("host_continuation", "background")
        ):
            continue
        text = _text(event) if event else src.title
        if not text.strip() or not (src.created_at or src.task_id):
            continue
        key = f"{kind}:{identity}"
        turn = locate(
            src.task_id,
            key,
            src.created_at,
            generation=event.generation if event else src.details.get("generation"),
            message_id=src.details.get("message_event_id"),
        )
        if not turn:
            continue
        item = HistoryReadingSource(**src.model_dump(), excerpt=_excerpt(text, needle))
        if event:
            item.read = f"/api/researches/{rid}/history/messages/{identity}"
        if (kind, identity) in owners:
            item.details["analysis_id"] = owners[kind, identity]
        turn.sources.append(item)
        search[turn.id].append(
            (
                key,
                item.created_at,
                [text, src.title, *(activities.get(i, "") for i in src.activity_ids)],
            )
        )

    # A saved map and a tree can use the same visualization identifier.
    # Preserve the actual view and selection delivered in this particular turn.
    for task_id, products in saved_visualization_readings(session, rid).items():
        for raw in products or []:
            product = DeliveryArtifact.model_validate(raw)
            source = views.get(product.target.id)
            if source is None or not product.target.visualization_reading:
                continue
            key = f"visualization:{source.ref.id}"
            turn = locate(task_id, key, source.created_at, generation=tasks[task_id].generation)
            if not turn:
                continue
            if not any(s.ref == source.ref for s in turn.sources):
                turn.sources.append(
                    HistoryReadingSource(**source.model_dump(), excerpt=source.title)
                )
            turn.views.append(product)
            search[turn.id].append((key, turn.at, [product.label, source.title]))

    clarifications = {}
    for task_id, event_id, note in _annotations(session, rid, entries, decisions):
        turn = locate(task_id, note.id, note.at, message_id=event_id)
        if not turn:
            continue
        if note.question_id and note.question_id not in turn.question_ids:
            turn.question_ids.append(note.question_id)
        if note.kind == "clarify":
            clarifications[note.question_id] = note
        entry = entries.get(note.record_id)
        searchable = [
            note.text,
            note.reason,
            note.previous,
            note.qualification,
            note.question_at_time,
        ]
        if entry and needle:
            for text in (entry.title, entry.text, entry.content):
                if (
                    text
                    and needle in text.casefold()
                    and not any(needle in value.casefold() for value in searchable if value)
                ):
                    note.excerpt = _excerpt(text, needle)
                    searchable.append(text)
                    break
        turn.notes.append(note)
        search[turn.id].append((note.id, note.at or turn.at, searchable))
    for turn in groups.values():
        turn.notes.sort(key=lambda n: _moment(n.at) or datetime.min.replace(tzinfo=UTC))
        # A finding and its application can be recorded in one turn. Keep
        # the separate applications, including their original question versions.
        applications = {n.record_id: n.id for n in turn.notes if n.kind == "apply"}
        if applications:
            turn.notes = [n for n in turn.notes if n.kind != "finding" or n.id not in applications]
            search[turn.id] = [
                (applications.get(key, key), at, texts) for key, at, texts in search[turn.id]
            ]
        turn.later = [
            clarifications[q]
            for q in turn.question_ids
            if q in clarifications
            and turn.at
            and clarifications[q].at
            and _moment(clarifications[q].at) > _moment(turn.at)
            and clarifications[q] not in turn.notes
        ]
    return groups, search


def read_turns(
    service, owner, research_id, *, query=None, after=None, before=None, offset=0, limit=30
):
    """Match individual events, then page whole turns. No stored timeline or generated narrative."""
    needle, lower, upper = history_filter(query, after, before, offset, limit)
    with service.database.session() as session:
        groups, search = _turns(session, service.owned(session, owner, research_id), needle)
    selected = []
    for key, turn in groups.items():
        if needle or lower or upper:
            for identity, at, texts in search[key]:
                stamp = _moment(at)
                if lower and (not stamp or stamp <= lower):
                    continue
                if upper and (not stamp or stamp >= upper):
                    continue
                if needle and not any(needle in t.casefold() for t in texts if t):
                    continue
                if identity not in turn.matches:
                    turn.matches.append(identity)
            if not turn.matches:
                continue
        turn.sources.sort(
            key=lambda s: (
                _moment(s.created_at) or datetime.min.replace(tzinfo=UTC),
                int(s.ref.id) if s.ref.kind == "message" else 0,
            )
        )
        selected.append(turn)
    selected.sort(
        key=lambda t: (
            _moment(t.at) or datetime.min.replace(tzinfo=UTC),
            t.id,
        ),
        reverse=True,
    )
    end = offset + limit
    return HistoryTurns(
        turns=selected[offset:end],
        total=len(selected),
        next_offset=end if end < len(selected) else None,
    )
