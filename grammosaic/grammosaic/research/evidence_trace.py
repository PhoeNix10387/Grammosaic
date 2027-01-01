"""Read one original and its direct uses. No second evidence store or recursive payloads."""

import json
from collections import defaultdict
from contextlib import suppress
from itertools import chain
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import func, select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import code_basis, code_record_links, inquiry
from grammosaic.research.answer_readings import reading_headers, source_name, variable_label
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.judgment_state import ReviewCause
from grammosaic.research.knowledge.projections import projections
from grammosaic.research.objects import RecordTarget
from grammosaic.research.passages import returned_passages, split_span
from grammosaic.research.report_evidence import (
    cited_passages,
    published_link_labels,
    visible_report,
)
from grammosaic.research.source_excerpts import (
    SourceExcerpt,
    selected_excerpt,
    selected_source_object,
    source_text_span,
)
from grammosaic.research.source_locations import SourceReference, located_source
from grammosaic.research.table_locations import unique_column
from grammosaic.storage import workspace as db


class EvidenceLink(Model):
    role: Literal[
        "available", "declared", "bound", "cited", "discusses", "unknown",
        "support", "limit", "challenge",
    ]
    question_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    decision_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    source: RecordTarget | None = Field(default=None, exclude_if=lambda v: v is None)
    label: str
    target: RecordTarget | None = None
    detail: str | None = None


class MemberPage(Model):
    offset: int
    total: int
    next_offset: int | None = None


class EvidenceTrace(Model):
    target: RecordTarget
    title: str
    excerpt: SourceExcerpt | None = Field(default=None, exclude_if=lambda value: value is None)
    publication: SourceReference | None = Field(default=None, exclude_if=lambda v: v is None)
    original: dict[str, JsonValue] = Field(default_factory=dict)
    inputs: list[EvidenceLink] = Field(default_factory=list)
    uses: list[EvidenceLink] = Field(default_factory=list)
    corrections: list[ReviewCause] = Field(default_factory=list, exclude_if=lambda v: not v)
    member_page: MemberPage | None = Field(default=None, exclude_if=lambda v: v is None)


def _code(run, name=None, **kwargs):
    return RecordTarget(kind="code", id=run, artifact_name=name, **kwargs)


def _projection_link(target, copied, label):
    return EvidenceLink(
        role="bound" if copied else "unknown",
        target=target,
        label=label,
        detail="按原表行列保留" if copied else "可追溯到原件，需核对是否沿用原值。",
    )


def _measurement(ref):
    return RecordTarget(kind="measurement", id=ref["id"], version=ref["digest"])


def _mount(run_id, item, rows=None):
    info = item
    if (
        item["kind"] == "knowledge" and item.get("edition_id")
        and not item.get("edition_input") and not item.get("borrowed")
    ):
        return RecordTarget(kind="knowledge", id=item["edition_id"], row_indices=rows)
    if item["kind"] == "upload" and item.get("upload_id"):
        return RecordTarget(
            kind="upload", id=item["upload_id"], version=item["upload_sha256"], row_indices=rows
        )
    if item["kind"] == "common_sample":
        return RecordTarget(
            kind="common_sample",
            id=info["sample_ref"],
            sample_reading=info.get("sample_reading") or SampleReading(weighting=info["weighting"]),
        )
    if item["kind"] == "artifact":
        selection = info.get("source_selection") or {}
        if mapped := selection.get("row_indices"):
            rows = [mapped[i] for i in rows] if rows else mapped
        return _code(
            info["run_id"],
            info["artifact_name"],
            row_indices=rows,
            pointer=selection.get("pointer") or None,
        )
    if item["kind"] == "chart_members":
        return _code(info["run_id"], info["view"], selection_ids=info["selections"])
    return RecordTarget(kind="input", id=run_id, artifact_name=item["name"])


def _code_inputs(run):
    for ref in run.get("source_refs") or ():
        for loc in ref.get("locations") or ():
            try:
                source = RecordTarget.model_validate(loc)
            except ValueError:
                continue
            yield _code(run["id"]), source, "available", ref.get("name") or "输入值", "输入值", None
    for item in run.get("resolved_files") or ():
        label = item.get("upload_name") or item["name"]
        yield _code(run["id"]), _mount(run["id"], item), "available", label, None, None
    for product, origin, label, key, use in _declared_inputs(run):
        yield product, origin, "declared", label, use["output"], key


def _declared_inputs(run):
    for item, use in code_basis.bound_inputs(run):
        product = (
            _code(run["id"], pointer="/stdout")
            if use["output"] == "stdout"
            else _code(run["id"], use["output"])
        )
        origin = _mount(run["id"], item, use.get("row_indices"))
        column = use.get("source_rows_column")
        key = (run["id"], use["output"], item["name"], column) if column else None
        label = item.get("upload_name") or item["name"]
        yield product, origin, label, key, {**use, "knowledge_use": item.get("knowledge_use")}


def declared_products(session, research_id):
    """Materialized code links only, with no artifact or workspace file reads."""
    runs = db.CodeRunRow
    query = select(
        runs.id,
        runs.payload["status"].as_string().label("status"),
        runs.payload["science_choices"]["calculation_inputs"].label("calculation_inputs"),
        code_basis.array_fields(runs, "artifacts", {"name":"name"}),
        runs.payload["assessment"]["unit"].as_string().label("assessment"),
        code_basis.mount_fields(runs),
    ).where(runs.research_id == research_id, runs.payload["status"].as_string() == "succeeded")
    for row in session.execute(query).mappings():
        run = {**row, "science_choices": {"calculation_inputs": row["calculation_inputs"]}}
        for product, source, _, key, use in _declared_inputs(run):
            yield product, source, key, use.get("rowwise"), use["knowledge_use"]


def _comparisons(ctx, comparisons, requested=None):
    """Group by original column and comparison role. Never group by numerical equality."""
    from grammosaic.research.code import artifact_rows

    for comparison in comparisons:
        if source := comparison.get("member_source"):
            target = _code(source["run_id"], source["artifact_name"])
            if not requested or target.overlaps(requested):
                yield EvidenceLink(
                    role="cited", label="逐项贡献原表", target=target, detail=source["unit"]
                )
        for key, title in (("focal", "本组"), ("reference", "参照")):
            group = comparison.get(key)
            if not group:
                continue
            for role, label in (("numerator", "分子"), ("denominator", "分母")):
                raw = group[role]
                sources = defaultdict(list)
                for cell in raw if isinstance(raw, list) else [raw]:
                    run, file = cell["run_id"], cell["artifact_name"]
                    if requested and not _code(run, file).overlaps(requested):
                        continue
                    if "where" in cell:
                        table = artifact_rows(*ctx, run, file, None)
                        for i, row in zip(table.row_indices, table.rows, strict=True):
                            if all(
                                row[table.columns.index(c["column"])] == c["value"]
                                for c in cell["where"]
                            ):
                                sources[run, file, None].append(i)
                    else:
                        sources[run, file, cell["column"]].append(cell["row_index"])
                for (run, file, column), rows in sources.items():
                    total = group.get(role + "_weight", group.get(role + "_count"))
                    yield EvidenceLink(
                        role="bound",
                        label=f"{title}「{group['label']}」的{label} {total}",
                        target=_code(run, file, row_indices=rows, column=column),
                        detail=comparison.get("weighting") or comparison["scope"],
                    )


def _chart_inputs(ctx, trace):
    target = trace.target
    from grammosaic.research.code_views import read_view, read_visual_selection

    if target.selection_ids:
        selection = read_visual_selection(
            *ctx, target.id, target.artifact_name, target.selection_ids
        )
        trace.original["marks"] = [mark.label for mark in selection.items]
        if focus := target.member_focus:
            selection.verify_focus(focus)
            if focus.row_indices:
                yield EvidenceLink(
                    role="bound",
                    label=focus.role_label(),
                    target=focus.target(focus.row_indices),
                )
            if focus.reference_rows:
                yield EvidenceLink(
                    role="bound", label="本次比较的分母",
                    target=focus.target(focus.reference_rows),
                )
        for mark in selection.items:
            for source in mark.sources:
                ref = source.reference
                role = {"numerator": "分子", "denominator": "完整分母", "excluded": "排除记录"}.get(
                    source.member_role, "原表"
                )
                if target.member_focus:
                    role = "原图的" + role
                yield EvidenceLink(
                    role="bound",
                    label=f"{mark.label} 的{role}" if len(selection.items) > 1 else role,
                    target=ref.target(),
                    # A plotted language may be backed by many contexts or examples.
                    # Its unit says nothing about the unit of an unlabelled source row.
                    detail=source.member_group or source.member_unit,
                )
            for link in mark.linked_rows:
                if not link.row_indices:
                    continue
                yield EvidenceLink(
                    role="bound",
                    label=(
                        f"{mark.label} 的计算原记录" if len(selection.items) > 1 else "计算原记录"
                    ),
                    target=link.target(link.row_indices),
                    detail=f"按 {link.source_rows_column} 对应到原表，未指定样本角色。",
                )
    else:
        view = read_view(*ctx, target.id, target.artifact_name)
        source = view.chart.source
        yield EvidenceLink(
            role="bound",
            label="绘图原表",
            target=_code(source.run_id or target.id, source.artifact_name),
        )
        # Captions concern the entire figure, never a single bar.
        yield from _comparisons(
            ctx, [c.model_dump(mode="json") for c in view.resolved_key_comparisons]
        )


def _cited(session, rid, replaced, *, reading_task=None):
    """Rely on selections sealed when writing. No model requests or entire reports."""
    note = db.StudyKnowledgeRow
    note_titles = {}
    for row in session.execute(
        select(
            note.id, note.title, note.payload["sources"], note.payload["criterion_id"].as_string(),
            note.payload["table_origin"], note.revision,
        ).where(note.research_id == rid)
    ):
        edition = RecordTarget(kind="knowledge", id=row[0])
        label = f"{row[1]}（第 {row[5]} 版）"
        if reading_task:
            note_titles[edition.id] = label
        for anchor in row[2] or ():
            if anchor.get("target"):
                if anchor["target"] == row[4] and row[4]["kind"] in {"upload", "code", "knowledge"}:
                    continue  # A coding projection has exact row and column links below.
                yield edition, RecordTarget.model_validate(anchor["target"]), "cited", label
        if row[3]:
            yield edition, RecordTarget(kind="knowledge", id=row[3]), "declared", label
    memory = db.MemoryRow
    for row in session.execute(
        select(
            memory.id,
            memory.payload["title"].as_string(),
            memory.payload["cited_locations"],
            memory.payload["related_record_ids"],
            memory.payload["targets"],
            memory.payload["challenges_record_ids"],
        ).where(memory.research_id == rid)
    ):
        record = RecordTarget(kind="record", id=row[0])
        if row[0] in replaced:
            continue  # Past editions remain readable from their own immutable address.
        for source in row[2] or []:
            if source["kind"] == "record" and source["id"] in (row[5] or ()):
                continue
            yield record, RecordTarget.model_validate(source), "cited", row[1] or "研究判断"
        for other in row[5] or ():
            if other not in replaced:
                yield RecordTarget(kind="record", id=other), record, "challenge", row[1] or "异议"
        for other in row[3] or []:
            role = "discusses" if row[0].startswith("operation:") else "cited"
            yield record, RecordTarget(kind="record", id=other), role, row[1] or "相关判断"
        for subject in row[4] or []:
            if subject.get("kind") in {"code", "common_sample", "task", "report"}:
                yield (
                    record,
                    RecordTarget.model_validate(subject),
                    "discusses",
                    row[1] or "研究记录",
                )
    from grammosaic.research.user_messages import request_event_id

    tasks = db.TaskRow
    directory = None
    for identity, locations, text, inline, event in session.execute(
        select(
            tasks.id,
            tasks.payload["citation_locations"],
            tasks.payload["result"]["text"].as_string(),
            tasks.payload["result"]["inline_links"],
            request_event_id(),
        ).where(
            tasks.research_id == rid,
            func.coalesce(tasks.payload["withdrawn"].as_boolean(), False).is_(False),
        )
    ):
        if event:
            yield (
                RecordTarget(kind="task", id=identity),
                RecordTarget(kind="message", id=str(event)),
                "discusses",
                "研究者的原话",
            )
        # An answer's reader needs distinct captions for the passages it cites.
        # Reverse navigation only needs the saved addresses, without parsing other answers.
        answer = "" if identity == reading_task else "助手答复"
        captions = {}
        if identity == reading_task and text and inline:
            from grammosaic.platform.prose import reply_citations

            captions = dict(reply_citations(text))
        if text and "/files/" in text:
            from grammosaic.research.delivery import research_deliveries

            if directory is None:
                directory = research_deliveries(session, session.get(db.ResearchRecord, rid))
            for item in directory.reply_links(text).values():
                yield (
                    RecordTarget(kind="task", id=identity),
                    _code(item.id, item.artifact_name),
                    "cited",
                    answer,
                )
        for href, target in (inline or {}).items():
            if target.get("location"):
                yield (
                    RecordTarget(kind="task", id=identity),
                    RecordTarget.model_validate(target["location"]),
                    "cited",
                    captions.get(href) or answer,
                )
        for reference, targets in (locations or {}).items():
            for source in targets:
                original = RecordTarget.model_validate(source)
                if reference.startswith(f"task:{identity}:claim:"):
                    yield (
                        RecordTarget(kind="record", id=reference),
                        original,
                        "cited",
                        "判断所依据的研究笔记",
                    )
                title = answer
                if (
                    identity == reading_task and original.kind == "knowledge"
                    and not original.row_indices and not original.column
                ):
                    title = note_titles.get(original.id, answer)
                yield RecordTarget(kind="task", id=identity), original, "cited", title
    for identity, title, _, _, sources in cited_passages(session, rid):
        product = RecordTarget(kind="report", id=identity)
        for source in sources:
            yield product, source, "cited", title
    for item in inquiry.current_items(session, rid):
        yield from _inquiry_links(item)


def _inquiry_links(item):
    subject = RecordTarget(kind="inquiry", id=item.id, version=str(item.version))
    if item.origin.message_event_id:
        yield (
            subject,
            RecordTarget(kind="message", id=str(item.origin.message_event_id)),
            "discusses",
            "研究原话",
        )
    if item.content.kind == "question":
        # An original can be cited directly and through its analysis. Keep
        # distinct explanations, but show the same link only once in the trace.
        seen = set()
        for target, purpose in chain(
            ((use.target, use.purpose) for use in item.content.evidence_uses or ()),
            ((use.table.target(), use.purpose) for use in item.content.uses if use.table),
        ):
            key = target.location_key(), purpose
            if key not in seen:
                seen.add(key)
                yield subject, target, "discusses", purpose
    elif item.content.kind == "comparison":
        comparison = item.content
        question = RecordTarget(
            kind="inquiry", id=comparison.question_id, version=str(item.compared_question_version)
        )
        yield subject, question, "discusses", comparison.reason
        if comparison.record_id:
            record = RecordTarget(kind="record", id=comparison.record_id)
            yield subject, record, "discusses", "待核对的判断"
        for source, label in comparison.sources():
            target = RecordTarget.model_validate(source.model_dump())
            yield subject, target, "discusses", label
    else:
        for reading in item.content.readings:
            yield (
                subject,
                _measurement(reading.measurement.model_dump()),
                "discusses",
                reading.rationale,
            )


def _question_inputs(ctx, links):
    """Resolve each distinct definition from the adopted content of this edition."""
    from grammosaic.research.material_versions import store_for

    service, owner, rid = ctx
    seen = set()
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        store = store_for(session)
        for use in sorted(links, key=lambda item: item.role != "adopted"):
            try:
                ref = store.adoption_content(rid, use.adoption).measurement
            except (KeyError, ValueError):
                # Keep the versioned link visible. Never substitute today's material.
                continue
            if (ref.id, ref.digest) in seen:
                continue
            seen.add((ref.id, ref.digest))
            yield EvidenceLink(
                role="declared" if use.role == "adopted" else "discusses",
                label=ref.id,
                target=_measurement(ref.model_dump()),
            )


def _append(links, link):
    if link not in links:
        links.append(link)


def _identify_citations(session, rid, links, titles):
    """Use the saved description only where a reply supplies no prose caption."""
    unnamed = [link for link in links if not link.detail]
    headers = reading_headers(session, rid, {
        t.id for link in unnamed if (t := link.target)
        and t.kind in {"observation", "measurement"} and t.pointer and not t.version
    })
    for link in unnamed:
        t = link.target
        if t.kind == "code" and t.pointer == "/stdout" and (title := titles.get((t.id, None))):
            link.detail = f"脚本输出　{title}"
        elif t.id in headers and t.pointer and not t.version:
            # A stale pointer may not be named from a neighboring item.
            with suppress(KeyError, TypeError, ValueError, IndexError):
                link.detail = _reading_caption(headers[t.id], t)


def _identify_replies(session, rid, links):
    """Name each cited answer by the actual question, including background continuations."""
    from sqlalchemy.orm import aliased

    from grammosaic.research.user_messages import USER_INPUT_SOURCES, request_event_id

    replies = {
        link.target.id: link for link in links
        if link.role == "cited" and link.target and link.target.kind == "task"
    }
    if not replies:
        return
    original = aliased(db.TaskRow)
    event = db.EventRow
    for answer, question in session.execute(
        select(db.TaskRow.id, func.substr(event.payload["data"]["text"].as_string(), 1, 97))
        .join(event, event.id == request_event_id())
        .join(original, original.id == event.task_id)
        .where(
            db.TaskRow.research_id == rid,
            db.TaskRow.id.in_(replies),
            original.research_id == rid,
            func.coalesce(original.payload["withdrawn"].as_boolean(), False).is_(False),
            event.payload["kind"].as_string() == "message",
            event.payload["data"]["source"].as_string().in_(USER_INPUT_SOURCES),
            event.payload["data"]["role"].as_string() == "user",
        )
    ):
        if question:
            excerpt = " ".join(question.split())
            replies[answer].detail = excerpt[:64].rstrip() + ("…" if len(excerpt) > 64 else "")


def bound_results(session, ctx, t, replaced):
    """Other materialized scientific links, independent of discussion and file availability."""
    rid = ctx[2]
    if t.kind == "measurement" and t.version:
        for ref, columns in session.execute(
            select(db.CommonSampleRow.ref, db.CommonSampleRow.basis["columns"]).where(
                db.CommonSampleRow.research_id == rid
            )
        ):
            for col in columns.values():
                if col.get("definition") == {"id": t.id, "digest": t.version}:
                    yield EvidenceLink(
                        role="bound", label=col["name"],
                        target=RecordTarget(kind="common_sample", id=ref),
                    )
    if t.kind == "code" and not t.selection_ids and not t.pointer:
        for identity, title, comparisons in session.execute(
            select(
                db.MemoryRow.id,
                db.MemoryRow.payload["title"].as_string(),
                db.MemoryRow.payload["key_comparisons"],
            ).where(db.MemoryRow.research_id == rid)
        ):
            if identity in replaced:
                continue
            for index, comparison in enumerate(comparisons or []):
                product = RecordTarget(
                    kind="record", id=identity, pointer=f"/key_comparisons/{index}"
                )
                for link in _comparisons(ctx, [comparison], t):
                    if link.target.evidence_for(t):
                        yield EvidenceLink(
                            role="bound", label=link.label, detail=title, target=product
                        )


def replaced_entries(session, rid):
    return set(session.scalars(
        select(db.MemoryRow.payload["supersedes"].as_string()).where(
            db.MemoryRow.research_id == rid,
            db.MemoryRow.payload["supersedes"].as_string().is_not(None),
        )
    ))


def _argument_links(entry, requested=None):
    """Read only live positions. A reverse link names the exact claim and question."""
    for use in entry.question_uses:
        if use.status == "history":
            continue
        for item in use.evidence_roles:
            if requested is not None and not item.source.evidence_for(requested):
                continue
            label = use.question
            target = item.source
            if requested is not None:
                target = RecordTarget(kind="record", id=entry.id)
                label = "　".join(filter(None, [label, entry.title or entry.summary]))
            yield EvidenceLink(
                target=target, role=item.role, question_id=use.question_id,
                decision_id=item.decision_id, source=item.source,
                label=label or "本题判断", detail=item.reason,
            )


def _argument_uses(session, rid, target):
    """Skip the full projection when the original was never assigned a local role."""
    from grammosaic.research.records import read_records

    row = db.JudgmentChangeRow
    roles = func.json_each(row.payload, "$.decision.evidence_roles").table_valued("value")
    match = select(roles.c.value).where(
        func.json_extract(roles.c.value, "$.source.kind") == target.kind,
        func.json_extract(roles.c.value, "$.source.id") == target.id,
    ).correlate(row).exists()
    if session.scalar(select(row.id).where(row.research_id == rid, match).limit(1)):
        for entry in read_records(session, session.get(db.ResearchRecord, rid)):
            yield from _argument_links(entry, target)


def _trace_links(ctx, trace, *, member_offset=0):
    from grammosaic.research.judgment_evolution import correction_cause, correction_scopes

    service, owner, rid = ctx
    t = trace.target
    unlocated_rows = False
    page_size = 20
    member_total = 0
    has_members = False
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        if t.kind in {"upload", "code", "common_sample", "measurement", "input","knowledge"}:
            for change, areas in correction_scopes(session, rid):
                if cause := correction_cause(change, areas, [t]):
                    trace.corrections.append(cause)
        replaced = replaced_entries(session, rid)
        reading_task = t.id if t.kind == "task" else None
        answer_inputs = {}
        report_label = published_link_labels(session, rid, t.id) if t.kind == "report" else None
        relations = _cited(session, rid, replaced, reading_task=reading_task)
        for product, source, role, label in relations:
            if (
                t.overlaps(product)
                and t.kind != "knowledge"
                and not (t.kind == "record" and t.pointer)
            ):
                if reading_task and role == "cited":
                    # Prose and findings often cite the very same location. The prose still
                    # contains all links; list each distinct version, row or selection once.
                    key = source.location_key()
                    if existing := answer_inputs.get(key):
                        existing.detail = existing.detail or label or None
                        continue
                    link = EvidenceLink(
                        target=source, role=role, label="助手答复", detail=label or None
                    )
                    answer_inputs[key] = link
                elif report_label and role == "cited":
                    link = EvidenceLink(
                        target=source, role=role, label=label,
                        detail=report_label(source).removeprefix("查看").strip(),
                    )
                else:
                    link = EvidenceLink(target=source, role=role, label=label)
                _append(trace.inputs, link)
            if source.evidence_for(t):
                _append(trace.uses, EvidenceLink(target=product, role=role, label=label))
        _identify_replies(session, rid, trace.uses)
        for link in _argument_uses(session, rid, t):
            _append(trace.uses, link)
        if t.kind in {"upload", "code", "knowledge"}:
            for link in projections(session, rid, source=t):
                for projected, copied in link.locations(t):
                    _append(trace.uses, _projection_link(projected, copied, link.title))
        for result in bound_results(session, ctx, t, replaced):
            _append(trace.uses, result)
        runs = db.CodeRunRow
        projection = [
            runs.id,
            runs.payload["title"].as_string().label("title"),
            code_basis.array_fields(
                runs, "source_refs", {"name": "name", "locations": "locations"}
            ),
        ]
        if t.kind in {"code", "common_sample", "input", "upload","knowledge"}:
            projection.extend(
                (
                    runs.payload["status"].as_string().label("status"),
                    code_basis.array_fields(
                        runs,
                        "artifacts",
                        {"name": "name", "title": "view.title"},
                    ),
                    runs.payload["science_choices"]["calculation_inputs"].label(
                        "calculation_inputs"
                    ),
                    code_basis.mount_fields(runs),
                    runs.payload["assessment"]["unit"].as_string().label("assessment"),
                )
            )
        query = select(*projection).where(runs.research_id == rid)
        titles = {}
        members = code_record_links.MountedMembers(session, rid)
        for row in session.execute(query).mappings():
            run = {**row, "science_choices": {"calculation_inputs": row.get("calculation_inputs")}}
            if reading_task:
                titles[run["id"], None] = run["title"]
            if t.kind == "code":
                for item in run["artifacts"] or ():
                    if item.get("title"):
                        titles[run["id"], item["name"]] = item["title"]
            for product, source, role, name, detail, key in _code_inputs(run):
                positions = code_record_links.member_positions(session, product, source, key, t)
                if positions is not None:
                    has_members = True
                    first = max(0, member_offset - member_total)
                    stop = max(0, member_offset + page_size - member_total)
                    member_total += len(positions)
                    # Keep the actual estimate and denominator visible on every page.
                    _append(trace.inputs, EvidenceLink(
                        role="declared", label=name, target=source,
                        detail=f"挂载时的范围和权重，所选输出行对应 {len(positions)} 条成员。",
                    ))
                    for i in positions[first:stop]:
                        _append(trace.inputs, EvidenceLink(
                            role="declared", label=name,
                            target=members.target(source, i),
                            detail=f"挂载成员第 {i + 1} 条，按该输入的权重口径查看。",
                        ))
                    continue
                addressed = code_record_links.at_selection(
                    session, product, source, key, t, members
                )
                if addressed is None:
                    continue
                product, source = addressed
                if t.kind == "code" and t.id == run["id"] and product.overlaps(t):
                    if role == "declared" and t.row_indices and not product.row_indices:
                        unlocated_rows = True
                    _append(
                        trace.inputs,
                        EvidenceLink(role=role, target=source, label=name, detail=detail),
                    )
                if source.evidence_for(t):
                    _append(
                        trace.uses,
                        EvidenceLink(
                            role=role, target=product, label=run["title"] or name, detail=detail
                        ),
                    )
                elif role in {"declared", "available"} and source.overlaps(t):
                    possible = role == "available"
                    _append(
                        trace.uses,
                        EvidenceLink(
                            role="available" if possible else "unknown",
                            target=product,
                            label=run["title"] or name,
                            detail=(
                                "这次运行可以读取这份资料，未确认所选内容是否参与计算。"
                                if possible
                                else "作者注明使用了这份资料，无法确认所选部分是否参与计算。"
                            ),
                        ),
                    )
        if answer_inputs:
            _identify_citations(session, rid, answer_inputs.values(), titles)
        for chart, certain in code_record_links.referencing_marks(session, rid, t):
            _append(
                trace.uses, EvidenceLink(
                    role="bound" if certain else "unknown", target=chart,
                    label=titles.get((chart.id, chart.artifact_name), "图表"),
                    detail=None if certain else "已定位成员记录，尚未核实所选列的使用情况。",
                ),
            )
    if has_members:
        end = member_offset + page_size
        trace.member_page = MemberPage(
            offset=member_offset, total=member_total,
            next_offset=end if end < member_total else None,
        )
    if t.kind == "code":
        if not any(link.role in {"declared", "bound"} for link in trace.inputs):
            trace.inputs.append(
                EvidenceLink(role="unknown", label="这次运行没有记录哪些输入实际参与了这项计算。")
            )
        elif unlocated_rows:
            trace.inputs.append(
                EvidenceLink(
                    role="unknown", label="部分输入只对应整张输出表，无法确认所选行用到了哪些记录。"
                )
            )


def _trace_code(ctx, trace):
    from grammosaic.research.code import calculation_input, read_run_fields, read_table_selection

    t = trace.target
    run = read_run_fields(
        *ctx,
        t.id,
        "title",
        "artifacts",
        "project",
        "science_choices",
        "status",
        *(["stdout"] if t.pointer == "/stdout" and not t.artifact_name else []),
        include_stdout_flag=not t.pointer and not t.artifact_name,
    )
    trace.title = run["title"] or "代码运行"
    trace.original = {
        "choices": {
            key: value
            for key, value in (run["science_choices"] or {}).items()
            if key != "calculation_inputs"
        }
    }
    if run["status"] != "succeeded":
        trace.original["run_status"] = run["status"]
    if command := run["project"]:
        trace.original["project"] = {
            key: command[key] for key in ("project_id", "revision")
        }
    if t.pointer == "/stdout" and not t.artifact_name:
        trace.original["text"] = run["stdout"]
    elif run["status"] == "succeeded" and run.get("has_stdout"):
        trace.original["has_stdout"] = True
    if not t.artifact_name:
        return
    file = next((f for f in run["artifacts"] if f["name"] == t.artifact_name), None)
    if file is None:
        raise NotFoundError("这次运行没有指定的产物。")
    trace.original["sha256"] = file["sha256"]
    trace.title = file["name"]
    if t.pointer:
        from grammosaic.research.code_results import at_pointer, read_results

        data, _ = calculation_input(*ctx, t.id, t.artifact_name)
        try:
            raw = at_pointer(json.loads(data), t.pointer)
        except (ValueError, RecursionError) as error:
            raise InvalidInputError("无法解析所指的 JSON 原件。") from error
        trace.original["value"] = raw
        if (
            file.get("science")
            and isinstance(raw, dict)
            and raw.get("key")
            and (t.pointer.startswith("/items/") and t.pointer.count("/") == 2)
        ):
            reading = read_results(*ctx, t.id, t.artifact_name, [raw["key"]])
            trace.original["scientific_result"] = reading.model_dump(mode="json")
            for item in reading.items:
                trace.title = item.label
                for part in [
                    item.source,
                    *item.relations,
                    *(d.source for d in item.diagnostics if d.source),
                ]:
                    trace.inputs.append(
                        EvidenceLink(
                            role="bound" if part == item.source else "declared",
                            target=_code(
                                part.run_id,
                                part.artifact_name,
                                row_indices=part.row_indices,
                                pointer=part.pointer or None,
                            ),
                            label=part.label or part.role,
                        )
                    )
        return
    if file.get("view"):
        trace.title = file["view"]["title"]
        trace.inputs.extend(_chart_inputs(ctx, trace))
        return
    data, _ = calculation_input(*ctx, t.id, t.artifact_name)
    if t.selection_ids:
        raise InvalidInputError("这份文件没有可定位的图元。")
    elif t.row_indices:
        table = read_table_selection(t.artifact_name, t.row_indices, data=data)
        if t.column:
            if not unique_column(table.columns, t.column):
                raise InvalidInputError("原表中没有唯一对应的列。")
            column = table.columns.index(t.column)
            if any(len(row) <= column for row in table.rows):
                raise InvalidInputError("所选记录中缺少这一个数据格。")
        trace.original["table"] = table.model_dump(mode="json")


def _trace_sample(ctx, trace):
    from grammosaic.research.common_samples import member_sources, read_sample_location

    t = trace.target
    value = read_sample_location(*ctx, t.id, t.sample_reading)
    trace.title = "精确匹配的共同样本" if value["match_filter"] else "共同样本"
    trace.original = {
        k: value[k]
        for k in (
            "count",
            "unit",
            "language_count",
            "society_count",
            "total_weight",
            "weighting",
            "selected_cell",
            "estimate",
            "members",
            "match_filter",
            "read_assets_id",
        )
        if k in value
    }
    if not (value.get("match_filter") or value.get("estimate") or value.get("diagnosis")):
        stages = (value.get("formation") or {}).get("stages", ())
        joint = next((s for s in stages if s["stage"] == "joint_usable"), None)
        if joint and joint.get("language_object_levels"):
            trace.original["language_object_levels"] = joint["language_object_levels"]
    if value.get("estimate"):
        trace.title = t.sample_reading.title(exact=bool(value["match_filter"]))
        trace.original["column_names"] = {
            key: column["name"] for key, column in value["columns"].items()
        }
    if value.get("diagnosis"):
        trace.title = t.sample_reading.title(exact=bool(value["match_filter"]))
        trace.original["diagnosis"] = value["diagnosis"]
    if cell := value.get("selected_cell"):
        trace.original["cell_labels"] = [cell["row_label"], cell["column_label"]]
    if value.get("members"):
        trace.original["source_records"] = member_sources(*ctx, t.id, value["members"][0])
        trace.original["column_names"] = {
            key: column["name"] for key, column in value["columns"].items()
        }
    for column in value["columns"].values():
        if ref := column.get("definition"):
            trace.inputs.append(
                EvidenceLink(role="bound", label=column["name"], target=_measurement(ref))
            )


def _trace_frozen_record(ctx, trace):
    from grammosaic.data.exploration.formation import source_record_id
    from grammosaic.research.common_samples import materialize
    from grammosaic.research.observation_scope import records_for_object, scope_evidence

    service, _, study = ctx
    target = trace.target
    ref = target.source_record
    sample = materialize(*ctx, target.id, include_members=False)
    column = sample["columns"].get(ref.column_id)
    if not column or not sample.get("formation"):
        raise NotFoundError("这个样本没有保存所选列的来源记录。")
    identity = source_record_id(ref.column_id, ref.object_key, ref.ordinal, ref.observation_id)
    matches = [
        row for row in records_for_object(service, study, sample, ref.column_id, ref.object_key)
        if row["id"] == identity
    ]
    if not matches:
        raise NotFoundError("所选原始观察不在这份样本的来源记录中。")
    if len(matches) != 1:
        raise ConflictError("这处引用对应多条原始观察，无法确定所选记录。")
    row = matches[0]
    details = scope_evidence(
        service.exploration_assets().root, sample, [(ref.column_id, row)]
    )
    raw_code = row.get("raw_code")
    observation = details["observations"][0]
    observation.update(raw_code=raw_code, ordinal=ref.ordinal)
    if raw_code is not None:
        label = column.get("categories", {}).get(str(raw_code))
        if label and label != str(raw_code):
            observation["category_label"] = label
    trace.original = {"value": dict(details, object_key=ref.object_key, label=row["label"])}
    trace.title = f'{row["label"]}　{column["name"]}'
    trace.inputs.append(EvidenceLink(
        role="bound", label="形成样本时的来源记录",
        target=RecordTarget(kind="common_sample", id=target.id),
        detail="来源行可能未纳入最终样本。",
    ))
    if definition := column.get("definition"):
        trace.inputs.append(
            EvidenceLink(role="bound", label=column["name"], target=_measurement(definition))
        )


def _member_list_title(saved, pointer):
    """Label the saved page without rereading or expanding the list."""
    value = saved["data"]["value"]
    generated = saved["tool"] == "exploration.lists.save"
    summary = value if generated else value.get("summary")
    title = (
        f'{summary["title"]}（第 {summary["edition"]} 版）'
        if summary else "名单目录"
    )
    if generated:
        return title + "　保存摘要"
    args = saved.get("input") or {}
    view = args.get("view", "members") if summary else "lists"
    label = {"members": "成员", "removed": "移除", "added": "新增", "lists": ""}[view]
    offset, count, total = args.get("offset", 0), len(value[view]), value["total"]
    section = pointer.removeprefix("/data/value/").split("/")
    if section[0] == view and len(section) > 1 and section[1].isdigit():
        return f"{title}　{label}第 {offset + int(section[1]) + 1} 项"
    if section[0] in {"rule_columns", "summary", "total", "next_offset"}:
        return title + "　名单信息"
    if not total:
        return f"{title}　{label}共 0 项"
    if not count:
        return f"{title}　{label}共 {total} 项，这页无记录"
    if count == total:
        return f"{title}　{label}共 {total} 项"
    page = str(offset + 1) if count == 1 else f"{offset + 1}–{offset + count}"
    return f"{title}　{label}第 {page} 项，共 {total} 项"


def _uploaded_pdf_page(value, pointer):
    """Link only the exact text selection to the physical page on its saved upload."""
    from grammosaic.research.evidence_readings import selected_upload_hit

    file = value.get("file") or {}
    source = value.get("source") or {}
    if (
        value.get("format") != "pdf" or not file.get("filename")
        or not file.get("id") or file["id"] != source.get("upload_id")
        or not file.get("sha256") or file["sha256"] != source.get("sha256")
    ):
        return None
    base, _ = split_span(pointer)
    if hit := selected_upload_hit(value, base):
        page = hit["page"]
    elif value.get("view") in {None, "passage"} and base in {
        "/data", "/data/value", "/data/value/text",
        "/data/value/passage", "/data/value/passage/text",
    }:
        page = value.get("page")
        if source.get("page_start") != page or source.get("page_end") != page:
            return None
        if value.get("view") == "passage" and (value.get("passage") or {}).get("page") != page:
            return None
    else:
        return None
    total = value.get("page_count")
    if type(page) is not int or type(total) is not int or not 1 <= page <= total:
        return None
    return {
        "source": {"kind": "upload", "id": file["id"]},
        "version": file["sha256"], "title": file["filename"], "page": page, "total_pages": total,
    }


def _reading_caption(saved, target):
    from grammosaic.research.evidence_readings import resolve

    pointer = target.pointer
    selected = resolve({target.id: saved}, target.id + "#" + pointer)
    if saved["tool"] in {"variables.source", "variables.read"}:
        if target.kind == "measurement" and isinstance(selected, dict) and selected.get("id"):
            name = selected.get("name") or selected.get("variable")
            return "　".join(filter(None, (variable_label(selected["id"]), name)))
        return None
    if target.kind != "observation":
        return None
    value = saved["data"]["value"]
    if scope := _empty_lookup_scope(saved, pointer, value, caption=True):
        return scope
    if value["kind"] == "observation" and pointer in {
        "/data", "/data/value", "/data/value/observation",
    }:
        row = value["observation"]
        if row["id"] and row["name"] and row["variable"] and row["source"]:
            return row["name"] + "　" + variable_label(row["source"] + ":" + row["variable"])
    if obj := selected_source_object(saved, pointer, selected):
        if measurement := obj.get("measurement_id"):
            name = obj["name"] + "　" + variable_label(measurement)
            item = value["items"][int(pointer.split("/")[4])]
            if len(item["observations"]) > 1:
                if selected.get("ordinal") is not None:
                    return f"{name}　原表第 {selected['ordinal']} 行"
                if selected.get("observation_id"):
                    return name + "　" + selected["observation_id"]
            return name
        if isinstance(selected, dict) and selected.get("measurement_id"):
            return obj["name"] + "　" + variable_label(selected["measurement_id"])
    return None


def _empty_lookup_scope(saved, pointer, value, *, caption=False):
    """Describe a completed, bounded lookup, never a page gap or a negative observation."""
    if (
        saved.get("status") != "ok" or pointer not in {"/data", "/data/value", "/data/value/items"}
        or not isinstance(value, dict) or value.get("offset") != 0
        or value.get("next_offset") is not None
    ):
        return None
    items = value.get("items")
    if not isinstance(items, list) or value.get("total") != len(items):
        return None
    summary = value.get("summary") or {}
    if value.get("kind") == "objects" and not items and summary.get("filters"):
        fields = {
            "source": "数据库", "society_collection_id": "社会资料集", "object_ids": "对象",
            "name": "名称", "source_id": "来源编号", "glottocode": "Glottocode",
            "iso639_3": "ISO 639-3", "glottolog_iso639_3": "Glottolog ISO 639-3",
        }
        fields_read = dict(summary["filters"])
        database = fields_read.pop("source", None) if caption else None
        filters = "，".join(
            f"{fields.get(k, k)} {', '.join(v) if isinstance(v, list) else v}"
            for k, v in fields_read.items()
        )
        if caption:
            return "　".join(filter(None, (source_name(database), filters, "未找到对应条目")))
        return f"按这些条件未找到对应条目（{filters}）。这次查询无法判断该现象是否存在。"
    if value.get("kind") != "object_features" or not items:
        return None
    obj = (summary.get("object") or {}).get("object_id")
    requested = (saved.get("input") or {}).get("measurement_ids")
    if not obj or not requested or not all(
        item.get("object_id") == obj and item.get("observations") == [] for item in items
    ):
        return None
    if set(requested) == {item.get("measurement_id") for item in items}:
        if caption:
            name = summary["object"].get("name") or obj
            return f"{name}　{variable_label(*requested)} 无观察记录"
        return f"{obj} 在 {', '.join(requested)} 下均无观察记录。不能据此判断该现象不存在。"
    return None


def _trace_source(ctx, trace, *, include_page):
    from grammosaic.research.evidence_readings import (
        read_saved_evidence,
        resolve_owned,
        saved_library_unit,
    )

    t = trace.target
    if not t.pointer or not (t.pointer == "/data" or t.pointer.startswith("/data/")):
        raise InvalidInputError("请选择原始读件中的位置。")
    saved = read_saved_evidence(*ctx, t.id)
    if saved.get("research_id") != ctx[2] or saved.get("result_ref") != t.id:
        raise NotFoundError("原件与本研究中的读件不符。")
    if excerpts := returned_passages(saved, t.pointer):
        # Do not materialize a whole PDF to read a selection. Opening a block
        # resolves its original through the usual study-scoped reader.
        trace.title = "选读原文"
        parts = []
        for ref, where, text in excerpts:
            root, _, pointer = ref.partition("#")
            target = RecordTarget(kind="passage", id=root, pointer=pointer)
            parts.append({
                "text": text,
                "page": where.get("page"),
                "section": where.get("section"),
                "start": where.get("start_line"),
                "end": where.get("end_line"),
                "target": target.model_dump(mode="json", exclude_none=True),
            })
        trace.original = {"passage_selection": parts}
        return
    if (
        saved.get("tool") == "exploration.masked_prediction"
        and t.pointer == "/data/value"
        and t.kind == "observation"
    ):
        from grammosaic.research.masking_reading import validation_summary, validation_value

        trace.title = "预测检验"
        trace.original = {"masking": validation_summary(validation_value(saved, ctx[2], t.id))}
        return
    trace.title = {"measurement": "测量定义", "passage": "来源读件"}.get(t.kind, "原始读件")
    try:
        selected = resolve_owned(*ctx, saved, t.id + "#" + t.pointer)
        unit = saved_library_unit(saved, t.pointer)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise NotFoundError("这处原文或读数不存在。") from exc
    trace.original = unit or {"text" if isinstance(selected, str) else "value": selected}
    if saved.get("tool") == "data.connections":
        value = saved["data"].get("value")
        if scope := _empty_lookup_scope(saved, t.pointer, value):
            trace.title = "查询范围"
            # Keep the exact receipt and pointer. There is no observation to
            # render below the query conditions, including an empty JSON array.
            trace.original = {"text": scope, "query_scope": True}
            return
        if (
            isinstance(value, dict) and value.get("kind") == "observation"
            and t.pointer in {"/data", "/data/value", "/data/value/observation"}
        ):
            row = value["observation"]
            trace.title = f'原始观察　{row["observation_id"]}'
            trace.original = {"observation_detail": value, "value": row}
            return
    if saved.get("tool") in {"exploration.lists", "exploration.lists.save"}:
        trace.title = _member_list_title(saved, t.pointer)
        trace.original["reading_tool"] = saved["tool"]
        return
    if (
        saved.get("tool") == "evidence.page"
        and t.pointer in {"/data", "/data/value", "/data/value/page_image"}
        and (page := saved["data"]["value"].get("page_image"))
    ):
        trace.title = f"{page['title']}，原件第 {page['page']} 页"
        trace.original = {"page_image": page}
        return
    # A reader can distinguish a saved tool response from similarly shaped user data.
    pairing_rows = (
        saved.get("tool") == "exploration.pairing"
        and t.pointer in {"/data/value/rows", "/data/value/items"}
        and isinstance(selected, list)
    )
    if not unit and (pairing_rows or isinstance(selected, dict) and saved.get("tool") in {
        "workspace.read", "measurement.read", "exploration.sample", "exploration.diagnose",
        "exploration.pairing",
    }):
        trace.original["reading_tool"] = saved["tool"]
    if obj := selected_source_object(saved, t.pointer, selected):
        trace.original["source_object"] = obj
    if saved.get("tool") in {"knowledge.contrast","knowledge.compare"}:
        data=saved["data"]["value"]
        if data.get("collection")=="study":
            contrast = saved["tool"]=="knowledge.contrast"
            trace.title = data["question"] if contrast else "核对两版依据"
            # Keep the exact scalar or row citation, and its original comparison
            # for orientation. No need to re-run the calculation when reading.
            trace.original["coding_contrast" if contrast else "edition_comparison"]=data
            if t.pointer in {"/data","/data/value"}:
                trace.original.pop("value",None)
            # One link per table for the reader. The judgment graph separately
            # records the actual columns used by the selected statistic.
            for identity, title in dict.fromkeys(
                (data[side]["id"], data[side]["title"]) for side in ("left", "right")
            ):
                trace.inputs.append(
                    EvidenceLink(
                        role="declared",
                        target=RecordTarget(kind="knowledge", id=identity),
                        label=title,
                    )
                )
            return
    if t.kind == "observation" and saved.get("tool") in {"code.execute", "code.read"}:
        from grammosaic.research.cited_objects import judgment_objects

        locations = judgment_objects(saved, t.pointer)
        if len(locations) == 2 and locations[0] == t:
            value = saved["data"]["value"]
            status = value.get("run_status") or value.get("status")
            if status != "succeeded":
                trace.title = "计算未完成"
                trace.original["run_status"] = status
                trace.inputs.append(
                    EvidenceLink(target=locations[1], role="bound", label="对应运行")
                )
    if (
        saved.get("tool") == "code.read" and t.pointer == "/data/value/text"
        and isinstance(selected, str)
        and (value := saved["data"]["value"]).get("text_field") in ("stdout", "stderr", "code")
    ):
        field = value["text_field"]
        label = {"stdout": "脚本输出", "stderr": "运行诊断", "code": "脚本"}[field]
        if value.get("run_status") == "running":
            label += "（读取时仍在运行）"
        if trace.original.get("run_status"):
            label += "（计算未完成）"
        start = value.get("start_line")
        if start and selected:
            last = start + len(selected.splitlines()) - 1
            label += f"　第 {start} 行" if start == last else f"　第 {start}–{last} 行"
        trace.title = label
        trace.original["text_field"] = field
        if field == "stdout" and value.get("run_status") == "succeeded" and value.get("run_id"):
            trace.inputs.append(EvidenceLink(
                target=_code(value["run_id"], pointer="/stdout"), role="bound", label="完整脚本输出"
            ))
        return
    if span := source_text_span(saved, t.pointer, selected):
        trace.excerpt, parent, details, trace.original["source_span"] = span
        trace.title = trace.excerpt.label
        # The saved chapter identifies the publication, but the citation
        # still refers to the selected text, never the whole chapter.
        if publication := located_source(saved, t.id + "#" + parent):
            if trace.original["source_span"]["field"] == "section":
                from grammosaic.research.publication import section_passage

                if unit := section_passage(ctx[0], details, selected):
                    publication["identity"] = unit
                else:
                    trace.original["publication_location"] = "section"
            trace.publication = SourceReference.model_validate({
                **publication, "result_ref": t.id + "#" + t.pointer,
            })
        return
    if recorded := located_source(saved, t.id + "#" + t.pointer):
        from grammosaic.research.publication import publication_preview

        trace.publication = SourceReference.model_validate(recorded)
        if saved["tool"].startswith("literature.") and (preview := publication_preview(selected)):
            trace.original["passages"] = preview
    if saved.get("tool") in {
        "research.files",
        "research.history",
        "variables.source",
        "data.connections",
    }:
        trace.excerpt = selected_excerpt(saved, t.pointer, selected)
        if trace.excerpt:
            trace.title = trace.excerpt.label
        if (
            trace.excerpt and t.kind == "passage" and saved["tool"] == "research.files"
            and (page := _uploaded_pdf_page(saved["data"]["value"], t.pointer))
        ):
            trace.original["page_image"] = page
    if t.kind == "passage" and (isinstance(selected, str) or t.pointer == "/data/value/passages"):
        from grammosaic.research.web_readings import web_excerpt

        if excerpt := web_excerpt(saved, t.pointer, include_page=include_page):
            trace.original["web_excerpt"] = excerpt
            trace.title = " ".join(excerpt["title"].split())
            source = (saved.get("data") or {}).get("value") or {}
            number = excerpt["location"].get("page")
            if (saved.get("tool") == "web.fetch" and source.get("format") == "pdf"
                    and source.get("sha256") and source.get("page_count")
                    and type(number) is int and 1 <= number <= source["page_count"]):
                trace.original["page_image"] = {
                    "source": {"kind": "web", "id": saved["result_ref"]},
                    "title": trace.title, "version": source["sha256"], "page": number,
                    "total_pages": source["page_count"],
                }


def original_reply(session, research_id, task_id):
    """Read only the answer still available for citation within this transaction."""
    task = db.TaskRow
    reply = session.scalar(
        select(task.payload["result"]["text"].as_string()).where(
            task.research_id == research_id,
            task.id == task_id,
            task.payload["withdrawn"].as_boolean().is_not(True),
        )
    )
    return reply if reply and reply.strip() else None


def _read_other(ctx, trace):
    service, owner, rid = ctx
    t = trace.target
    if t.kind == "knowledge":
        from grammosaic.research.files import selected_records
        from grammosaic.research.knowledge.assets import read_bytes
        from grammosaic.research.knowledge.store import local, reading

        with service.database.session() as session:
            service.require_owner(session, owner, rid)
            row=local(session,rid,t.id)
            entry=reading(session,row)
            projection = next(projections(session, rid, edition_id=t.id), None)
            if t.pointer or t.artifact_name or t.selection_ids or t.sample_reading:
                raise InvalidInputError("请使用这版笔记或编码表中的具体位置。")
            if t.column and (not entry.table or t.column not in entry.table.fields):
                raise InvalidInputError("这版记录未包含所选字段。")
            if t.row_indices and not entry.table:
                raise InvalidInputError("这份记录没有编码行。")
            if t.row_indices:
                table=selected_records(read_bytes(session,row,"table.csv",entry.table.sha256),"csv",t.row_indices,t.column)
            if key:=row.payload.get("criterion_id"):
                trace.inputs.append(EvidenceLink(role="declared",target=RecordTarget(kind="knowledge",id=key),label="实际采用的判据"))
        trace.title = entry.title
        trace.original = {
            "text": entry.statement,
            "reading": entry.model_dump(mode="json", exclude_none=True),
        }
        if entry.table:
            trace.original.update(sha256=entry.table.sha256,complete_file=entry.table.complete_file)
        if t.row_indices:
            trace.original["table"]=table.model_dump(mode="json")
        for source in entry.sources:
            if source.target:
                target = source.target
                label = source.citation or source.label
                if projection and projection.source == target:
                    for original, copied in projection.locations(t, reverse=True):
                        trace.inputs.append(_projection_link(original, copied, label))
                    continue
                trace.inputs.append(EvidenceLink(role="cited", target=target, label=label))
        return
    if t.kind == "message":
        from grammosaic.research.history_reading import read_message

        event = read_message(*ctx, t.id)
        trace.title = "研究原话"
        trace.original = {"text": event["data"]["text"], "at": event["at"]}
        if event["kind"] == "result":
            trace.inputs.append(
                EvidenceLink(
                    role="discusses",
                    label="所在答复",
                    target=RecordTarget(kind="task", id=event["task_id"]),
                )
            )
        return
    if t.kind == "inquiry":
        item = next((v for v in inquiry.versions(*ctx, t.id) if str(v.version) == t.version), None)
        if not item:
            raise NotFoundError("没有这个版本的问题、概念或比较。")
        names = {"question": "研究问题", "comparison": "比较设计", "concept": "研究概念"}
        trace.title = names[item.content.kind]
        trace.original = {"text": getattr(item.content, "text", None) or item.content.name}
        if item.content.kind == "question" and item.content.material_uses:
            links = item.content.material_uses
            trace.original["material_uses"] = [use.model_dump(mode="json") for use in links]
            trace.inputs.extend(_question_inputs(ctx, links))
        if item.content.kind == "comparison":
            trace.original.update(item.content.model_dump(mode="json", exclude_none=True))
        for _, source, role, label in _inquiry_links(item):
            _append(trace.inputs, EvidenceLink(target=source, role=role, label=label))
        return
    if t.kind == "record":
        from grammosaic.research.memory_contracts import reading_status
        from grammosaic.research.quantity_readings import quantity_notes
        from grammosaic.research.records import read

        record = read(*ctx, t.id)
        comparisons = record.key_comparisons
        if t.pointer:
            path = t.pointer.removeprefix("/key_comparisons/")
            if not path.isdecimal() or int(path) >= len(comparisons):
                raise NotFoundError("这项判断没有该比较。")
            comparisons = [comparisons[int(path)]]
        trace.title = record.title or "研究判断"
        trace.original = {
            "text": record.content or record.text,
            "record_type": record.record_type,
            "status": reading_status(record),
            **(
                {
                    "uses": [
                        {"question": use.question, "status": use.status}
                        for use in record.question_uses
                    ]
                }
                if record.question_uses
                else {}
            ),
            "comparisons": [c.caption for c in comparisons],
        }
        if not t.pointer and (notes := quantity_notes(record.quantity_readings)):
            trace.original["quantities"] = notes
            for quantity in record.quantity_readings:
                source = quantity.context.get("original") or {}
                if quantity.kind == "plotted_value" and source.get("column"):
                    _append(
                        trace.inputs,
                        EvidenceLink(
                            role="cited",
                            label=quantity.semantics["label"],
                            target=RecordTarget(
                                kind="code",
                                id=source["run_id"],
                                artifact_name=source["artifact_name"],
                                row_indices=source["row_indices"],
                                column=source["column"],
                            ),
                        ),
                    )
        trace.inputs.extend(_comparisons(ctx, [c.model_dump(mode="json") for c in comparisons]))
        if not t.pointer:
            for source in record.evidence_objects:
                if source.kind == "record" and source.id in record.challenges_record_ids:
                    continue
                _append(
                    trace.inputs,
                    EvidenceLink(role="cited", label=record.title or "研究判断", target=source),
                )
            trace.inputs.extend(_argument_links(record))
        return
    if t.kind == "input":
        from grammosaic.research.code import read_bound_input, read_run

        trace.title = t.artifact_name or "运行时输入"
        bound = read_bound_input(service, read_run(*ctx, t.id), t.artifact_name,pointer=t.pointer)
        trace.original = (
            bound if t.pointer or bound.get("borrowed")
            else {k: bound[k] for k in ("format", "size", "sha256", "preview")}
        )
        return
    with service.database.session() as session:
        study = service.owned(session, owner, rid)
        _identify_replies(session, rid, trace.uses)
        if t.kind == "measurement" and t.version:
            from grammosaic.data.measurements.models import ContentReference
            from grammosaic.research.material_versions import store_for

            try:
                ref = ContentReference(id=t.id, digest=t.version)
            except ValueError as exc:
                raise NotFoundError("没有这版测量。") from exc
            owned = any(m.measurement == ref for m in inquiry.measurement_options(session, study))
            definition = None
            if owned:
                with suppress(KeyError):
                    definition = store_for(session).definition(ref)
            if definition is None:
                source = service.source_measurement_reading(t.id)
                if source.measurement_ref != ref:
                    raise ConflictError("资料库中的测量定义已改变，不能用它替代原版。")
                definition = source.measurement
            if definition.research_id not in (None, rid):
                raise NotFoundError("这版测量没有对应的定义原件。")
            value = definition.model_dump(mode="json")
            trace.title = value.get("name") or "测量定义"
            if t.pointer:
                from grammosaic.research.evidence_readings import resolve

                try:
                    value = resolve(
                        {"item": {"status": "ok", "data": value}}, "item#/data" + t.pointer
                    )
                except (IndexError, TypeError, KeyError, ValueError) as exc:
                    raise NotFoundError("这版测量定义中没有所选内容。") from exc
            trace.original = {"value": value}
            return
        if t.kind == "task" and (reply := original_reply(session, rid, t.id)):
            trace.title = "助手答复"
            trace.original = {"text": reply}
            return
        if t.kind == "report":
            title = session.scalar(
                select(db.ReportRow.payload["title"].as_string()).where(
                    db.ReportRow.id == t.id, db.ReportRow.research_id == rid, visible_report()
                )
            )
            if title:
                trace.title = title
                return
    raise NotFoundError("本研究中没有这份可读取的原件。")


def _trace_upload(ctx, trace):
    from grammosaic.research.code_inputs import path_format, upload_mount
    from grammosaic.research.files import selected_records, verified_original

    target = trace.target
    item, data = verified_original(*ctx, target.id)
    if target.version and item["sha256"] != target.version:
        raise ConflictError("上传原件与引用版本不一致。")
    target.version = item["sha256"]
    trace.title = item["filename"]
    trace.original = {
        "filename": item["filename"], "sha256": item["sha256"],
        "complete_file": upload_mount(item),
        "read": {"tool": "research.files", "arguments": {"file_id": item["id"]}},
    }
    if archive := item.get("archive"):
        trace.original["path"] = archive["path"]
    if source := item.get("public_source"):
        trace.original["public_source"] = source
    if target.row_indices:
        table = selected_records(
            data,
            path_format(item["filename"], item["media_type"]),
            target.row_indices,
            target.column,
        )
        trace.original["table"] = table.model_dump(mode="json")
        trace.original["header_row"] = 1


def read_original(service, owner, research_id, target, *, include_page=False):
    """Resolve the version of one original, without walking its downstream uses."""
    ctx = service, owner, research_id
    if target.artifact_name is not None and target.kind not in {"code", "input"}:
        raise InvalidInputError("只有计算输出和运行时输入可以指定文件名。")
    if target.pointer is not None and target.kind not in {
        "code", "input", "record", "measurement", "passage", "observation",
    }:
        raise InvalidInputError("这类原件无法按指定路径定位，请使用原件提供的地址。")
    if target.version and target.kind not in {"measurement", "inquiry", "upload"}:
        raise NotFoundError("此类原件由保存时的标识定位，无法确认指定的版本。")
    if target.column and not target.column.strip():
        raise InvalidInputError("请选择有明确列名的字段。")
    trace = EvidenceTrace(target=target.model_copy(), title="")
    if target.kind == "code":
        _trace_code(ctx, trace)
    elif target.kind == "upload":
        _trace_upload(ctx, trace)
    elif target.kind == "common_sample":
        _trace_sample(ctx, trace)
    elif target.source_record:
        _trace_frozen_record(ctx, trace)
    elif (
        target.kind in {"passage", "observation"}
        or target.kind == "measurement"
        and not target.version
    ):
        _trace_source(ctx, trace, include_page=include_page)
    else:
        _read_other(ctx, trace)
    return trace


def read_trace(service, owner, research_id, target, *, include_page=False, member_offset=0):
    """Read a single hop. Only the address being opened may materialize original rows."""
    trace = read_original(service, owner, research_id, target, include_page=include_page)
    if member_offset and (target.kind != "code" or not target.row_indices or member_offset < 0):
        raise InvalidInputError("请按选定的输出行翻查来源成员。")
    _trace_links((service, owner, research_id), trace, member_offset=member_offset)
    for links in (trace.inputs, trace.uses):
        # Do not show the same relationship twice when its exact role is known.
        specific = [
            link.target for link in links if link.role in {"bound", "declared", "cited", "unknown"}
        ]
        links[:] = [
            link
            for link in links
            if link.role not in {"available", "discusses"}
            or not any(obj and link.target and obj.overlaps(link.target) for obj in specific)
        ]
    return trace
