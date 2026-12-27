"""One chronological reader over real discussions and saved research products."""

import json
import re
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import case, func, select, true

from grammosaic.app import storage as s
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import (
    Activity,
    _discussion_events,
    _overview,
    judgment_activity_sources,
)
from grammosaic.research.common_samples import sample_summaries
from grammosaic.research.history_work import HistoryReadingSource, saved_sources
from grammosaic.research.inquiry import InquiryOverview
from grammosaic.research.inquiry import overview as inquiry_overview
from grammosaic.research.memory_contracts import JudgmentKind, record_reading
from grammosaic.research.path import PathTarget
from grammosaic.research.records import read_record_relations


class HistoryReading(Model):
    research_id: str
    activities: list[Activity]
    sources: list[HistoryReadingSource]
    total: int
    ungrouped_count: int
    next_offset: int | None = None


class ActivityWorkItem(Model):
    title: str
    target: PathTarget
    activity_ids: list[str]
    artifact_category: Literal["figure", "table", "work"] | None = None


class ExecutionProgress(Model):
    id: str
    title: str
    status: str
    activity_ids: list[str]
    analysis_id: str | None
    run_at: str | None
    target: PathTarget


class FindingEvidence(Model):
    title: str
    kind: Literal["figure", "table", "work"]
    target: PathTarget


class OverviewFinding(Model):
    id: str
    title: str
    summary: str
    question: str
    judgment_kind: JudgmentKind | None = None
    qualification: str | None = None
    evidence_scope: str | None = None
    limitations: list[str]
    activity_ids: list[str]
    evidence: list[FindingEvidence]


class QuestionFindings(Model):
    research_id: str
    question: str
    findings: list[OverviewFinding]
    pending_judgments: dict[str, str] | None = None


class ActivityWorkCatalog(Model):
    inquiry: InquiryOverview | None = None
    activities: list[Activity]
    items: list[ActivityWorkItem]
    runs: list[ExecutionProgress]
    finding_titles: dict[str, str] | None = None
    research_path: QuestionFindings | None = None


def _question_findings(session, record, sources, files, entries):
    # Every navigation target comes from a cited original and the owning
    # research's catalog. A discussed object or a sibling file is not evidence.
    originals = {
        (kind, identity, None): FindingEvidence(
            title=source.title,
            kind="figure" if kind == "visualization" else "work",
            target=PathTarget(kind=kind, id=identity),
        )
        for (kind, identity), source in sources.items()
        if kind
        in {
            "analysis",
            "code",
            "report",
            "visualization",
            "material",
            "task",
        }
    }
    for (run_id, name), (title, category) in files.items():
        originals["code", run_id, name] = FindingEvidence(
            title=title,
            kind=category,
            target=PathTarget(kind="code", id=run_id, artifact_name=name),
        )

    records = [
        entry
        for entry in entries
        if record_reading(entry) == "current"
    ]
    cited_samples = {
        obj.id for entry in records for obj in entry.evidence_objects if obj.kind == "common_sample"
    }
    for ref, info in sample_summaries(session, record.id, cited_samples).items():
        originals["common_sample", ref, None] = FindingEvidence(
            title=info["title"], kind="work", target=PathTarget(kind="common_sample", id=ref)
        )

    by_id = {entry.id: entry for entry in entries}

    findings = []
    tables = {}
    for entry in sorted(records, key=lambda r: r.created_at or "", reverse=True):
        evidence = []
        for obj in entry.evidence_objects:
            original = originals.get((obj.kind, obj.id, obj.artifact_name))
            label = {
                "passage": "来源原文", "measurement": "测量定义", "record": "原判断",
                "message": "研究原话", "observation": "原始读件", "inquiry": "研究问题或概念",
                "input": "运行时输入",
            }.get(obj.kind)
            if obj.kind == "code" and obj.pointer:
                label = "代码运行结果"
            if label or obj.column:
                target = PathTarget(kind="evidence", id=obj.id, location=obj)
                link = FindingEvidence(kind="work", title=label or obj.column, target=target)
                if link not in evidence:
                    evidence.append(link)
                continue
            if original is None:
                continue
            target = original.target.model_copy(
                update={
                    **obj.part(),
                    "selection_ids": obj.selection_ids,
                    "row_indices": obj.row_indices,
                }
            )
            title = (
                obj.sample_reading.title(
                    original.title, exact=obj.id.endswith("/exact_glottocode")
                ) if obj.sample_reading else original.title
            )
            if obj.member_focus:
                title += f"（{obj.member_focus.title()}）"
            elif obj.row_indices and len(obj.row_indices) == 1:
                title += f"（第 {obj.row_indices[0] + 1} 条记录）"
            link = original.model_copy(update={"target": target, "title": title})
            if link not in evidence:
                evidence.append(link)
        activity_ids = []
        for key in judgment_activity_sources(entry, by_id):
            source = sources.get(key)
            if source and source.activity_ids:
                activity_ids = (
                    [source.primary_activity_id]
                    if source.primary_activity_id
                    else source.activity_ids
                )
                break
        # A table a finding discusses can be opened as work even when the finding
        # does not cite its rows. Only sealed citations become evidence links.
        for obj in (*entry.targets, *entry.evidence_objects):
            original = originals.get((obj.kind, obj.id, obj.artifact_name))
            if original and original.kind == "table":
                key = (obj.id, obj.artifact_name, tuple(activity_ids))
                tables[key] = ActivityWorkItem(
                    title=original.title, target=original.target, activity_ids=activity_ids,
                    artifact_category=original.kind,
                )
        # Uses are read under their own question. Keep the work items above navigable.
        if entry.question_uses:
            continue
        findings.append(
            OverviewFinding(
                id=entry.id,
                title=entry.title,
                summary=entry.summary,
                question=entry.research_question or "",
                judgment_kind=entry.judgment_kind,
                evidence_scope=entry.evidence_scope,
                qualification=entry.qualification,
                limitations=entry.limitations,
                evidence=evidence,
                activity_ids=activity_ids,
            )
        )
    return QuestionFindings(
        research_id=record.id,
        question=record.payload.get("question") or "",
        findings=findings,
        pending_judgments={
            entry.id: entry.title or entry.text
            for entry in entries
            if entry.record_type == "finding"
            and not entry.question_uses
            and record_reading(entry) == "pending"
        }
        or None,
    ), list(tables.values())


def _reply_originals(session, research_id, sources):
    """Only links delivered in a visible answer, never a list of retrieval hits."""
    from grammosaic.research.delivery import reply_citations

    task = s.TaskRow.payload
    result = task["result"]
    rows = session.execute(
        select(s.TaskRow.id, result["text"].as_string(), result["inline_links"], result["sources"])
        .where(
            s.TaskRow.research_id == research_id,
            s.TaskRow.status == "succeeded",
            *_visible_generation(s.TaskRow.generation),
            func.json_type(task, "$.result.inline_links") == "object",
        )
        .order_by(task["created_at"].as_string(), s.TaskRow.id)
    )
    seen = set()
    for task_id, text, links, references in rows:
        if not links or not any(link["kind"] == "evidence" for link in links.values()):
            continue
        task_source = sources.get(("task", task_id))
        ids = task_source.activity_ids if task_source else []
        if task_source and task_source.primary_activity_id:
            ids = [task_source.primary_activity_id]
        titles = {
            ref["result_ref"]: (ref.get("chapter") or {}).get("title") or ref.get("title")
            for ref in references or ()
        }
        for href, label in reply_citations(text or ""):
            raw = links.get(href)
            if not raw or raw["kind"] != "evidence":
                continue
            target = PathTarget.model_validate(raw)
            location = target.location
            if not location or location.kind not in {
                "knowledge", "measurement", "observation", "passage", "upload",
            }:
                continue
            key = location.location_key(), tuple(ids)
            if key in seen:
                continue
            seen.add(key)
            exact = location.id + "#" + (location.pointer or "")
            title = titles.get(exact) or titles.get(location.id)
            name = "　".join(dict.fromkeys(x for x in (title, label) if x))
            yield ActivityWorkItem(title=name or "答复引用的原件", target=target, activity_ids=ids)


def activity_work(service, owner, research_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        entries = read_record_relations(session, record)
        overview = _overview(
            session,
            record,
            limit=None,
            messages=(),
            include_operations=False,
            entries=entries,
            work_only=True,
        )
        from grammosaic.research.delivery import (
            DeliveryArtifact,
            _code_directory,
            _code_product_label,
            saved_visualization_readings,
        )

        outputs = {}
        files = {}
        for run_id, _, title, views, has_outputs, _ in _code_directory(
            session, research_id, require_task=False, include_readable_files=True
        ):
            for view in views or []:
                if label := _code_product_label(view):
                    files[run_id, view["name"]] = label, view["category"]
            if has_outputs:
                outputs[run_id] = [
                    (v["name"], v["title"], v["category"])
                    for v in views or [] if v["typed"]
                ] or [(None, title, "work")]
        sources = {(s.ref.kind, s.ref.id): s for s in overview.sources}
        readings = {}
        for task_id, values in saved_visualization_readings(session, research_id).items():
            task = sources.get(("task", task_id))
            for value in values or []:
                product = DeliveryArtifact.model_validate(value)
                if product.target.visualization_reading is not None:
                    readings.setdefault(product.target.id, []).append((task, product))

        owners = {
            run_id: analysis["id"]
            for analysis in record.payload.get("analyses", [])
            for run_id in analysis.get("code_run_ids", [])
        }
        runs = []
        items = []
        for source in overview.sources:
            ids = (
                [source.primary_activity_id] if source.primary_activity_id else source.activity_ids
            )
            kind, identity = source.ref.kind, source.ref.id
            if kind == "code":
                runs.append(
                    ExecutionProgress(
                        id=identity,
                        title=source.title,
                        status=source.status,
                        activity_ids=ids,
                        analysis_id=owners.get(identity),
                        run_at=source.created_at,
                        target=PathTarget(kind="code", id=identity),
                    )
                )
                for name, title, category in outputs.get(identity, []):
                    items.append(
                        ActivityWorkItem(
                            title=title or source.title,
                            artifact_category=category,
                            activity_ids=ids,
                            target=PathTarget(kind="code", id=identity, artifact_name=name),
                        )
                    )
            elif kind == "visualization" and identity in readings:
                for task, product in readings[identity]:
                    reading_activities = (
                        [task.primary_activity_id]
                        if task and task.primary_activity_id
                        else task.activity_ids
                        if task and task.activity_ids
                        else ids
                    )
                    items.append(
                        ActivityWorkItem(
                            title=product.label,
                            activity_ids=reading_activities,
                            target=product.target,
                        )
                    )
            elif kind in {"analysis", "report", "visualization"}:
                items.append(
                    ActivityWorkItem(
                        title=source.title,
                        activity_ids=ids,
                        target=PathTarget(kind=kind, id=identity),
                    )
                )
        path, tables = _question_findings(session, record, sources, files, entries)
        items.extend(tables)
        items.extend(_reply_originals(session, research_id, sources))
        titles = {}
        for finding in path.findings:
            if len(finding.activity_ids) == 1:
                titles.setdefault(finding.activity_ids[0], finding.title)
        return ActivityWorkCatalog(
            inquiry=inquiry_overview(session, record, files, entries=entries),
            research_path=path,
            activities=overview.activities,
            finding_titles=titles,
            items=items,
            runs=runs,
        )


def _visible_parts():
    """Project assistant output text/annotations in SQLite, never native receipts."""
    output = func.json_each(s.EventRow.payload, "$.data.response.output").table_valued(
        "key", "value"
    )
    parts = func.json_each(output.c.value, "$.content").table_valued("value")
    return (
        select(
            func.json_group_array(
                func.json_object("message", output.c.key, "part", func.json(parts.c.value))
            )
        )
        .select_from(output)
        .join(parts, true())
        .where(
            func.json_extract(output.c.value, "$.type") == "message",
            func.json_extract(output.c.value, "$.role") == "assistant",
            func.json_extract(parts.c.value, "$.type") == "output_text",
        )
        .correlate(s.EventRow)
        .scalar_subquery()
    )


def _message_projection():
    data = s.EventRow.payload["data"]
    return select(
        s.EventRow.id,
        s.EventRow.task_id,
        s.EventRow.generation,
        s.EventRow.payload["kind"].as_string().label("kind"),
        s.EventRow.payload["at"].as_string().label("at"),
        data["source"].as_string().label("source"),
        data["role"].as_string().label("role"),
        func.coalesce(data["text"].as_string(), data["question"].as_string(), "").label("text"),
        case(
            (s.EventRow.payload["kind"].as_string() == "model_completed", _visible_parts()),
            else_="[]",
        ).label("parts"),
    )


def _text(row):
    if row.kind != "model_completed":
        return row.text
    from grammosaic.research.web_citations import visible_message

    messages = {}
    for part in json.loads(row.parts):
        messages.setdefault(part["message"], []).append(part["part"])
    return "\n\n".join(visible_message({"content": parts}) for parts in messages.values())


def _read_message(session, record, event_id):
    """Read an original event regardless of later task generations or regrouping."""
    try:
        identity = int(event_id)
    except (TypeError, ValueError) as error:
        raise NotFoundError("原消息不存在。") from error
    row = session.execute(
        _message_projection()
        .join(s.TaskRow, s.TaskRow.id == s.EventRow.task_id)
        .where(
            s.TaskRow.research_id == record.id,
            s.EventRow.id == identity,
            *visible_discussion(),
        )
    ).first()
    if row is None:
        raise NotFoundError("原消息不属于本研究。")
    # These are the immutable event's own attachments. Never substitute the
    # current task attachments, browser selection or latest scientific object.
    extras = session.execute(
        select(
            s.EventRow.payload["data"]["references"],
            s.EventRow.payload["data"]["trial_focus"],
            s.EventRow.payload["data"]["operation_id"],
        ).where(s.EventRow.id == identity)
    ).one()
    return {
        "event_id": row.id,
        "task_id": row.task_id,
        "generation": row.generation,
        "kind": row.kind,
        "at": row.at,
        "data": {
            "text": _text(row),
            "source": row.source or ("assistant" if row.kind != "message" else "user_request"),
            "role": row.role or ("assistant" if row.kind != "message" else "user"),
            "references": extras[0] or [],
            **{
                key: value
                for key, value in zip(("trial_focus", "operation_id"), extras[1:], strict=True)
                if value is not None
            },
        },
    }


def read_message(service, owner, research_id, event_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        return _read_message(session, record, event_id)


def _moment(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise InvalidInputError("时间筛选需要 ISO 日期时间。") from error
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _excerpt(text, query):
    """A readable sentence around a match; the read link retains the complete source."""
    text = text.strip()
    if not text:
        return None
    paragraphs = re.split(r"\n\s*\n|(?<=[。！？!?])\s*|(?<=\.)\s+", text)
    return next(
        (part.strip() for part in paragraphs if query and query in part.casefold()),
        paragraphs[0].strip(),
    )


def history_filter(query, after, before, offset, limit):
    if offset < 0 or not 1 <= limit <= 1000:
        raise InvalidInputError("读取分页参数无效。")
    lower, upper = _moment(after), _moment(before)
    if lower is not None and upper is not None and lower >= upper:
        raise InvalidInputError("起始时间必须早于结束时间。")
    needle = (query or "").strip().casefold()
    return needle, lower, upper


def _visible_generation(generation):
    task = s.TaskRow.payload
    withdrawn = task["withdrawn_from_generation"].as_integer()
    return (
        func.json_extract(task, "$.worker").is_(None),
        func.coalesce(task["withdrawn"].as_boolean(), False).is_(False),
        withdrawn.is_(None) | (generation < withdrawn),
    )


def visible_discussion():
    return (*_visible_generation(s.EventRow.generation), _discussion_events())


def discussion_messages(session, research_id, *, with_delivery=False):
    query = _message_projection()
    if with_delivery:
        # Historical outcomes belong to this reply, even if its task has since
        # acquired another generation. Never read model receipts for this index.
        data = s.EventRow.payload["data"]
        query = query.add_columns(
            data["disposition"].as_string().label("disposition"),
            data["discussion_only"].as_boolean().label("discussion_only"),
            data["delivery"]["status"].as_string().label("delivery_status"),
            case(
                (data["delivery"]["status"].as_string().in_(("partial", "blocked")),
                 data["delivery"]["items"].as_json()),
                else_=None,
            ).label("delivery_items"),
        )
    return {
        str(row.id): row
        for row in session.execute(
            query
            .join(s.TaskRow, s.TaskRow.id == s.EventRow.task_id)
            .where(s.TaskRow.research_id == research_id, *visible_discussion())
        )
    }


def read(
    service,
    owner,
    research_id,
    *,
    activity_id=None,
    query=None,
    after=None,
    before=None,
    offset=0,
    limit=50,
):
    needle, lower, upper = history_filter(query, after, before, offset, limit)
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        messages = discussion_messages(session, research_id)
        # The projected original messages also supply each history source's metadata.
        overview = _overview(
            session, record, activity_id=activity_id, limit=None,
            messages=messages.values(), include_operations=False,
        )
        records = list(
            session.execute(
                select(
                    s.MemoryRow.id,
                    s.MemoryRow.payload["title"].as_string(),
                    s.MemoryRow.payload["summary"].as_string(),
                    s.MemoryRow.payload["text"].as_string(),
                    s.MemoryRow.payload["record_type"].as_string(),
                    func.json_type(s.MemoryRow.payload, "$.concern"),
                ).where(s.MemoryRow.research_id == research_id)
            )
        )
        record_text = {
            identity: "\n\n".join(dict.fromkeys(value for value in (summary, text) if value))
            for identity, title, summary, text, record_type, concern in records
        }
        record_details = {
            identity: {"record_type": record_type, "has_concern": concern == "object"}
            for identity, title, summary, text, record_type, concern in records
        }
        from grammosaic.research.records import _guidance

        for entry in _guidance(record):
            record_text[entry.id] = entry.summary or entry.text
            record_details[entry.id] = {"record_type": "expert_guidance", "has_concern": False}
        selected = []
        sources, _ = saved_sources(session, record, overview.sources)
        for source in sources:
            kind = source.ref.kind
            if kind in {"task", "operation", "revision"}:
                continue
            text = record_text.get(source.ref.id, "") if kind == "record" else ""
            if kind == "message":
                message = messages.get(source.ref.id)
                if message is None:
                    continue
                if message.kind == "message" and message.source == "host_continuation":
                    continue
                text = _text(message)
                if not text.strip():
                    continue
            if not needle and kind == "record" and source.status == "superseded":
                continue
            if not needle and kind == "record" and source.ref.id.startswith("operation:"):
                continue
            # Activity-title hits are opened as activities in the same reader;
            # they do not turn every member into a matching original quotation.
            searchable = "\n\n".join((source.title, text))
            if needle and needle not in searchable.casefold():
                continue
            stamp = _moment(source.created_at)
            if not needle and activity_id is None and stamp is None:
                continue
            if lower is not None and (stamp is None or stamp <= lower):
                continue
            if upper is not None and (stamp is None or stamp >= upper):
                continue
            value = HistoryReadingSource(
                **source.model_dump(exclude={"excerpt"}),
                excerpt=_excerpt(text or source.title, needle),
            )
            if kind == "message":
                value.read = f"/api/researches/{research_id}/history/messages/{source.ref.id}"
            if kind == "record":
                value.details = {**value.details, **record_details.get(source.ref.id, {})}
            selected.append(value)
        selected.sort(
            key=lambda item: (
                _moment(item.created_at) or datetime.min.replace(tzinfo=UTC),
                int(item.ref.id) if item.ref.kind == "message" else 0,
                item.ref.kind,
                item.ref.id,
            )
        )
        return HistoryReading(
            research_id=research_id,
            activities=overview.activities,
            sources=selected[offset : offset + limit],
            total=len(selected),
            ungrouped_count=sum(item.primary_activity_id is None for item in selected),
            next_offset=offset + limit if offset + limit < len(selected) else None,
        )
