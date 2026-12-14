"""One chronological reader over real discussions and saved research products."""

import json
import re
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import case, func, select, true

from grammosaic.app import storage as s
from grammosaic.app.relationships.published import published_result_binding
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import (
    Activity,
    HistorySource,
    _discussion_events,
    _overview,
    _result_task,
    _source_task,
    _source_title,
    judgment_activity_sources,
)
from grammosaic.research.common_samples import sample_summaries
from grammosaic.research.inquiry import InquiryOverview
from grammosaic.research.inquiry import overview as inquiry_overview
from grammosaic.research.memory_contracts import JudgmentKind, record_reading
from grammosaic.research.path import PathTarget
from grammosaic.research.records import read_record_relations


class HistoryReadingSource(HistorySource):
    excerpt: str | None = None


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
    method_id: str | None = None
    run_at: str | None = None


class AnalysisProgress(Model):
    id: str
    title: str
    status: str
    activity_id: str | None = None
    target: PathTarget | None = None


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
    analyses: list[AnalysisProgress]
    finding_titles: dict[str, str] | None = None
    research_path: QuestionFindings | None = None


def _method_runs(session, research_id):
    job = s.RelationshipJobRow
    frozen = s.RelationshipRevisionRow
    result = s.RelationshipResultRow
    return session.execute(
        select(
            job.id,
            job.plan_id,
            job.kind,
            job.payload["created_at"].as_string().label("created_at"),
            frozen.payload["workspace_plan"]["id"].as_string().label("method_id"),
            frozen.payload["workspace_plan"]["version"].as_integer().label("method_version"),
            frozen.payload["workspace_plan"]["title"].as_string().label("method_title"),
            _source_title(job).label("job_title"),
            _source_task(job).label("task_id"),
            _result_task(job).label("result_task"),
            result.payload["created_at"].as_string().label("result_created"),
            job.status,
            result.id.label("result_id"),
            job.payload["revision"].as_integer().label("revision"),
        )
        .select_from(job)
        .outerjoin(frozen, (frozen.plan_id == job.plan_id)
                   & (frozen.revision == job.payload["revision"].as_integer()))
        .outerjoin(result, published_result_binding())
        .where(job.research_id == research_id)
        .order_by(job.payload["created_at"].as_string(), job.id)
    ).all()


def _analysis_progress(record, sources, runs, records):
    """One visible entry per working method, following its actual frozen binding."""
    source = {(item.ref.kind, item.ref.id): item for item in sources}

    def activity(item):
        if item:
            return item.primary_activity_id or (
                item.activity_ids[0] if len(item.activity_ids) == 1 else None
            )
        return None

    jobs = {}
    by_method = {}
    for row in runs:
        jobs.setdefault((row.plan_id, row.revision), []).append(row)
        if row.method_id and row.method_version is not None:
            by_method.setdefault((row.method_id, row.method_version), []).append(row)
    working = {p["id"]: p for p in record.payload.get("plans", [])}
    plans = [item for item in sources if item.ref.kind == "plan"]
    specs = {item.ref.id: item for item in plans if item.details["plan_type"] == "numerical"}
    methods = [
        (
            p["id"],
            source["plan", p["id"]],
            specs.get(p.get("analysis_plan_id")),
            source.get(("preparation", p.get("preparation_job_id"))),
        )
        for p in working.values()
    ]
    methods.extend(
        (spec.ref.id, spec, spec, None)
        for spec in specs.values()
        if spec.details.get("workspace_plan_id") not in working
    )
    discussed = set()
    if any(j.result_id for j in runs):
        for entry in records:
            if record_reading(entry) != "current" or entry.judgment_kind not in {
                "observation",
                "interpretation",
            }:
                continue
            references = {(ref.kind, ref.id) for ref in entry.targets}
            discussed.update(identity for kind, identity in references if kind == "result")
            for binding in entry.bindings:
                result_id = binding.analysis_result
                plan_id = binding.analysis_plan
                spec = specs.get(plan_id)
                if (
                    result_id
                    and spec
                    and (
                        ("plan", plan_id) in references
                        or ("plan", spec.details.get("workspace_plan_id")) in references
                    )
                ):
                    discussed.add(result_id)
    entries = []
    for identity, method, spec, prep in methods:
        owner = method.details.get("analysis_id")
        working_method = identity in working
        target = (
            PathTarget(kind="plan", id=identity)
            if working_method and owner
            else (PathTarget(kind="analysis", id=owner) if owner else None)
        )
        status = "已保存方案"
        parent = (
            activity(method)
            or activity(spec)
            or activity(prep)
            or activity(source.get(("analysis", owner)))
        )
        if prep:
            status = {
                "ready": "样本已准备",
                "queued": "等待准备",
                "running": "正在准备样本",
                "failed": "准备失败",
                "interrupted": "准备中断",
                "stopped": "准备已停止",
            }.get(prep.status, status)
        if working_method:
            attempts = by_method.get((identity, method.details["version"]), [])
            # A directly bound numerical plan can also stand alone without a working snapshot.
            if not attempts and spec:
                attempts = [j for j in jobs.get((spec.ref.id, spec.details["revision"]), [])
                            if j.method_version is None]
        else:
            attempts = jobs.get((spec.ref.id, spec.details["revision"]), [])
        published = next(
            (
                j
                for j in reversed(attempts)
                if j.kind == "run" and j.result_id
            ),
            None,
        )
        if attempts:
            current = published or attempts[-1]
            parent = (
                activity(source.get(("result", current.result_id)))
                or activity(source.get(("job", current.id)))
                or parent
            )
            target = PathTarget(
                kind="job", id=current.id, result_id=published.result_id if published else None
            )
            if published:
                status = "结果已有解读" if published.result_id in discussed else "结果可读"
            else:
                status = {
                    "queued": "等待拟合" if current.kind == "run" else "等待准备",
                    "running": "正在拟合" if current.kind == "run" else "正在准备输入",
                    "ready": "输入已就绪",
                    "failed": "运行失败",
                    "stopped": "运行已停止",
                    "interrupted": "运行中断",
                    "succeeded": "运行已结束",
                }.get(current.status, status)
        count = sum(bool(j.kind == "run" and j.result_id)
                    for j in attempts)
        if count > 1:
            status = f"{count} 份结果 · 最近一份" + (
                "已有解读" if published.result_id in discussed else "可读"
            )
        entries.append(
            AnalysisProgress(
                id=identity, title=method.title, status=status, activity_id=parent, target=target
            )
        )
    return entries


def _question_findings(session, record, sources, items, files, entries):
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
            "job",
            "plan",
            "code",
            "report",
            "visualization",
            "material",
            "task",
            "preparation",
        }
    }
    for item in items:
        if item.target.result_id:
            originals["result", item.target.result_id, None] = FindingEvidence(
                title=item.title, kind="work", target=item.target
            )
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
            if obj.kind == "result" and obj.pointer:
                label = "拟合读数"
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
            link = original.model_copy(update={"target": target})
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


def activity_work(service, owner, research_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        entries = read_record_relations(session, record)
        runs = _method_runs(session, research_id)
        overview = _overview(
            session,
            record,
            limit=None,
            messages=(),
            include_operations=False,
            entries=entries,
            work_runs=runs,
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

        originals = {run.id: run for run in runs if run.kind == "run"}
        items = []
        for source in overview.sources:
            ids = (
                [source.primary_activity_id] if source.primary_activity_id else source.activity_ids
            )
            kind, identity = source.ref.kind, source.ref.id
            if kind == "code":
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
                    owners = ([task.primary_activity_id] if task and task.primary_activity_id
                              else task.activity_ids if task and task.activity_ids else ids)
                    items.append(
                        ActivityWorkItem(
                            title=product.label, activity_ids=owners, target=product.target
                        )
                    )
            elif kind == "result":
                run_id = source.details["job_id"]
                run = originals.get(run_id)
                if run is None or run.result_id != identity:
                    continue
                method_id = run.method_id
                if run and not ids:
                    # An explicit assignment on the result wins. Otherwise follow the
                    # original run and its frozen numerical/working plan, in that order.
                    for key in (("job", run.id), ("plan", run.plan_id), ("plan", method_id)):
                        origin = sources.get(key)
                        if origin and origin.activity_ids:
                            ids = ([origin.primary_activity_id] if origin.primary_activity_id
                                   else origin.activity_ids)
                            break
                items.append(
                    ActivityWorkItem(
                        title=(run.method_title if run else None) or source.title,
                        activity_ids=ids,
                        target=PathTarget(kind="job", id=run_id, result_id=identity),
                        method_id=method_id,
                        run_at=run.created_at if run else None,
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
        path, tables = _question_findings(session, record, sources, items, files, entries)
        items.extend(tables)
        titles = {}
        for finding in path.findings:
            if len(finding.activity_ids) == 1:
                titles.setdefault(finding.activity_ids[0], finding.title)
        return ActivityWorkCatalog(
            inquiry=inquiry_overview(session, record, files, entries=entries, methods=runs),
            research_path=path,
            activities=overview.activities,
            finding_titles=titles,
            items=items,
            analyses=_analysis_progress(record, overview.sources, runs, entries),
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
    from grammosaic.assistant.workflows.web_citations import visible_message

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
            s.EventRow.payload["data"]["evidence"],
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
                for key, value in zip(
                    ("evidence", "trial_focus", "operation_id"), extras[1:], strict=True
                )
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


def visible_discussion():
    task = s.TaskRow.payload
    withdrawn = task["withdrawn_from_generation"].as_integer()
    return (
        func.json_extract(task, "$.worker").is_(None),
        func.coalesce(task["withdrawn"].as_boolean(), False).is_(False),
        withdrawn.is_(None) | (s.EventRow.generation < withdrawn),
        _discussion_events(),
    )


def discussion_messages(session, research_id):
    return {
        str(row.id): row
        for row in session.execute(
            _message_projection()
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
        for source in overview.sources:
            kind = source.ref.kind
            if kind in {"task", "operation", "job", "revision"}:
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
                **source.model_dump(), excerpt=_excerpt(text or source.title, needle)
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
