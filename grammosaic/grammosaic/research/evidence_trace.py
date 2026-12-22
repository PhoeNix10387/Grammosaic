"""Read one original and its direct uses. No second evidence store or recursive payloads."""

import json
from collections import defaultdict
from contextlib import suppress
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import func, select, true

from grammosaic.app import storage as db
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import code_basis, inquiry
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.objects import RecordTarget
from grammosaic.research.source_excerpts import SourceExcerpt, selected_excerpt
from grammosaic.research.source_locations import SourceReference, located_source


class EvidenceLink(Model):
    role: Literal["available", "declared", "bound", "cited", "discusses", "unknown"]
    label: str
    target: RecordTarget | None = None
    detail: str | None = None


class EvidenceTrace(Model):
    target: RecordTarget
    title: str
    excerpt: SourceExcerpt | None = Field(default=None, exclude_if=lambda value: value is None)
    publication: SourceReference | None = Field(default=None, exclude_if=lambda v: v is None)
    original: dict[str, JsonValue] = Field(default_factory=dict)
    inputs: list[EvidenceLink] = Field(default_factory=list)
    uses: list[EvidenceLink] = Field(default_factory=list)


def _code(run, name=None, **kwargs):
    return RecordTarget(kind="code", id=run, artifact_name=name, **kwargs)


def _measurement(ref):
    return RecordTarget(kind="measurement", id=ref["id"], version=ref["digest"])


def _mount(run_id, item, rows=None):
    info = item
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
    uses = code_basis.declarations(run)
    for ref in run.get("source_refs") or ():
        for loc in ref.get("locations") or ():
            try:
                source = RecordTarget.model_validate(loc)
            except ValueError:
                continue
            yield _code(run["id"]), source, "available", ref.get("name") or "输入值", "输入值"
    for item in run.get("resolved_files") or ():
        yield _code(run["id"]), _mount(run["id"], item), "available", item["name"], None
        for use in uses:
            if item["name"] != use["name"]:
                continue
            product = (
                _code(run["id"], pointer="/stdout")
                if use["output"] == "stdout"
                else _code(run["id"], use["output"])
            )
            origin = _mount(run["id"], item, use.get("row_indices"))
            yield product, origin, "declared", item["name"], use["output"]


def declared_products(session, research_id):
    """Materialized code links only, with no artifact or workspace file reads."""
    runs = db.CodeRunRow
    query = select(
        runs.id,
        runs.payload["status"].as_string().label("status"),
        runs.payload["science_choices"]["calculation_inputs"].label("calculation_inputs"),
        code_basis.array_fields(runs, "artifacts", {"name":"name"}),
        code_basis.mount_fields(runs),
    ).where(runs.research_id == research_id, runs.payload["status"].as_string() == "succeeded")
    for row in session.execute(query).mappings():
        run = {**row, "science_choices": {"calculation_inputs": row["calculation_inputs"]}}
        for product, source, role, _, _ in _code_inputs(run):
            if role == "declared":
                yield product, source


def _comparisons(ctx, comparisons, requested=None):
    """Group by original column and comparison role. Never group by numerical equality."""
    from grammosaic.research.code import read_artifact, read_table_selection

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
                        path, _ = read_artifact(*ctx, run, file)
                        table = read_table_selection(path, None)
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
        for mark in selection.items:
            for source in mark.sources:
                ref = source.reference
                role = {"numerator": "分子", "denominator": "完整分母"}.get(
                    source.member_role, "原表"
                )
                yield EvidenceLink(
                    role="bound",
                    label=f"{mark.label} 的{role}" if len(selection.items) > 1 else role,
                    target=_code(ref.run_id, ref.artifact_name, row_indices=ref.row_indices),
                    detail=source.member_group or source.member_unit or mark.unit,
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
    memory = db.MemoryRow
    for row in session.execute(
        select(
            memory.id,
            memory.payload["title"].as_string(),
            memory.payload["cited_locations"],
            memory.payload["related_record_ids"],
            memory.payload["targets"],
        ).where(memory.research_id == rid)
    ):
        record = RecordTarget(kind="record", id=row[0])
        if row[0] in replaced:
            continue  # Past editions remain readable from their own immutable address.
        for source in row[2] or []:
            yield record, RecordTarget.model_validate(source), "cited", row[1] or "研究判断"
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
    from grammosaic.app.research.user_messages import request_event_id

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
            from grammosaic.research.delivery import reply_citations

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
        for targets in (locations or {}).values():
            for source in targets:
                yield (
                    RecordTarget(kind="task", id=identity),
                    RecordTarget.model_validate(source),
                    "cited",
                    answer,
                )
    from grammosaic.app.reports import visible_report

    reports = db.ReportRow
    evidence = func.json_each(reports.payload, "$.materials.evidence").table_valued("value")
    by_report = defaultdict(dict)
    for identity, ref, objects in session.execute(
        select(
            reports.id,
            func.json_extract(evidence.c.value, "$.reference"),
            func.json_extract(evidence.c.value, "$.workbench_objects"),
        )
        .select_from(reports)
        .join(evidence, true())
        .where(reports.research_id == rid, visible_report())
    ):
        by_report[identity][ref] = json.loads(objects or "[]")
    for identity, title, narrative in session.execute(
        select(
            reports.id,
            reports.payload["title"].as_string(),
            reports.payload["materials"]["narrative"],
        ).where(reports.research_id == rid, visible_report())
    ):
        if not narrative:
            continue
        product = RecordTarget(kind="report", id=identity)
        parts = [
            narrative.get("answer"),
            *narrative.get("process", []),
            *narrative.get("introduction", []),
            *narrative.get("limitations", []),
        ]
        for finding in narrative.get("findings", []):
            parts.append(finding.get("claim"))
            for item in finding.get("artifacts", []):
                yield product, _code(item["run_id"], item["name"]), "cited", title
            for field in ("artifacts", "visualizations"):
                parts.extend(finding.get(field, []))
        for part in filter(None, parts):
            for ref in [
                *part.get("evidence_refs", []),
                *part.get("source_refs", []),
                *part.get("result_refs", []),
            ]:
                for obj in by_report[identity].get(ref, []):
                    yield product, RecordTarget.model_validate(obj), "cited", title
            for ref in part.get("comparison_refs", []):
                yield (
                    product,
                    RecordTarget(
                        kind="record",
                        id=ref["record_id"],
                        pointer=f"/key_comparisons/{ref['comparison_index']}",
                    ),
                    "cited",
                    title,
                )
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
        for use in item.content.uses:
            if use.table:
                yield (
                    subject,
                    _code(use.table.run_id, use.table.artifact_name),
                    "discusses",
                    use.purpose,
                )
    elif item.content.kind == "comparison":
        comparison = item.content
        question = RecordTarget(
            kind="inquiry", id=comparison.question_id, version=str(item.compared_question_version)
        )
        yield subject, question, "discusses", comparison.reason
        if comparison.record_id:
            yield subject, RecordTarget(kind="record", id=comparison.record_id), "discusses", "待核对的判断"
        for case in comparison.cases:
            for source in case.sources:
                yield subject, RecordTarget.model_validate(source.model_dump()), "discusses", case.label
    else:
        for reading in item.content.readings:
            yield (
                subject,
                _measurement(reading.measurement.model_dump()),
                "discusses",
                reading.rationale,
            )


def _append(links, link):
    if link not in links:
        links.append(link)


def _identify_replies(session, rid, links):
    """Name each cited answer by the actual question, including background continuations."""
    from sqlalchemy.orm import aliased

    from grammosaic.app.research.user_messages import USER_INPUT_SOURCES, request_event_id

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


def _trace_links(ctx, trace):
    service, owner, rid = ctx
    t = trace.target
    with service.database.session() as session:
        service.require_owner(session, owner, rid)
        replaced = set(
            session.scalars(
                select(db.MemoryRow.payload["supersedes"].as_string()).where(
                    db.MemoryRow.research_id == rid,
                    db.MemoryRow.payload["supersedes"].as_string().is_not(None),
                )
            )
        )
        reading_task = t.id if t.kind == "task" else None
        relations = _cited(session, rid, replaced, reading_task=reading_task)
        for product, source, role, label in relations:
            if t.overlaps(product) and not (t.kind == "record" and t.pointer):
                if reading_task and role == "cited":
                    link = EvidenceLink(
                        target=source, role=role, label="助手答复", detail=label or None
                    )
                else:
                    link = EvidenceLink(target=source, role=role, label=label)
                _append(trace.inputs, link)
            if source.evidence_for(t):
                _append(trace.uses, EvidenceLink(target=product, role=role, label=label))
        _identify_replies(session, rid, trace.uses)
        if t.kind == "measurement" and t.version:
            for ref, columns in session.execute(
                select(db.CommonSampleRow.ref, db.CommonSampleRow.basis["columns"]).where(
                    db.CommonSampleRow.research_id == rid
                )
            ):
                for col in columns.values():
                    if col.get("definition") == {"id": t.id, "digest": t.version}:
                        _append(
                            trace.uses,
                            EvidenceLink(
                                role="bound",
                                label=col["name"],
                                target=RecordTarget(kind="common_sample", id=ref),
                            ),
                        )
        if t.kind == "code":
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
                            _append(
                                trace.uses,
                                EvidenceLink(
                                    role="bound", label=link.label, detail=title, target=product
                                ),
                            )
        runs = db.CodeRunRow
        projection = [
            runs.id,
            runs.payload["title"].as_string().label("title"),
            code_basis.array_fields(
                runs, "source_refs", {"name": "name", "locations": "locations"}
            ),
        ]
        if t.kind in {"code", "common_sample", "input"}:
            projection.extend(
                (
                    runs.payload["status"].as_string().label("status"),
                    code_basis.array_fields(
                        runs,
                        "artifacts",
                        {"name": "name", "title": "view.title", "origin": "view.chart.source"},
                    ),
                    runs.payload["science_choices"]["calculation_inputs"].label(
                        "calculation_inputs"
                    ),
                    code_basis.mount_fields(runs),
                )
            )
        query = select(*projection).where(runs.research_id == rid)
        for row in session.execute(query).mappings():
            run = {**row, "science_choices": {"calculation_inputs": row.get("calculation_inputs")}}
            for product, source, role, name, detail in _code_inputs(run):
                if t.kind == "code" and t.id == run["id"] and product.overlaps(t):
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
                elif (
                    role == "declared"
                    and t.row_indices
                    and not source.row_indices
                    and source.overlaps(t)
                ):
                    _append(
                        trace.uses,
                        EvidenceLink(
                            role="unknown",
                            target=product,
                            label=run["title"] or name,
                            detail="作者注明使用了整份表，无法确认这些行是否参与计算。",
                        ),
                    )
            if t.kind == "code" and (
                not t.artifact_name or t.artifact_name.lower().endswith(".csv")
            ):
                _referencing_charts(ctx, trace, run)
    if t.kind == "code":
        if not any(link.role in {"declared", "bound"} for link in trace.inputs):
            trace.inputs.append(
                EvidenceLink(role="unknown", label="这次运行没有记录哪些输入实际参与了这项计算。")
            )
        elif t.row_indices and any(link.role == "declared" for link in trace.inputs):
            trace.inputs.append(
                EvidenceLink(
                    role="unknown", label="所列输入对应整张输出表，不能据此判定每行的计算依据。"
                )
            )


def _referencing_charts(ctx, trace, run):
    from grammosaic.research.code import read_artifact
    from grammosaic.research.code_views import CodeView

    target = trace.target
    for file in run["artifacts"] or []:
        if not (origin := file.get("origin")):
            continue
        chart = _code(run["id"], file["name"])
        primary = _code(origin.get("run_id") or run["id"], origin["artifact_name"])
        if not target.row_indices and primary.evidence_for(target):
            _append(trace.uses, EvidenceLink(role="bound", target=chart, label=file["title"]))
            continue
        try:
            path, _ = read_artifact(*ctx, run["id"], file["name"])
            declaration = CodeView.model_validate_json(path.read_text())
        except (ConflictError, NotFoundError, OSError, ValueError):
            _append(
                trace.uses,
                EvidenceLink(role="unknown", label="无法核实图表「" + file["title"] + "」的来源"),
            )
            continue
        marks = []
        for mark in declaration.selections:
            if any(
                _code(
                    source.run_id or run["id"], source.artifact_name, row_indices=source.row_indices
                ).evidence_for(target)
                for source in mark.sources
            ):
                marks.append(mark.id)
        if target.row_indices and primary.overlaps(target):
            from grammosaic.research.code_views import read_view

            resolved = read_view(*ctx, run["id"], file["name"])
            for mark in resolved.selections:
                if mark.id not in marks and any(
                    _code(
                        s.run_id or run["id"], s.artifact_name, row_indices=s.row_indices
                    ).evidence_for(target)
                    for s in mark.sources
                ):
                    marks.append(mark.id)
        if marks:
            _append(
                trace.uses,
                EvidenceLink(
                    role="bound",
                    label=file["title"],
                    target=chart.model_copy(update={"selection_ids": marks}),
                ),
            )


def _trace_code(ctx, trace):
    from grammosaic.research.code import read_artifact, read_run_fields, read_table_selection

    t = trace.target
    run = read_run_fields(
        *ctx,
        t.id,
        "title",
        "artifacts",
        "science_choices",
        "status",
        *(["stdout"] if t.pointer == "/stdout" and not t.artifact_name else []),
    )
    trace.title = run["title"] or "代码运行"
    trace.original = {
        "choices": {
            key: value
            for key, value in (run["science_choices"] or {}).items()
            if key != "calculation_inputs"
        }
    }
    if t.pointer == "/stdout" and not t.artifact_name:
        trace.original["text"] = run["stdout"]
    if not t.artifact_name:
        return
    file = next((f for f in run["artifacts"] if f["name"] == t.artifact_name), None)
    if file is None:
        raise NotFoundError("这次运行没有指定的产物。")
    trace.original["sha256"] = file["sha256"]
    trace.title = file["name"]
    if t.pointer:
        from grammosaic.research.code_results import at_pointer, read_results

        path, _ = read_artifact(*ctx, t.id, t.artifact_name)
        try:
            raw = at_pointer(json.loads(path.read_bytes()), t.pointer)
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
    path, _ = read_artifact(*ctx, t.id, t.artifact_name)
    if t.selection_ids:
        raise InvalidInputError("这份文件没有可定位的图元。")
    elif t.row_indices:
        table = read_table_selection(path, t.row_indices)
        if t.column and table.columns.count(t.column) != 1:
            raise InvalidInputError("原表中没有唯一对应的列。")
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
            "members",
            "match_filter",
            "read_assets_id",
        )
        if k in value
    }
    if value.get("diagnosis"):
        trace.title = t.sample_reading.title()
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


def _trace_source(ctx, trace, *, include_page):
    from grammosaic.app.evidence.references import (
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
    if t.kind == "passage" and isinstance(selected, str):
        from grammosaic.research.web_readings import web_excerpt

        if excerpt := web_excerpt(saved, t.pointer, include_page=include_page):
            trace.original["web_excerpt"] = excerpt
            trace.title = " ".join(excerpt["title"].split())


def _read_other(ctx, trace):
    service, owner, rid = ctx
    t = trace.target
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
        trace.title = {"question": "研究问题", "comparison": "比较设计", "concept": "研究概念"}[item.content.kind]
        trace.original = {"text": getattr(item.content, "text", None) or item.content.name}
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
                _append(
                    trace.inputs,
                    EvidenceLink(role="cited", label=record.title or "研究判断", target=source),
                )
        return
    if t.kind == "input":
        from grammosaic.research.code import read_bound_input, read_run

        trace.title = t.artifact_name or "运行时输入"
        bound = read_bound_input(service, read_run(*ctx, t.id), t.artifact_name)
        trace.original = {k: bound[k] for k in ("format", "size", "sha256", "preview")}
        return
    with service.database.session() as session:
        study = service.owned(session, owner, rid)
        _identify_replies(session, rid, trace.uses)
        if t.kind == "measurement" and t.version:
            from grammosaic.data.measurements.models import ContentReference
            from grammosaic.research.measurement_interpretations import store_for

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
                from grammosaic.app.evidence.references import resolve

                try:
                    value = resolve(
                        {"item": {"status": "ok", "data": value}}, "item#/data" + t.pointer
                    )
                except (IndexError, TypeError, KeyError, ValueError) as exc:
                    raise NotFoundError("这版测量定义中没有所选内容。") from exc
            trace.original = {"value": value}
            return
        if t.kind == "task":
            row = session.execute(
                select(
                    db.TaskRow.payload["result"]["text"].as_string(),
                ).where(db.TaskRow.id == t.id, db.TaskRow.research_id == rid)
            ).first()
            if row:
                trace.title = "助手答复"
                trace.original = {"text": row[0]}
                return
        if t.kind == "report":
            from grammosaic.app.reports import visible_report

            title = session.scalar(
                select(db.ReportRow.payload["title"].as_string()).where(
                    db.ReportRow.id == t.id, db.ReportRow.research_id == rid, visible_report()
                )
            )
            if title:
                trace.title = title
                return
    raise NotFoundError("本研究中没有这份可读取的原件。")


def read_trace(service, owner, research_id, target, *, include_page=False):
    """Read a single hop. Only the address being opened may materialize original rows."""
    ctx = service, owner, research_id
    if target.version and target.kind not in {"measurement", "inquiry"}:
        raise NotFoundError("此类原件由保存时的标识定位，无法确认指定的版本。")
    trace = EvidenceTrace(target=target, title="")
    if target.kind == "code":
        _trace_code(ctx, trace)
    elif target.kind == "common_sample":
        _trace_sample(ctx, trace)
    elif (
        target.kind in {"passage", "observation"}
        or target.kind == "measurement"
        and not target.version
    ):
        _trace_source(ctx, trace, include_page=include_page)
    else:
        _read_other(ctx, trace)
    _trace_links(ctx, trace)
    for links in (trace.inputs, trace.uses):
        # Do not show the same relationship twice when its exact role is known.
        specific = [link.target for link in links if link.role in {"bound", "declared", "cited"}]
        links[:] = [
            link
            for link in links
            if link.role not in {"available", "discusses"}
            or not any(obj and link.target and obj.overlaps(link.target) for obj in specific)
        ]
    return trace
