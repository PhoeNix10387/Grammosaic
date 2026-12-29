"""Bind deliveries to their actual replies, reports and saved editions."""

import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import unquote

from pydantic import ConfigDict, Field
from sqlalchemy import JSON, case, func, select

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.platform.prose import reply_citations
from grammosaic.research.memory_contracts import ClosureReview
from grammosaic.research.objects import VisualizationReference
from grammosaic.research.path import PathTarget
from grammosaic.research.records import read_records
from grammosaic.research.report_editions import ReportEditionRef
from grammosaic.research.report_evidence import visible_report
from grammosaic.storage.workspace import (
    CodeRunRow,
    EventRow,
    MemoryRow,
    ReportRow,
    TaskRow,
    VisualizationRow,
)

TABLE_MEDIA_TYPES = (
    "text/csv",
    "text/tab-separated-values",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)


class DeliveryArtifact(Model):
    label: str
    target: PathTarget
    edition: ReportEditionRef | None = Field(default=None, exclude_if=lambda v: v is None)
    artifact_category: Literal["figure", "table", "work"] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )


class ReplyReference(Model):
    task_id: str
    generation: int = Field(ge=1)


class ReplyDelivery(ReplyReference):
    research_id: str
    delegation_id: str
    created_at: str
    artifacts: list[DeliveryArtifact]


def visualization_delivery_key(item):
    """A saved view has one location per scope and selection, independent of its caption."""
    reading = dict(item["target"]["visualization_reading"])
    reading.pop("selection_label", None)
    for key in ("object_keys", "site_indices"):
        if reading.get(key):
            reading[key] = sorted(reading[key])
    return json.dumps(reading, sort_keys=True)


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
    mode = {
        "map": "地图", "phylogeny": "谱系", "linked": "地图与谱系",
        "missing": "缺失", "sample": "共同样本",
    }.get(reference.reading)
    focus = reference.selection_label
    if not focus and reference.missing_pattern is not None:
        focus = "所选缺失组合" if reference.missing_pattern else "共同可用的记录"
    if not focus and reference.coverage:
        focus = "所选覆盖组"
    if not focus and reference.object_keys:
        focus = f"已选 {len(reference.object_keys)} 个对象"
    return DeliveryArtifact(
        label="｜".join(dict.fromkeys(part for part in (mode, focus, title) if part)),
        target=PathTarget(
            kind="visualization",
            id=reference.visualization_id,
            visualization_reading=reference,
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
    typed = view | pairing | (func.json_type(output.c.value, "$.science") == "object")
    table = media_type.in_(TABLE_MEDIA_TYPES)
    readable = typed
    if include_readable_files:
        readable |= table | media_type.like("image/%")
    title = func.coalesce(
        func.json_extract(output.c.value, "$.view.title"),
        func.json_extract(output.c.value, "$.science.title"),
        fields["title"],
    )
    artifacts = (
        select(
            func.json_group_array(
                func.json_object(
                    "name",
                    name,
                    "url",
                    func.json_extract(output.c.value, "$.url"),
                    "title",
                    title,
                    "typed",
                    func.coalesce(typed, False),
                    "category",
                    case(
                        (view | media_type.like("image/%"), "figure"),
                        (table, "table"),
                        else_="work",
                    ),
                    "size",
                    func.json_extract(output.c.value, "$.size"),
                    "invalid",
                    func.json_extract(output.c.value, "$.view_error"),
                    "prior_run",
                    func.json_extract(output.c.value, "$.view.replaces.run_id"),
                    "prior_name",
                    func.json_extract(output.c.value, "$.view.replaces.artifact_name"),
                ),
                type_=JSON,
            )
        )
        .select_from(output)
        .where(readable, current_output)
        .correlate(rows)
        .scalar_subquery()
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


def visible_output_name(name):
    path = PurePosixPath(name)
    return not any(part.startswith(".") for part in path.parts) and not any(
        part.casefold() in _PRIVATE_OUTPUT_DIRECTORIES for part in path.parts[:-1]
    )


def _code_product_label(artifact):
    if artifact["invalid"] or artifact["size"] == 0 or not visible_output_name(artifact["name"]):
        return None
    if artifact["typed"]:
        return artifact["title"]
    return PurePosixPath(artifact["name"]).stem.replace("_", " ")


def saved_visualization_readings(session, research_id):
    delivery = TaskRow.payload["visualization_delivery"]
    return dict(session.execute(
        select(TaskRow.id, delivery["items"]).where(
            TaskRow.research_id == research_id,
            delivery["generation"].as_integer() == TaskRow.generation,
        )
    ).all())


def _current_task(tasks, task, generation):
    row = tasks.get(task)
    if row is None:
        return True
    return not row.withdrawn and (
        row.threshold is None or (generation is not None and generation < row.threshold)
    )


def cited_script_runs(session, research_id, result):
    """Resolve links as for the workbench, looking up only runs named in this reply."""
    text = result.get("text") or ""
    if not text or "[" not in text:
        return []
    files = {}
    if "/files/" in text:
        prefix = f"/api/researches/{research_id}/code-runs/"
        candidates = set()
        for link, _ in reply_citations(text):
            url = link.lstrip("\u200b\ufeff")
            if url.startswith(prefix):
                run, marker, _ = url[len(prefix):].partition("/files/")
                if run and marker and "/" not in run:
                    candidates.add(run)
        if candidates:
            outputs = list(_code_directory(
                session, research_id, require_task=False, include_readable_files=True,
                run_ids=candidates,
            ))
            origins = delivery_origins(session, research_id, task_ids={row[1] for row in outputs})
            for run, task, _, artifacts, _, generation in outputs:
                if not _current_task(origins, task, generation):
                    continue
                for item in artifacts or []:
                    if item["url"] and _code_product_label(item):
                        files[unquote(item["url"])] = PathTarget(
                            kind="code", id=run, artifact_name=item["name"],
                        )
    products = ResearchDeliveries({}, files)._product_references(result)
    return sorted({identity for kind, identity, _ in products if kind == "code"})


@dataclass
class ResearchDeliveries:
    by_task: dict[str, list[DeliveryArtifact]]
    files_by_url: dict[str, PathTarget]

    def reply_links(self, text):
        """Bind Markdown file citations without attributing earlier work to this reply."""
        if not text or "/files/" not in text or not self.files_by_url:
            return {}
        links = {}
        for href, _ in reply_citations(text):
            # Invisible characters sometimes precede a pasted path. Keep the
            # rendered spelling as the key; resolve only an exact known original.
            original = href.lstrip("\u200b\ufeff").removesuffix("#download")
            if target := self.files_by_url.get(original):
                links[href] = target
        return links

    def _product_references(self, result):
        text = result.get("text") or ""
        links = {
            **self.reply_links(text),
            **(result.get("inline_links") or result.get("reply_links") or {}),
        }
        cited = set()
        for href, _ in reply_citations(text):
            if href not in links:
                continue
            link = PathTarget.model_validate(links[href])
            target = link.location if link.kind == "evidence" else link
            if target and target.kind in {"code", "visualization"}:
                cited.add((target.kind, target.id, target.artifact_name))
        return cited


    def requested_products(self, kinds, tasks, result, *, stages=(), narrative=None):
        """Resolve actual handoffs before falling back to unambiguous new work."""
        # A report can use additional diagnostic tables. Keep the table already
        # handed to the researcher even if the report also cites those diagnostics.
        citations = [self._product_references(result)]
        citations.extend(self._product_references(stage) for stage in stages)
        if narrative:
            report_items = set()
            for finding in narrative.get("findings", []):
                for item in finding.get("artifacts", []):
                    report_items.add(("code", item["run_id"], item["name"]))
                for figure in finding.get("visualizations", []):
                    report_items.add(("visualization", figure["visualization_id"], None))
            citations.append(report_items)
        available, produced = {}, {}
        for owner, items in self.by_task.items():
            for item in items:
                target = item.target
                kind = "figure" if target.kind == "visualization" else item.artifact_category
                if kind not in {"figure", "table"}:
                    continue
                key = (target.kind, target.id, target.artifact_name)
                available[key] = (kind, item)
                if owner in tasks:
                    produced.setdefault(kind, {})[key] = item
        chosen = []
        for kind in kinds:
            matches = {}
            for cited in citations:
                matches = {
                    key: item for key, (category, item) in available.items()
                    if key in cited and category == kind
                }
                if matches or cited - available.keys():
                    break
            else:
                candidates = produced.get(kind, {})
                if len(candidates) == 1:
                    matches = candidates
            if not matches:
                raise InvalidInputError(
                    f"The requested {kind} is missing or ambiguous. Link the exact saved "
                    f"{kind} in this answer. A withdrawn or replaced edition cannot stand "
                    "in for a current product."
                )
            chosen.extend(matches.values())
        return chosen


def delivery_origins(session, research_id, *, task_ids=None):
    """One projection of lineage for activities, withdrawals and background handoffs."""
    context = TaskRow.payload["session_context"]
    follow = context["continuation_from"]
    background = (context["source"].as_string() == "host_continuation") & (
        follow["reason"].as_string().in_(["background_work", "background_delivery"])
    )
    query = select(
        TaskRow.id,
        TaskRow.generation,
        TaskRow.payload["parent_id"].as_string().label("parent_id"),
        TaskRow.payload["withdrawn"].as_boolean().label("withdrawn"),
        TaskRow.payload["withdrawn_from_generation"].as_integer().label("threshold"),
        case((background, follow["task_id"].as_string())).label("continued_id"),
        follow["generation"].as_integer().label("continued_generation"),
    ).where(TaskRow.research_id == research_id)
    if task_ids is not None:
        query = query.where(TaskRow.id.in_(task_ids))
    return {row.id: row for row in session.execute(query)}


def research_deliveries(
    session, research, visualization_deliveries=None, *, origins=None, products_only=False,
):
    """Batch committed work for each turn, with exact targets and no tool-response bodies."""
    from grammosaic.research.activities import operation_outputs

    research_id = research.id
    products = {}
    tasks = origins if origins is not None else delivery_origins(session, research_id)

    def current_task(task, generation):
        return _current_task(tasks, task, generation)

    def add(
        task, label, kind, identity, artifact_name=None, *,
        generation=None, artifact_category=None, edition=None,
    ):
        if task and label and current_task(task, generation):
            value = DeliveryArtifact(
                label=label,
                edition=edition,
                artifact_category=artifact_category,
                target=PathTarget(
                    kind=kind,
                    id=identity,
                    artifact_name=artifact_name,
                ),
            )
            products.setdefault(task, {})[(kind, identity, artifact_name)] = value

    if not products_only:
        for identity, task, title, generation, edition in session.execute(
            select(
                ReportRow.id,
                ReportRow.payload["source_task_id"].as_string(),
                ReportRow.payload["title"].as_string(),
                ReportRow.payload["source_task_generation"].as_integer(),
                ReportRow.payload["edition"],
            ).where(ReportRow.research_id == research_id, visible_report())
        ):
            add(
                task, title, "report", identity, generation=generation,
                edition=ReportEditionRef.project(edition),
            )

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
        if task not in tasks or not current_task(task, tasks[task].generation):
            continue
        for item in items:
            product = DeliveryArtifact.model_validate(item)
            target = product.target
            if (target.kind != "visualization" or target.id not in local_visualizations
                    or target.visualization_reading is None):
                continue
            products.setdefault(task, {}).pop(("visualization", target.id, None), None)
            key = ("visualization", target.id, visualization_delivery_key(item))
            products[task][key] = product
    if not products_only:
        materials = {item["id"]: item["name"] for item in research.payload.get("materials", [])}
        for task, kind, identity in operation_outputs(session, research, code_owners):
            label = materials[identity]
            add(task, label, kind, identity)
    # A host continuation inherits work from the actual turn it continues.
    # Ordinary user follow-ups have their own deliveries.
    continuations = {
        task: row.continued_id for task, row in tasks.items()
        if row.continued_id in tasks
        and current_task(row.continued_id, row.continued_generation)
        and current_task(task, row.generation)
    }
    for task in continuations:
        parent = continuations[task]
        seen = {task}
        while parent and parent not in seen:
            seen.add(parent)
            for key, value in products.get(parent, {}).items():
                products.setdefault(task, {}).setdefault(key, value)
            parent = continuations.get(parent)
    return ResearchDeliveries({task: list(values.values()) for task, values in products.items()}, files_by_url)


def requested_products(session, research, delegation, task, result, *, narrative=None):
    """Resolve the deliverables against the same inventory the researcher can open."""
    kinds = [item for item in delegation.get("requested_outputs", []) if item != "report"]
    if not kinds:
        return []
    tasks = set(session.scalars(select(TaskRow.id).where(
        TaskRow.research_id == research.id,
        TaskRow.payload["delegation_id"].as_string() == delegation["id"],
    )))
    tasks.update((task.id, delegation["task_id"]))
    directory = research_deliveries(session, research, products_only=True)
    # Keep only actual stage deliveries from the live attempts. Short handles
    # are scoped to their own stage and must not be resolved in the final turn.
    stages = session.scalars(
        select(EventRow.payload["data"])
        .join(TaskRow, EventRow.task_id == TaskRow.id)
        .where(
            TaskRow.research_id == research.id,
            EventRow.task_id.in_(tasks),
            EventRow.generation == TaskRow.generation,
            TaskRow.payload["withdrawn"].as_boolean().is_not(True),
            EventRow.payload["kind"].as_string() == "progress",
            EventRow.payload["data"]["disposition"].as_string() == "continue",
        )
        .order_by(EventRow.id.desc())
    )
    return [
        item.model_dump(mode="json", exclude_none=True)
        for item in directory.requested_products(
            kinds, tasks, result, stages=stages, narrative=narrative,
        )
    ]


class LaterSavedReport(Model):
    """The latest delivered edition of the same work, separate from this mandate."""

    id: str
    title: str
    created_at: str
    edition: ReportEditionRef


class ReportDelivery(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    research_id: str
    delegation_id: str
    report_id: str
    title: str
    created_at: str
    edition: ReportEditionRef | None = None
    closure_record_id: str | None
    closure: ClosureReview | None
    closure_status: Literal["active", "needs_review", "superseded", "retired", "unavailable"]
    replacement_record_id: str | None
    artifacts: list[DeliveryArtifact] = Field(default_factory=list)
    latest_report: LaterSavedReport | None = Field(
        default=None,
        description="Latest later edition of the same work as the bound delivery; "
        "does not inherit the delivery mandate, closure, or final-delivery status.",
    )


def read(service, owner, research_id):
    from grammosaic.research.code_basis import array_fields

    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        mandates = research.payload.get("delegations", [])
        latest = max(mandates, key=lambda d: d["created_at"], default=None)
        if latest is None or latest["status"] != "completed":
            return None
        if reply := latest.get("delivered_reply"):
            task = session.get(TaskRow, reply["task_id"])
            if (
                task is None or task.research_id != research_id
                or task.generation != reply["generation"] or task.status != "succeeded"
                or task.payload.get("withdrawn")
                or not (task.payload.get("result") or {}).get("text")
            ):
                return None
            return ReplyDelivery(
                **reply, research_id=research_id, delegation_id=latest["id"],
                created_at=latest["updated_at"], artifacts=latest.get("delivered_artifacts", []),
            )
        projected = session.execute(
            select(
                ReportRow.id,
                ReportRow.payload["title"].as_string(),
                ReportRow.payload["created_at"].as_string(),
                ReportRow.payload["materials"]["closure_record_id"].as_string(),
                ReportRow.payload["edition"],
                array_fields(
                    ReportRow,
                    "materials.science.results",
                    {
                        "run_id": "run_id",
                        "name": "manifest",
                        "label": "item.label",
                        "position": "item.position",
                    },
                ).label("quantities"),
            ).where(
                ReportRow.research_id == research_id,
                ReportRow.payload["final_for_delegation_id"].as_string() == latest["id"],
                visible_report(),
            )
        ).one_or_none()
        if projected is None:
            return None
        report_id, title, created_at, closure_id, raw_edition, results = projected
        edition = ReportEditionRef.project(raw_edition)
        # Report revisions published independently never replace the bound delivery.
        later_report = edition and session.execute(
            select(
                ReportRow.id,
                ReportRow.payload["title"].as_string(),
                ReportRow.payload["created_at"].as_string(),
                ReportRow.payload["edition"],
            )
            .where(
                ReportRow.research_id == research_id,
                ReportRow.payload["edition"]["work_id"].as_string() == edition.work_id,
                ReportRow.payload["edition"]["number"].as_integer() > edition.number,
                visible_report(),
            )
            .order_by(ReportRow.payload["edition"]["number"].as_integer().desc())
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
            key = (target.kind, target.id, target.artifact_name, target.pointer)
            if key not in seen:
                seen.add(key)
                artifacts.append(DeliveryArtifact(label=label, target=target))

        for item in latest.get("delivered_artifacts", []):
            product = DeliveryArtifact.model_validate(item)
            add(product.label, product.target)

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
        # A report may cite an estimate without adopting a table or a figure.
        if results:
            saved_runs = set(
                session.scalars(
                    select(CodeRunRow.id).where(
                        CodeRunRow.id.in_({result["run_id"] for result in results}),
                        CodeRunRow.research_id == research_id,
                    )
                )
            )
            for result in results:
                if result["run_id"] in saved_runs:
                    add(
                        result["label"],
                        PathTarget(
                            kind="code",
                            id=result["run_id"],
                            artifact_name=result["name"],
                            pointer=f"/items/{result['position']}",
                        ),
                    )
        return ReportDelivery(
            research_id=research_id,
            delegation_id=latest["id"],
            report_id=report_id,
            title=title,
            created_at=created_at,
            edition=edition,
            closure_record_id=closure_id,
            closure=ClosureReview.model_validate(saved_closure) if saved_closure else None,
            closure_status=status,
            replacement_record_id=current.superseded_by if current else None,
            artifacts=artifacts,
            latest_report=(
                LaterSavedReport(
                    id=later_report[0], title=later_report[1], created_at=later_report[2],
                    edition=ReportEditionRef.project(later_report[3]),
                )
                if later_report
                else None
            ),
        )
