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
from grammosaic.research.records import project_evidence_objects, read_records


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
        "pairing",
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
    inference: bool = Field(default_factory=bool, exclude_if=lambda value: not value)
    basis: RecordTarget | None = None
    replacement: RecordTarget | None = None
    analysis_id: str | None = None
    record_id: str | None = None
    previous_id: str | None = None
    scopes: list[TurnScope] = Field(default_factory=list)
    status: Literal["current", "pending", "history", "context", "closure"] | None = None


class TurnOutcome(Model):
    reply_id: str | None = None
    status: Literal[
        "delivered", "discussion", "waiting", "working", "input", "partial", "blocked",
        "interrupted", "stopped", "superseded", "fulfilled",
    ]
    outstanding: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


class HistoryTurn(Model):
    id: str
    at: str | None = None
    question_ids: list[str] = Field(default_factory=list)
    sources: list[HistoryReadingSource] = Field(default_factory=list)
    views: list[DeliveryArtifact] = Field(default_factory=list)
    notes: list[TurnNote] = Field(default_factory=list)
    later: list[TurnNote] = Field(default_factory=list)
    matches: list[str] = Field(default_factory=list)
    outcome: TurnOutcome | None = Field(default=None, exclude_if=lambda value: value is None)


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
                task.status,
                p["created_at"].as_string().label("created"),
                p["work_resolution"]["generation"].as_integer().label("resolution_generation"),
                p["work_resolution"]["disposition"].as_string().label("resolution"),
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
                inference=entry.basis == "inference",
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
                inference=entry is not None and entry.basis == "inference",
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


def _question_excerpt(text):
    """Keep the request after an introductory sentence. Never paraphrase the user."""
    text = text.strip()
    first = _excerpt(text, "")
    if first and len(first) < 22 and text != first:
        second = _excerpt(text[len(first):], "")
        if second:
            return text[:text.find(second, len(first)) + len(second)]
    return first


def _outcome(events, tasks):
    # Only a final reply for this turn (or an explicit disposition) resolves
    # the delivery. A successful preparatory run cannot resolve a failed task.
    reply = max((e for e in events if e.kind == "result"), key=lambda e: e.id, default=None)
    active = max(tasks, key=lambda t: t.created or "", default=None)
    reply_id = str(reply.id) if reply else None
    if active:
        if active.resolution_generation == active.generation and active.resolution:
            return TurnOutcome(status=active.resolution, reply_id=reply_id)
        status = {
            "interrupted": "interrupted", "failed": "interrupted", "stale": "interrupted",
            "stopped": "stopped", "queued": "working", "running": "working",
            "stopping": "working", "waiting_for_input": "input",
        }.get(active.status)
        if status and (
            not reply or active.id == reply.task_id or (active.created or "") > (reply.at or "")
        ):
            return TurnOutcome(status=status, reply_id=reply_id)
    if not reply:
        return None
    outstanding = []
    if reply.disposition == "wait_background":
        status = "waiting"
    elif reply.disposition == "wait_researcher":
        status = "input"
    elif reply.delivery_status in {"partial", "blocked"} or reply.disposition == "blocked":
        status = "partial" if reply.delivery_status == "partial" else "blocked"
        outstanding = list(dict.fromkeys(
            item["description"] for item in reply.delivery_items or ()
            if item.get("state") in {"missing", "blocked"} and item.get("description")
            and not item.get("id","").startswith("pending:")
        ))
    else:
        status = "discussion" if reply.discussion_only else "delivered"
    return TurnOutcome(reply_id=reply_id, status=status, outstanding=outstanding)


def _turns(session, record, needle):
    rid = record.id
    messages = discussion_messages(session, rid, with_delivery=True)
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
        if fallback is None:
            return groups.get(key)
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
        if kind in {"task", "operation", "revision", "record"}:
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
        excerpt = (_question_excerpt(text) if event and event.kind == "message" and not needle
                   else _excerpt(text, needle))
        item = HistoryReadingSource(**src.model_dump(), excerpt=excerpt)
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
    # Tasks without a final message still need a visible interruption. Associate a
    # continuation only through its persisted parent and generation.
    by_turn = defaultdict(list)
    for task in tasks.values():
        if task.withdrawn or task.worker:
            continue
        if task.generation not in anchors[task.id] and task.origin != "host_continuation":
            continue
        owner = locate(task.id, None, task.created, generation=task.generation)
        if owner:
            by_turn[owner.id].append(task)
    # Resolve citation locations once, and only for turns that have runs.
    # The timeline never needs to read the underlying tables or model payloads.
    with_runs = [
        turn for turn in groups.values() if any(s.ref.kind == "code" for s in turn.sources)
    ]
    if with_runs:
        project_evidence_objects(
            session,
            rid,
            entries.values(),
            record_ids={n.record_id for turn in with_runs for n in turn.notes if n.record_id},
            object_ids={
                s.ref.id for turn in with_runs for s in turn.sources if s.ref.kind == "code"
            },
        )
    for turn in groups.values():
        turn.outcome = _outcome(
            [messages[s.ref.id] for s in turn.sources if s.ref.kind == "message"],
            by_turn[turn.id],
        )
        originals = defaultdict(set)
        for note in turn.notes:
            entry = entries.get(note.record_id)
            if entry:
                for target in entry.evidence_objects:
                    if target.kind == "code" and target.artifact_name and not (
                        target.selection_ids or target.row_indices or target.pointer
                    ):
                        originals[target.id].add(target.artifact_name)
        for item in turn.sources:
            if item.ref.kind == "code" and item.ref.id in originals:
                item.details["cited_artifacts"] = sorted(originals[item.ref.id])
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
