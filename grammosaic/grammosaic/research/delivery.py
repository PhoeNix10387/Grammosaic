"""Read the report atomically bound to the latest completed research mandate."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import unquote

from markdown_it import MarkdownIt

from pydantic import ConfigDict, Field
from sqlalchemy import JSON, case, func, select
from sqlalchemy.orm import aliased

from grammosaic.app.relationships.published import published_result_binding
from grammosaic.app.storage import (
    CodeRunRow,
    MemoryRow,
    PreparationRow,
    RelationshipJobRow,
    RelationshipResultRow,
    ReportRow,
    TaskRow,
    VisualizationRow,
)
from grammosaic.errors import ConflictError
from grammosaic.platform.contracts import Model
from grammosaic.research.memory_contracts import ClosureReview
from grammosaic.research.objects import VisualizationReference
from grammosaic.research.path import PathTarget
from grammosaic.research.records import read_records


class GroupProgress(Model):
    baseline_readable: bool
    result_ids: list[str]
    total: int
    presented_at: str
    read_version: str


class DeliveryArtifact(Model):
    label: str
    target: PathTarget
    artifact_category: Literal["figure", "table", "work"] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    comparison_progress: GroupProgress | None = Field(default=None, exclude_if=lambda value: value is None)


def visualization_delivery(artifact):
    """Project a successful explicit delivery alongside its saved receipt."""
    if not artifact or artifact.get("status") != "ok" or not artifact.get("result_ref"):
        return None
    tool = artifact["tool"]
    if tool not in {"workspace.visualize", "workspace.visualization.read"}:
        return None
    value = artifact["data"]["value"]
    if tool == "workspace.visualize":
        title, selection = value["title"], value["reference"]
    elif value.get("deliver") is True:
        title, selection = value["value"]["title"], value["request"]
    else:
        return None
    reference = VisualizationReference.model_validate(selection)
    mode = {"map": "地图", "phylogeny": "谱系", "linked": "地图与谱系"}.get(reference.reading)
    return DeliveryArtifact(
        label=f"{title} · {mode}" if mode else title,
        target=PathTarget(
            kind="visualization", id=reference.visualization_id, visualization_reading=reference,
        ),
    ).model_dump(mode="json")


def _code_directory(
    session, research_id, *, require_task=True, include_readable_files=False, run_ids=None
):
    paths = {
        "status": "status",
        "title": "title",
        "created": "created_at",
        "execution_task": "execution_origin.task_id",
        "origin_task": "origin.task_id",
        "source_task": "source_task",
        "context_task": "task_context.task_id",
        "context_generation": "task_context.generation",
        "artifacts": "artifacts",
        "replacements": "artifact_replacements",
    }
    # Strip potentially large execution inputs once before inspecting output names.
    query = select(
        CodeRunRow.id,
        func.json_extract(
            CodeRunRow.payload, *["$." + path for path in paths.values()]
        ).label("metadata"),
    ).where(CodeRunRow.research_id == research_id)
    if run_ids is not None:
        query = query.where(CodeRunRow.id.in_(run_ids))
    rows = query.cte("code_directory").prefix_with("MATERIALIZED")
    fields = {
        key: func.json_extract(rows.c.metadata, f"$[{index}]")
        for index, key in enumerate(paths)
    }
    task = func.coalesce(
        fields["execution_task"], fields["origin_task"], fields["source_task"],
        fields["context_task"],
    )
    output = func.json_each(fields["artifacts"]).table_valued("value")
    replacements = func.json_each(fields["replacements"]).table_valued("key")
    name = func.json_extract(output.c.value, "$.name")
    current_output = ~(
        select(1).select_from(replacements).where(replacements.c.key == name)
        .correlate(rows, output).exists()
    )
    view = func.json_type(output.c.value, "$.view") == "object"
    pairing = func.json_type(output.c.value, "$.pairing_counts") == "object"
    media_type = func.json_extract(output.c.value, "$.media_type")
    readable = view | pairing
    if include_readable_files:
        readable |= (media_type == "text/csv") | media_type.like("image/%")
    title = func.coalesce(func.json_extract(output.c.value, "$.view.title"), fields["title"])
    artifacts = (
        select(func.json_group_array(func.json_object(
            "name", name,
            "url", func.json_extract(output.c.value, "$.url"),
            "title", title,
            "typed", func.coalesce(view | pairing, False),
            "category", case((view | media_type.like("image/%"), "figure"),
                             (media_type == "text/csv", "table"), else_="work"),
            "size", func.json_extract(output.c.value, "$.size"),
            "invalid", func.json_extract(output.c.value, "$.view_error"),
            "prior_run", func.json_extract(output.c.value, "$.view.replaces.run_id"),
            "prior_name", func.json_extract(output.c.value, "$.view.replaces.artifact_name"),
        ), type_=JSON))
        .select_from(output).where(readable, current_output).correlate(rows).scalar_subquery()
    )
    has_outputs = select(1).select_from(output).where(current_output).correlate(rows).exists()
    return session.execute(
        select(
            rows.c.id, task, fields["title"], artifacts, has_outputs, fields["context_generation"],
        )
        .where(fields["status"] == "succeeded", *([task.is_not(None)] if require_task else []))
        .order_by(fields["created"], rows.c.id)
    )


_PRIVATE_OUTPUT_DIRECTORIES = frozenset({"internal", "scratch", "tmp"})


def _code_product_label(artifact):
    if artifact["invalid"] or artifact["size"] == 0:
        return None
    path = PurePosixPath(artifact["name"])
    if any(part.startswith(".") for part in path.parts) or any(
        part.casefold() in _PRIVATE_OUTPUT_DIRECTORIES for part in path.parts[:-1]
    ):
        return None
    return artifact["title"] if artifact["typed"] else path.stem.replace("_", " ")


def saved_visualization_readings(session, research_id):
    delivery = TaskRow.payload["visualization_delivery"]
    return dict(session.execute(
        select(TaskRow.id, delivery["items"]).where(
            TaskRow.research_id == research_id,
            delivery["generation"].as_integer() == TaskRow.generation,
        )
    ).all())


_PROSE = MarkdownIt("commonmark", {"html": False}).enable("table")


@dataclass
class ResearchDeliveries:
    by_task: dict[str, list[DeliveryArtifact]]
    files_by_url: dict[str, PathTarget]

    def reply_links(self, text):
        """Bind Markdown file citations without attributing earlier work to this reply."""
        if not text or "/files/" not in text or not self.files_by_url:
            return {}
        links = {}
        for block in _PROSE.parse(text):
            for token in block.children or ():
                if token.type != "link_open":
                    continue
                href = unquote(token.attrGet("href") or "")
                # Invisible characters sometimes precede a pasted path. Keep the
                # rendered spelling as the key; resolve only an exact known original.
                if target := self.files_by_url.get(href.lstrip("\u200b\ufeff")):
                    links[href] = target
        return links


def research_deliveries(session, research, visualization_deliveries=None):
    """Batch committed work for each turn, with exact targets and no tool-response bodies."""
    from grammosaic.app.reports import visible_report
    from grammosaic.research.activities import operation_outputs

    research_id = research.id
    products = {}
    tasks = {
        identity: (withdrawn, threshold, generation)
        for identity, withdrawn, threshold, generation in session.execute(select(
            TaskRow.id,
            TaskRow.payload["withdrawn"].as_boolean(),
            TaskRow.payload["withdrawn_from_generation"].as_integer(),
            TaskRow.generation,
        ).where(TaskRow.research_id == research_id))
    }

    def current_task(task, generation):
        withdrawn, threshold, _ = tasks.get(task, (False, None, None))
        return not withdrawn and (
            threshold is None or (generation is not None and generation < threshold)
        )

    def add(task, label, kind, identity, artifact_name=None, *, result_id=None, generation=None, artifact_category=None):
        if task and label and current_task(task, generation):
            value = DeliveryArtifact(
                label=label, artifact_category=artifact_category,
                target=PathTarget(
                    kind=kind, id=identity, artifact_name=artifact_name, result_id=result_id,
                ),
            )
            products.setdefault(task, {})[(kind, identity, artifact_name)] = value

    for identity, task, title, generation in session.execute(
        select(
            ReportRow.id,
            ReportRow.payload["source_task_id"].as_string(),
            ReportRow.payload["title"].as_string(),
            ReportRow.payload["source_task_generation"].as_integer(),
        ).where(ReportRow.research_id == research_id, visible_report())
    ):
        add(task, title, "report", identity, generation=generation)

    def origin(model):
        return func.coalesce(
            model.payload["execution_origin"]["task_id"].as_string(),
            model.payload["origin"]["task_id"].as_string(),
            model.payload["source_task"].as_string(),
            model.payload["task_context"]["task_id"].as_string(),
        )

    def origin_generation(model):
        return func.coalesce(
            model.payload["source_task_generation"].as_integer(),
            model.payload["task_context"]["generation"].as_integer(),
            model.payload["origin"]["generation"].as_integer(),
        )

    code_owners = {}
    code_products = {}
    files_by_url = {}
    revised = set()
    for run_id, task, _, artifacts, _, generation in _code_directory(
        session, research_id, require_task=False, include_readable_files=True,
    ):
        if not current_task(task, generation):
            continue
        code_owners[run_id] = task
        for artifact in artifacts or []:
            if label := _code_product_label(artifact):
                code_products[(run_id, artifact["name"])] = (task, label, generation, artifact["category"])
                if artifact["url"]:
                    files_by_url[unquote(artifact["url"])] = PathTarget(
                        kind="code", id=run_id, artifact_name=artifact["name"],
                    )
                if artifact["prior_run"] and artifact["prior_name"]:
                    revised.add((artifact["prior_run"], artifact["prior_name"]))
    for (run_id, name), (task, title, generation, category) in code_products.items():
        if (run_id, name) not in revised:
            add(task, title, "code", run_id, name, generation=generation, artifact_category=category)

    # A revised finding can cite a figure created in a different turn.
    for task, targets in session.execute(
        select(MemoryRow.payload["source_task"].as_string(), MemoryRow.payload["targets"])
        .where(MemoryRow.research_id == research_id,
               MemoryRow.payload["record_type"].as_string() == "finding",
               MemoryRow.payload["supersedes"].as_string().is_not(None))
    ):
        for target in targets or []:
            key = (target.get("id"), target.get("artifact_name"))
            if target.get("kind") == "code" and key in code_products and key not in revised:
                _, title, _, category = code_products[key]
                add(task, title, "code", *key, artifact_category=category)

    local_visualizations = set()
    for identity, task, title, generation in session.execute(
        select(
            VisualizationRow.id, origin(VisualizationRow),
            VisualizationRow.payload["title"].as_string(),
            origin_generation(VisualizationRow),
        ).where(VisualizationRow.research_id == research_id)
    ):
        if not current_task(task, generation):
            continue
        local_visualizations.add(identity)
        add(task, title, "visualization", identity, generation=generation)

    if visualization_deliveries is None:
        visualization_deliveries = saved_visualization_readings(session, research_id)
    for task, items in visualization_deliveries.items():
        if task not in tasks or not current_task(task, tasks[task][2]):
            continue
        for item in items:
            product = DeliveryArtifact.model_validate(item)
            target = product.target
            if (target.kind != "visualization" or target.id not in local_visualizations
                    or target.visualization_reading is None):
                continue
            products.setdefault(task, {}).pop(("visualization", target.id, None), None)
            key = ("visualization", target.id, target.visualization_reading.model_dump_json())
            products[task][key] = product
    # The task explaining a saved result can differ from the task that started the fit.
    by_result = {}
    for delegation in research.payload.get("delegations", []):
        ref = delegation.get("result") or {}
        if delegation.get("deliverable") == "analysis_result" and ref.get("kind") == "result" and ref.get("result_handle"):
            by_result.setdefault(ref["result_handle"], []).append(delegation)
    job = RelationshipJobRow
    result = RelationshipResultRow
    group_owners = {
        d["preparation_job_id"]: d for d in research.payload.get("delegations", [])
        if d.get("preparation_job_id") and d.get("comparison_plan") and d.get("comparison_alternatives")
    }
    saved_results = {}
    for run_id, task, generation, question, handle, created in session.execute(
        select(job.id, origin(job), origin_generation(job), job.payload["question"].as_string(),
               result.id, job.payload["created_at"].as_string())
        .join(result, published_result_binding())
        .where(
            job.research_id == research_id,
            True if group_owners else (origin(job).is_not(None) | result.id.in_(by_result)),
        )
    ):
        if not current_task(task, generation):
            continue
        saved_results[run_id] = (handle, created)
        add(task, question or "分析结果", "job", run_id, result_id=handle, generation=generation)
        for delegation in by_result.get(handle, []):
            label = (delegation.get("plan") or {}).get("title") or question or "分析结果"
            add(delegation.get("task_id"), label, "job", run_id, result_id=handle)
    if group_owners:
        preparations = session.execute(select(
            PreparationRow.id, PreparationRow.payload["comparison_input_job_ids"]
        ).where(PreparationRow.research_id == research_id, PreparationRow.id.in_(group_owners))).all()
        input_ids = {identity for _, inputs in preparations for identity in inputs or []}
        run = aliased(RelationshipJobRow)
        member_jobs = {
            input_id: (run_id, status or input_status, stage, generation)
            for input_id, input_status, run_id, status, stage, generation in session.execute(select(
                job.id, job.status, run.id, run.status,
                run.payload["postprocessing_stage"].as_string(), run.generation,
            ).outerjoin(run, (run.id == job.payload["run_job_id"].as_string())
                        & (run.research_id == job.research_id)
                        & (run.payload["input_job_id"].as_string() == job.id))
              .where(job.research_id == research_id, job.kind == "input", job.id.in_(input_ids)))
        }
        for prep, inputs in preparations:
            bound_jobs = [member_jobs.get(identity, (None, "pending", None, None)) for identity in inputs or []]
            members = [saved_results.get(run_id) for run_id, *_ in bound_jobs]
            available = [item for item in members if item]
            if not available:
                continue
            group = group_owners[prep]
            product = DeliveryArtifact(
                label="查看共同样本比较图",
                target=PathTarget(kind="comparison_group", id=prep),
                comparison_progress=GroupProgress(
                    baseline_readable=members[0] is not None,
                    result_ids=[identity for identity, _ in available],
                    total=2 + len(group["comparison_alternatives"]),
                    presented_at=max(created for _, created in available),
                    read_version=sha256("|".join(
                        f"{run_id or ''}:{generation or 0}:{status}:{stage == 'loo'}:{member[0] if member else ''}"
                        for (run_id, status, stage, generation), member in zip(bound_jobs, members, strict=True)
                    ).encode()).hexdigest(),
                ),
            )
            for task in (group.get("source_task_id"), group.get("task_id")):
                if task:
                    products.setdefault(task, {})[("comparison_group", prep, None)] = product
    plans = {plan["id"]: plan for plan in research.payload.get("plans", [])}
    materials = {item["id"]: item["name"] for item in research.payload.get("materials", [])}
    for task, kind, identity in operation_outputs(session, research, code_owners):
        label = materials[identity] if kind == "material" else plans[identity]["title"]
        add(task, label, kind, identity)
    plan_preparations = {
        plan["preparation_job_id"]: plan["title"]
        for plan in plans.values() if plan.get("preparation_job_id")
    }
    if plan_preparations:
        for identity, task in session.execute(
            select(PreparationRow.id, origin(PreparationRow)).where(
                PreparationRow.research_id == research_id, PreparationRow.status == "ready",
                PreparationRow.id.in_(plan_preparations),
            )
        ):
            add(task, plan_preparations[identity] + " · 准备资料", "preparation", identity)
    # A host continuation inherits work from the actual turn it continues.
    # Ordinary user follow-ups and independent reviewers have separate deliveries.
    context = TaskRow.payload["session_context"]
    continuations = {task: parent for task, parent, generation in session.execute(
        select(
            TaskRow.id,
            context["continuation_from"]["task_id"].as_string(),
            context["continuation_from"]["generation"].as_integer(),
        ).where(
            TaskRow.research_id == research_id,
            context["source"].as_string() == "host_continuation",
            context["continuation_from"]["reason"].as_string().in_(
                ["background_work", "background_delivery"]
            ),
        )
    ) if (
        parent in tasks and current_task(parent, generation) and current_task(task, tasks[task][2])
    )}
    for task in continuations:
        parent = continuations[task]
        seen = {task}
        while parent and parent not in seen:
            seen.add(parent)
            for key, value in products.get(parent, {}).items():
                if key[0] == "comparison_group":
                    continue
                products.setdefault(task, {}).setdefault(key, value)
            parent = continuations.get(parent)
    return ResearchDeliveries({task: list(values.values()) for task, values in products.items()}, files_by_url)


class LaterSavedReport(Model):
    """A later published report that is separate from the mandate's delivery."""

    id: str
    title: str
    created_at: str


class ReportDelivery(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    research_id: str
    delegation_id: str
    report_id: str
    title: str
    created_at: str
    closure_record_id: str | None
    closure: ClosureReview | None
    closure_status: Literal["active", "needs_review", "superseded", "retired", "unavailable"]
    replacement_record_id: str | None
    artifacts: list[DeliveryArtifact] = Field(default_factory=list)
    latest_report: LaterSavedReport | None = Field(
        default=None,
        description="Latest published report saved after the bound delivery in this research; "
        "does not inherit the delivery mandate, closure, or final-delivery status.",
    )


def read(service, owner, research_id):
    from grammosaic.app.reports import visible_report

    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        mandates = [
            d for d in research.payload.get("delegations", []) if d["deliverable"] == "research"
        ]
        latest = max(mandates, key=lambda d: d["created_at"], default=None)
        if latest is None or latest["status"] != "completed":
            return None
        projected = session.execute(
            select(
                ReportRow.id,
                ReportRow.payload["title"].as_string(),
                ReportRow.payload["created_at"].as_string(),
                ReportRow.payload["materials"]["closure_record_id"].as_string(),
                ReportRow.payload["materials"]["results"],
            ).where(
                ReportRow.research_id == research_id,
                ReportRow.payload["final_for_delegation_id"].as_string() == latest["id"],
                visible_report(),
            )
        ).one_or_none()
        if projected is None:
            return None
        report_id, title, created_at, closure_id, results = projected
        # Report revisions published independently never replace the bound delivery.
        later_report = session.execute(
            select(
                ReportRow.id,
                ReportRow.payload["title"].as_string(),
                ReportRow.payload["created_at"].as_string(),
            )
            .where(
                ReportRow.research_id == research_id,
                ReportRow.payload["created_at"].as_string() > created_at,
                visible_report(),
            )
            .order_by(ReportRow.payload["created_at"].as_string().desc(), ReportRow.id.desc())
            .limit(1)
        ).first()
        records = func.json_each(ReportRow.payload, "$.materials.records").table_valued(
            "value", joins_implicitly=True
        )
        saved_closure = session.scalar(
            select(func.json_extract(records.c.value, "$.closure_review", type_=JSON))
            .select_from(ReportRow, records)
            .where(
                ReportRow.id == report_id, func.json_extract(records.c.value, "$.id") == closure_id
            )
        )
        current = next((r for r in read_records(session, research) if r.id == closure_id), None)
        status = (
            ("retired" if current.action == "retire" else current.status)
            if current
            else "unavailable"
        )
        artifacts = []
        seen = set()

        def add(label, target):
            key = (target.kind, target.id, target.artifact_name)
            if key not in seen:
                seen.add(key)
                artifacts.append(DeliveryArtifact(label=label, target=target))

        findings = func.json_each(ReportRow.payload, "$.materials.narrative.findings").table_valued(
            "value", joins_implicitly=True
        )
        cited = func.json_each(findings.c.value, "$.artifacts").table_valued(
            "value", joins_implicitly=True
        )
        citations = session.execute(
            select(
                func.json_extract(cited.c.value, "$.run_id"),
                func.json_extract(cited.c.value, "$.name"),
                func.json_extract(cited.c.value, "$.caption"),
            )
            .select_from(ReportRow, findings, cited)
            .where(ReportRow.id == report_id)
        )
        for run_id, name, caption in citations:
            if session.scalar(
                select(CodeRunRow.id).where(
                    CodeRunRow.id == run_id, CodeRunRow.research_id == research_id
                )
            ):
                add(caption or name, PathTarget(kind="code", id=run_id, artifact_name=name))
        for result in results or []:
            original = session.execute(
                select(
                    RelationshipResultRow.run_id,
                    RelationshipResultRow.payload["input_id"].as_string(),
                    RelationshipResultRow.payload["content_result_id"].as_string(),
                )
                .join(RelationshipJobRow, published_result_binding())
                .where(
                    RelationshipResultRow.id == result["result_handle"],
                    RelationshipJobRow.research_id == research_id,
                )
            ).first()
            if original is None:
                continue
            run_id, input_id, content_id = original
            if input_id != result["input_id"] or content_id != result["content_result_id"]:
                raise ConflictError("报告引用与原结果输入身份不一致")
            add("原分析结果", PathTarget(kind="job", id=run_id))
        return ReportDelivery(
            research_id=research_id,
            delegation_id=latest["id"],
            report_id=report_id,
            title=title,
            created_at=created_at,
            closure_record_id=closure_id,
            closure=ClosureReview.model_validate(saved_closure) if saved_closure else None,
            closure_status=status,
            replacement_record_id=current.superseded_by if current else None,
            artifacts=artifacts,
            latest_report=(
                LaterSavedReport(
                    id=later_report[0], title=later_report[1], created_at=later_report[2]
                )
                if later_report
                else None
            ),
        )
