"""Read the report atomically bound to the latest completed research mandate."""

from typing import Literal

from pydantic import ConfigDict, Field
from sqlalchemy import JSON, func, select

from grammosaic.app.storage import (
    CodeRunRow,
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


class DeliveryArtifact(Model):
    label: str
    target: PathTarget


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


def _code_directory(session, research_id):
    paths = {
        "status": "status",
        "title": "title",
        "created": "created_at",
        "execution_task": "execution_origin.task_id",
        "origin_task": "origin.task_id",
        "source_task": "source_task",
        "context_task": "task_context.task_id",
        "artifacts": "artifacts",
        "replacements": "artifact_replacements",
    }
    # Strip potentially large execution inputs once before inspecting output names.
    rows = (
        select(
            CodeRunRow.id,
            func.json_extract(
                CodeRunRow.payload, *["$." + path for path in paths.values()]
            ).label("metadata"),
        )
        .where(CodeRunRow.research_id == research_id)
        .cte("code_directory")
        .prefix_with("MATERIALIZED")
    )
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
    charts = (
        select(func.json_group_array(func.json_object(
            "name", name,
            "title", func.coalesce(func.json_extract(output.c.value, "$.view.title"), fields["title"]),
            "prior_run", func.json_extract(output.c.value, "$.view.replaces.run_id"),
            "prior_name", func.json_extract(output.c.value, "$.view.replaces.artifact_name"),
        ), type_=JSON))
        .select_from(output).where(
            (func.json_type(output.c.value, "$.view") == "object")
            | (func.json_type(output.c.value, "$.pairing_counts") == "object"), current_output
        ).correlate(rows).scalar_subquery()
    )
    has_outputs = select(1).select_from(output).where(current_output).correlate(rows).exists()
    return session.execute(
        select(rows.c.id, task, fields["title"], charts, has_outputs)
        .where(fields["status"] == "succeeded", task.is_not(None))
        .order_by(fields["created"], rows.c.id)
    )


def task_products(session, research, visualization_deliveries=None):
    """Batch committed work for each turn, with exact targets and no tool-response bodies."""
    from grammosaic.app.relationships.assistance import PUBLISHED_RESULT_STATUSES
    from grammosaic.app.reports import visible_report
    from grammosaic.research.activities import operation_outputs

    research_id = research.id
    products = {}

    def add(task, label, kind, identity, artifact_name=None):
        if task and label:
            value = DeliveryArtifact(
                label=label, target=PathTarget(kind=kind, id=identity, artifact_name=artifact_name)
            )
            products.setdefault(task, {})[(kind, identity, artifact_name)] = value

    for identity, task, title in session.execute(
        select(
            ReportRow.id,
            ReportRow.payload["source_task_id"].as_string(),
            ReportRow.payload["title"].as_string(),
        ).where(ReportRow.research_id == research_id, visible_report())
    ):
        add(task, title, "report", identity)

    def origin(model):
        return func.coalesce(
            model.payload["execution_origin"]["task_id"].as_string(),
            model.payload["origin"]["task_id"].as_string(),
            model.payload["source_task"].as_string(),
        )

    code_owners = {}
    charts = {}
    revised = set()
    fallbacks = {}
    for run_id, task, title, views, has_current in _code_directory(session, research_id):
        code_owners[run_id] = task
        if has_current:
            fallbacks[task] = (run_id, title)
        for view in views or []:
            charts[(run_id, view["name"])] = (task, view["title"])
            if view["prior_run"] and view["prior_name"]:
                revised.add((view["prior_run"], view["prior_name"]))
    for (run_id, name), (task, title) in charts.items():
        if (run_id, name) not in revised:
            add(task, title, "code", run_id, name)

    for identity, task, title in session.execute(
        select(
            VisualizationRow.id, origin(VisualizationRow),
            VisualizationRow.payload["title"].as_string(),
        ).where(VisualizationRow.research_id == research_id, origin(VisualizationRow).is_not(None))
    ):
        add(task, title, "visualization", identity)

    if visualization_deliveries is None:
        delivery = TaskRow.payload["visualization_delivery"]
        visualization_deliveries = dict(session.execute(
            select(TaskRow.id, delivery["items"]).where(
                TaskRow.research_id == research_id,
                delivery["generation"].as_integer() == TaskRow.generation,
            )
        ).all())
    for task, items in visualization_deliveries.items():
        for item in items:
            product = DeliveryArtifact.model_validate(item)
            target = product.target
            products.setdefault(task, {}).pop(("visualization", target.id, None), None)
            key = ("visualization", target.id, target.visualization_reading.model_dump_json())
            products[task][key] = product
    for identity, task, question in session.execute(
        select(
            RelationshipJobRow.id, origin(RelationshipJobRow),
            RelationshipJobRow.payload["question"].as_string(),
        ).join(RelationshipResultRow, RelationshipResultRow.run_id == RelationshipJobRow.id)
        .where(
            RelationshipJobRow.research_id == research_id,
            RelationshipJobRow.status.in_(PUBLISHED_RESULT_STATUSES),
            origin(RelationshipJobRow).is_not(None),
        )
    ):
        add(task, question or "分析结果", "job", identity)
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
    for task, (run_id, title) in fallbacks.items():
        if task not in products:
            add(task, title, "code", run_id)

    # A host continuation inherits work from the actual turn it continues.
    # Ordinary user follow-ups and independent reviewers have separate deliveries.
    context = TaskRow.payload["session_context"]
    continuations = dict(session.execute(
        select(TaskRow.id, context["continuation_from"]["task_id"].as_string()).where(
            TaskRow.research_id == research_id,
            context["source"].as_string() == "host_continuation",
            context["continuation_from"]["reason"].as_string().in_(
                ["background_work", "background_delivery"]
            ),
        )
    ).all())
    for task in continuations:
        parent = continuations[task]
        seen = {task}
        while parent and parent not in seen:
            seen.add(parent)
            for key, value in products.get(parent, {}).items():
                products.setdefault(task, {}).setdefault(key, value)
            parent = continuations.get(parent)
    return {task: list(values.values()) for task, values in products.items()}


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
                .join(RelationshipJobRow, RelationshipJobRow.id == RelationshipResultRow.run_id)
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
