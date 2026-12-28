"""Locate direct evidence by its saved passage, apart from uses of a judgment."""

import json
from collections import defaultdict

from sqlalchemy import func, select, true

from grammosaic.app.storage import ReportRow, TaskRow
from grammosaic.research.objects import RecordTarget


def report_origin():
    """Only the live generation that delivered this edition may complete its scope."""
    return (
        (TaskRow.id == ReportRow.payload["source_task_id"].as_string())
        & (TaskRow.generation == ReportRow.payload["source_task_generation"].as_integer())
        & (TaskRow.research_id == ReportRow.research_id)
        & (func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False))
    )


def visible_report():
    """A draft or a progress snapshot never appears as a delivered report."""
    return ReportRow.payload["publication"].as_string() == "published"


def _get(part, field, default=None):
    return part.get(field, default) if isinstance(part, dict) else getattr(part, field, default)


def _observation_key(target):
    ref = _get(target, "source_record")
    return _get(target, "id"), *(
        _get(ref, key) for key in ("column_id", "object_key", "observation_id", "ordinal")
    )


def report_link_labels(materials):
    """Use the edition cited at publication, including each specific comparison."""
    frozen_records = {_get(row, "id"): row for row in _get(materials, "records", ())}
    run_titles, chart_titles = {}, {}
    source_titles = {}
    for item in _get(materials, "evidence", ()):
        value = _get(item, "value")
        tool = _get(item, "tool")
        source = value.get("source") if isinstance(value, dict) else None
        # A passage can cite a chart without embedding a second copy of its data.
        if tool == "code.artifact" and isinstance(value, dict) and value.get("view_title"):
            chart_titles[value.get("run_id"), value.get("name")] = value["view_title"]
        for target in _get(item, "workbench_objects", ()):
            key = _get(target, "id"), _get(target, "pointer")
            if _get(target, "source_record") and (title := _get(value, "observation_title")):
                source_titles[_observation_key(target)] = f"查看原始观察《{title}》"
            elif tool == "research.files" and source and source.get("filename"):
                location = value.get("location") or {}
                row = location.get("row")
                source_titles[key] = source["filename"] + (f" 第 {row} 行" if row else "")
            elif source and isinstance(source.get("chapter"), dict):
                number = str(source["chapter"].get("id", ""))
                source_titles[key] = (
                    f"查看第 {number} 章原文" if number.isdecimal() else "查看章节原文"
                )
            elif _get(target, "kind") == "measurement" and source and source.get("title"):
                source_titles[key] = f"查看测量《{source['title']}》"
            elif tool == "research.history":
                source_titles[key] = "查看研究记录"
    for saved in _get(materials, "code_artifacts", ()):
        run_id = saved.get("run_id")
        if not run_id:
            continue
        if title := (saved.get("execution") or {}).get("title"):
            run_titles[run_id] = title
        if title := (saved.get("view_manifest") or {}).get("title"):
            chart_titles[run_id, saved["name"]] = title

    def link_label(target):
        if target.source_record:
            return source_titles.get(_observation_key(target), "查看原始观察")
        if target.kind == "upload":
            rows = target.row_indices
            if not rows:
                return "查看上传原件"
            return (
                f"查看上传原表第 {rows[0] + 2} 行"
                if len(rows) == 1
                else f"查看上传原表的 {len(rows)} 行"
            )
        if target.kind == "common_sample":
            focus = target.sample_reading
            exact = target.id.endswith("/exact_glottocode")
            if focus:
                return "查看" + focus.title(exact=exact)
            return "查看精确匹配的共同样本" if exact else "查看共同样本"
        if target.kind in {"input", "inquiry"}:
            return {"input": "查看运行时输入", "inquiry": "查看问题或概念"}[target.kind]
        if target.kind == "record":
            if not target.pointer:
                # The label must describe the edition cited here, even after a correction.
                title = _get(frozen_records.get(target.id), "title", None)
                return f"查看原判断《{title}》" if title else "查看原判断"
            index = target.pointer.removeprefix("/key_comparisons/")
            comparisons = _get(frozen_records.get(target.id), "key_comparisons") or ()
            if index.isdecimal() and int(index) < len(comparisons):
                scope = _get(comparisons[int(index)], "scope", None)
                if scope:
                    return f"查看比较依据（{scope}）"
            return "查看比较依据"
        if target.kind == "knowledge":
            return "查看本版编码或笔记"
        if target.kind in {"passage", "measurement", "message", "observation"}:
            if source_title := source_titles.get((target.id, target.pointer)):
                return source_title
            return {
                "passage": "查看来源原文",
                "measurement": "查看测量定义",
                "message": "查看研究原话",
                "observation": "查看原始资料",
            }[target.kind]
        if target.member_focus:
            return f"查看图中{target.member_focus.title()}"
        if target.selection_ids:
            return f"查看图中选区（{len(target.selection_ids)} 项）"
        if target.row_indices:
            loc = (f"第 {target.row_indices[0] + 1} 条记录" if len(target.row_indices) == 1
                   else f"{len(target.row_indices)} 行")
            return f"{target.artifact_name or '查看原表选区'}（{loc}）"
        if target.artifact_name:
            title = chart_titles.get((target.id, target.artifact_name))
            return f"查看图表《{title}》" if title else f"查看 {target.artifact_name}"
        title = run_titles.get(target.id)
        return f"查看分析《{title}》" if title else "查看代码运行"

    return link_label


def published_link_labels(session, research_id, report_id):
    data = link_materials(session, research_id, report_id)
    return report_link_labels(data) if data is not None else None


def link_materials(session, research_id, report_id, *, for_comparison=False):
    """Use just the frozen link fields. Never load images, table bodies or the report HTML."""
    from grammosaic.research.code_basis import array_fields

    row = ReportRow
    readable = visible_report()
    if for_comparison:
        # The comparison also presents links from the proposal on its maintained base.
        readable |= row.payload["proposal"]["state"].as_string() == "pending"
    labels = session.execute(
        select(
            array_fields(
                row,
                "materials.evidence",
                {
                    "tool": "tool",
                    **({"reference": "reference", "citation": "value.source.citation"}
                       if for_comparison else {}),
                    "workbench_objects": "workbench_objects",
                    "title": "value.source.title",
                    "observation_title": "value.observation_title",
                    "filename": "value.source.filename",
                    "chapter_id": "value.source.chapter.id",
                    "row": "value.location.row",
                    "view_title": "value.view_title",
                    "run_id": "value.run_id",
                    "name": "value.name",
                },
            ),
            array_fields(
                row,
                "materials.records",
                {
                    "id": "id",
                    "title": "title",
                    "key_comparisons": "key_comparisons",
                    **({"question_uses": "question_uses"} if for_comparison else {}),
                },
            ),
            array_fields(
                row,
                "materials.code_artifacts",
                {
                    "run_id": "run_id",
                    "name": "name",
                    "title": "execution.title",
                    "chart": "view_manifest.title",
                },
            ),
        ).where(row.research_id == research_id, row.id == report_id, readable)
    ).one_or_none()
    if labels is None:
        return None
    evidence, records, artifacts = labels
    for item in evidence:
        source = {"title": item["title"], "filename": item["filename"]}
        if item["chapter_id"] is not None:
            source["chapter"] = {"id": item["chapter_id"]}
        item["value"] = {"source": source, "location": {"row": item["row"]}}
        if item["observation_title"]:
            item["value"]["observation_title"] = item["observation_title"]
        if item["view_title"]:
            item["value"].update({k: item[k] for k in ("run_id", "name", "view_title")})
        item["workbench_objects"] = item["workbench_objects"] or []
    for item in artifacts:
        item["execution"] = {"title": item["title"]}
        item["view_manifest"] = {"title": item["chart"]}
    return {"evidence": evidence, "records": records, "code_artifacts": artifacts}


def located_claims(document):
    """Use the same paths in a typed draft and the frozen narrative, without rebuilding it."""
    yield "answer", _get(document, "answer") or {}
    for section in ("introduction", "process"):
        for index, claim in enumerate(_get(document, section, ())):
            yield f"{section}[{index}]", claim
    for index, finding in enumerate(_get(document, "findings", ())):
        yield f"findings[{index}].claim", _get(finding, "claim") or {}
    for index, claim in enumerate(_get(document, "limitations", ())):
        yield f"limitations[{index}]", claim


def located_parts(document):
    yield from located_claims(document)
    for index, finding in enumerate(_get(document, "findings", ())):
        for group in ("artifacts", "visualizations"):
            for offset, figure in enumerate(_get(finding, group, ())):
                yield f"findings[{index}].{group}[{offset}]", figure


def part_targets(part, references):
    if part.get("run_id") and part.get("name"):
        yield RecordTarget(kind="code", id=part["run_id"], artifact_name=part["name"])
    for key in ("evidence_refs", "source_refs", "result_refs"):
        for ref in part.get(key, ()):
            yield from references.get(ref, ())
    for ref in part.get("comparison_refs", ()):
        yield RecordTarget(
            kind="record",
            id=ref["record_id"],
            pointer=f"/key_comparisons/{ref['comparison_index']}",
        )


def cited_passages(session, research_id, report_id=None):
    """Read only the narrative and the locations, without the report HTML or the evidence bodies."""
    row = ReportRow
    where = (
        row.research_id == research_id,
        row.id == report_id if report_id else visible_report(),
    )
    evidence = func.json_each(row.payload, "$.materials.evidence").table_valued("value")
    by_report = defaultdict(dict)
    for identity, ref, raw in session.execute(
        select(
            row.id,
            func.json_extract(evidence.c.value, "$.reference"),
            func.json_extract(evidence.c.value, "$.workbench_objects"),
        )
        .select_from(row)
        .join(evidence, true())
        .where(*where)
    ):
        by_report[identity][ref] = [
            RecordTarget.model_validate(item) for item in json.loads(raw or "[]")
        ]
    for identity, title, created_at, narrative in session.execute(
        select(
            row.id,
            row.payload["title"].as_string(),
            row.payload["created_at"].as_string(),
            row.payload["materials"]["narrative"],
        ).where(*where)
    ):
        if narrative:
            for path, part in located_parts(narrative):
                sources = list(part_targets(part, by_report[identity]))
                if sources:
                    yield identity, title, created_at, path, sources


def evidence_updates(session, research_id, report_id=None):
    """Check the exact direct citations of each edition, including reused readings."""
    from grammosaic.research.judgment_evolution import correction_cause, correction_scopes

    scopes = correction_scopes(session, research_id)
    if not scopes:
        return {}
    updates = defaultdict(dict)
    for identity, _, _, path, sources in cited_passages(session, research_id, report_id):
        # Judgment citations have their own question, version and reassessment history.
        direct = [item for item in sources if item.kind != "record"]
        if not direct:
            continue
        # A newly authored passage can still cite the same corrected original.
        for change, areas in scopes:
            if cause := correction_cause(change, areas, direct):
                updates[identity].setdefault(path, []).append(cause)
    return dict(updates)
