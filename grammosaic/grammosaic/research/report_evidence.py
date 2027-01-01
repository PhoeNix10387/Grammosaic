"""Locate direct evidence by its saved passage, apart from uses of a judgment."""

from collections import defaultdict

from sqlalchemy import func, or_, select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.objects import RecordTarget
from grammosaic.research.report_content import located_claims, located_parts, part_field
from grammosaic.research.report_products import report_blocks
from grammosaic.storage.workspace import ArtifactRow, ReportRow, TaskRow


def report_origin():
    """Only the turn that delivered a new draft can complete a missing question.

    An accepted proposal is delivered by the reader. Its originating task still
    owns the work for withdrawal, but cannot reinterpret a citation after review.
    """
    return (
        (TaskRow.id == ReportRow.payload["source_task_id"].as_string())
        & ReportRow.payload["proposal", "state"].as_string().is_(None)
        & (TaskRow.generation == ReportRow.payload["source_task_generation"].as_integer())
        & (TaskRow.research_id == ReportRow.research_id)
        & (func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False))
    )


def visible_report():
    """A draft or a progress snapshot never appears as a delivered report."""
    return ReportRow.payload["publication"].as_string() == "published"


def report_body_read(session, task_id, report_id):
    reading = ArtifactRow.payload["input"]["reading"].as_string()
    return session.scalar(
        select(ArtifactRow.ref)
        .where(
            ArtifactRow.task_id == task_id,
            ArtifactRow.payload["tool"].as_string() == "workspace.report.read",
            ArtifactRow.payload["status"].as_string() == "ok",
            ArtifactRow.payload["input"]["report_id"].as_string() == report_id,
            or_(reading.in_(["body", "details", "html"]), reading.is_(None)),
        )
        .limit(1)
    )


def _observation_key(target):
    ref = part_field(target, "source_record")
    return part_field(target, "id"), *(
        part_field(ref, key) for key in ("column_id", "object_key", "observation_id", "ordinal")
    )


def report_link_labels(materials):
    """Use the edition cited at publication, including each specific comparison."""
    frozen_records = {part_field(row, "id"): row for row in part_field(materials, "records", ())}
    run_titles, chart_titles = {}, {}
    source_titles = {}
    for item in part_field(materials, "evidence", ()):
        value = part_field(item, "value")
        tool = part_field(item, "tool")
        source = value.get("source") if isinstance(value, dict) else None
        # A passage can cite a chart without embedding a second copy of its data.
        if tool == "code.artifact" and isinstance(value, dict) and value.get("view_title"):
            chart_titles[value.get("run_id"), value.get("name")] = value["view_title"]
        for target in part_field(item, "workbench_objects", ()):
            key = part_field(target, "id"), part_field(target, "pointer")
            if part_field(target, "source_record") and (
                title := part_field(value, "observation_title")
            ):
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
            elif part_field(target, "kind") == "measurement" and source and source.get("title"):
                source_titles[key] = f"查看测量《{source['title']}》"
            elif tool == "research.history":
                source_titles[key] = "查看研究记录"
    for saved in part_field(materials, "code_artifacts", ()):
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
                title = part_field(frozen_records.get(target.id), "title", None)
                return f"查看原判断《{title}》" if title else "查看原判断"
            index = target.pointer.removeprefix("/key_comparisons/")
            comparisons = part_field(frozen_records.get(target.id), "key_comparisons") or ()
            if index.isdecimal() and int(index) < len(comparisons):
                scope = part_field(comparisons[int(index)], "scope", None)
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
    for use in part.get("judgment_uses", ()):
        yield RecordTarget(kind="record", id=use["record_id"])


def follows_adoption():
    """Project a flag with the preview, without transferring narrative or evidence bodies."""
    fields = func.json_tree(ReportRow.payload, "$.materials.narrative").table_valued("key", "value")
    return select(1).select_from(fields).where(
        fields.c.key == "scope_basis", fields.c.value == "current"
    ).correlate(ReportRow).exists()


def _cited_documents(session, research_id, report_id, *, current_only=False):
    """Read passage addresses and locations without the text, tables or evidence bodies."""
    from grammosaic.research.code_basis import array_fields

    row = ReportRow
    where = (
        row.research_id == research_id,
        row.id == report_id if report_id else visible_report(),
    )
    if current_only:
        where = (*where, follows_adoption())
    evidence = array_fields(
        row, "materials.evidence",
        {"ref": "reference", "targets": "workbench_objects", "quantity": "quantities[0].kind"},
    )
    for identity, title, created_at, blocks, items in session.execute(
        select(
            row.id,
            row.payload["title"].as_string(),
            row.payload["created_at"].as_string(),
            report_blocks(),
            evidence,
        ).where(*where)
    ):
        if blocks:
            targets = {
                item["ref"]: [RecordTarget.model_validate(t) for t in item["targets"] or ()]
                for item in items
            }
            contrasts = {i["ref"] for i in items if i["quantity"] == "sample_contrast"}
            yield identity, title, created_at, {"blocks": blocks}, targets, contrasts


def cited_passages(session, research_id, report_id=None):
    for identity, title, created_at, narrative, targets, _ in _cited_documents(
        session, research_id, report_id
    ):
        for path, part in located_parts(narrative):
            if sources := list(part_targets(part, targets)):
                yield identity, title, created_at, path, sources


def _scope_change(check, part, references, contrasts):
    """Only a single, explicit current fact has an unambiguous direct scope."""
    from grammosaic.research.judgment_state import ReviewCause

    if (
        part.get("scope_basis") != "current" or part.get("basis") != "program_fact"
        or part.get("judgment_uses") or part.get("result_refs") or part.get("comparison_refs")
    ):
        return None
    refs = set(part.get("evidence_refs", ()))
    if not refs or any(len(references.get(key, ())) != 1 for key in refs):
        return None
    target = references[min(refs)][0]
    if target.kind != "common_sample" or not target.sample_reading:
        return None
    if any(references[key][0] != target for key in refs):
        return None
    if target.sample_reading.estimate and not (refs & contrasts):
        return None

    key = f"{target.id}/{min(refs)}"
    try:
        missing = check(target)
    except (KeyError, ValueError, ConflictError, InvalidInputError, NotFoundError):
        return ReviewCause(
            id=key, kind="uncertain", source=target,
            reason="暂时无法核对原表所引的材料与当前采用范围。请检查所用问题和材料。",
        )
    if not missing:
        return None
    labels = "、".join(repr(label) for _, label in missing)
    return ReviewCause(
        id=key, kind="material", source=target,
        reason=f"当前采用范围已排除 {labels}。原表仍可核对，这个读数不能直接用于当前范围。",
    )


def check_sample_scope(session, research_id, materials, *, accepting=False):
    """Check on the same write transaction as the draft or the delivery."""
    from grammosaic.research.comparison_binding import category_check

    if not materials.narrative:
        return
    check = category_check(session, research_id)
    references = {item.reference: item.workbench_objects for item in materials.evidence}
    contrasts = {
        item.reference for item in materials.evidence
        if item.quantities and item.quantities[0].kind == "sample_contrast"
    }
    for path, part in located_claims(materials.narrative):
        if issue := _scope_change(check, part, references, contrasts):
            if accepting:
                raise ConflictError(f"{path}: {issue.reason}请核对后再接受修订。")
            raise InvalidInputError(
                f"{path}: {issue.reason} Cite the current sample or revise the prose to describe "
                "the original sample with scope_basis='frozen'."
            )


def evidence_updates(session, research_id, report_id=None, *, current=None):
    """Check the exact direct citations of each edition, including reused readings."""
    from grammosaic.research.comparison_binding import category_check
    from grammosaic.research.judgment_evolution import correction_cause, correction_scopes

    scopes = correction_scopes(session, research_id)
    if not scopes and current is False:
        return {}
    check = category_check(session, research_id)
    updates = defaultdict(dict)
    documents = _cited_documents(
        session, research_id, report_id, current_only=not scopes and current is None
    )
    for identity, _, _, narrative, targets, contrasts in documents:
        for path, part in located_parts(narrative):
            if issue := _scope_change(check, part, targets, contrasts):
                updates[identity].setdefault(path, []).append(issue)
            if not scopes:
                continue
            # Judgments have their own question, version and reassessment history.
            direct = [t for t in part_targets(part, targets) if t.kind != "record"]
            if direct:
                for change, areas in scopes:
                    if cause := correction_cause(change, areas, direct):
                        updates[identity].setdefault(path, []).append(cause)
    return dict(updates)
