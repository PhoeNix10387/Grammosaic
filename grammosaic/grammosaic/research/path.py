"""Read-only research relationships projected from saved, owned work and evidence."""

import hashlib
import json
from typing import Literal

from pydantic import ConfigDict, Field
from sqlalchemy import JSON, func, select, text

from grammosaic.app.relationships.published import published_result_binding
from grammosaic.app.storage import (
    PATH_ARTIFACT_FIELDS,
    PATH_ARTIFACT_FILTER_SQL,
    PATH_ARTIFACT_INDEX,
    PATH_ARTIFACT_PROJECTION_SQL,
    CodeRunRow,
    RelationshipJobRow,
    RelationshipResultRow,
    ReportRow,
    ResearchActionRow,
    TaskRow,
    VisualizationRow,
)
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import Activity, activity_readings
from grammosaic.research.evidence_parts import EvidencePart, SampleReading
from grammosaic.research.code_basis import array_fields, declarations, mount_fields
from grammosaic.research.common_samples import sample_summaries
from grammosaic.research.materials import material_identity, plan_input_materials, same_material
from grammosaic.research.memory_contracts import JudgmentCheck, JudgmentImpact, JudgmentKind
from grammosaic.research.objects import RecordTarget, VisualizationReference

# Force the compact covering index: otherwise SQLite may choose the primary key
# and parse every large receipt even though only identity fields are projected.
PATH_ARTIFACT_QUERY = text(f"""
    SELECT task_id, ref, {PATH_ARTIFACT_PROJECTION_SQL} AS projection
    FROM workspace_task_artifacts INDEXED BY {PATH_ARTIFACT_INDEX.name}
    WHERE task_id IN (SELECT id FROM workspace_tasks WHERE research_id = :research_id)
      AND {PATH_ARTIFACT_FILTER_SQL}
    ORDER BY task_id, ref
""").columns(projection=JSON)


class PathTarget(EvidencePart):
    kind: Literal[
        "analysis", "plan", "code", "visualization", "material", "report", "task", "job",
        "preparation", "comparison_group", "common_sample", "evidence",
    ]
    location: RecordTarget | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    artifact_name: str | None = None
    selection_ids: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    row_indices: list[int] | None = Field(default=None, exclude_if=lambda value: value is None)
    result_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    visualization_reading: VisualizationReference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class PathNode(Model):
    id: str
    kind: Literal["work", "material", "finding"]
    role: Literal[
        "analysis", "comparison", "review", "report", "reason", "finding", "record", "material"
    ]
    title: str
    summary: str
    judgment_kind: JudgmentKind | None = None
    qualification: str | None = None
    limitations: list[str] = Field(default_factory=list)
    status: str
    analysis_id: str | None = None
    target: PathTarget | None = None
    group_title: str | None = None
    created_at: str | None = None
    record_id: str | None = None
    report_group: str | None = None
    judgment_checks: list[JudgmentCheck] = Field(default_factory=list)
    pending_impacts: list[JudgmentImpact] = Field(default_factory=list)


class PathEdge(Model):
    id: str
    source: str
    target: str
    kind: Literal["uses", "basis", "motivates", "revises", "challenges", "available", "declared", "discusses"]
    label: str
    reason: str


class ResearchPath(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    research_id: str
    title: str
    nodes: list[PathNode] = Field(default_factory=list)
    edges: list[PathEdge] = Field(default_factory=list)
    activities: list[Activity] = Field(default_factory=list)


class PathSelection(Model):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    research_id: str
    node: PathNode | None = None
    edge: PathEdge | None = None
    nodes: list[PathNode] = Field(default_factory=list)
    edges: list[PathEdge] = Field(default_factory=list)
    activities: list[Activity] = Field(default_factory=list)


def _key(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _fields(model, paths, *, payload=None):
    """Extract terminal fields together, parsing each saved JSON document once."""
    column = model.payload if payload is None else payload
    json_paths = [
        "$" + "".join("." + json.dumps(part) for part in path.split(".")) for path in paths.values()
    ]
    # Multiple paths return a JSON array, preserving numbers, booleans and nulls.
    # A duplicated single path keeps the same array shape for one-field callers.
    if len(json_paths) == 1:
        json_paths *= 2
    return [
        func.json_extract(column, *json_paths, type_=JSON).label(
            "projection:" + json.dumps(list(paths))
        )
    ]


def _unpack(row):
    value = {}
    for key, item in row.items():
        if key.startswith("projection:"):
            names = json.loads(key.removeprefix("projection:"))
            value.update(zip(names, item[: len(names)], strict=True))
        else:
            value[key] = item
    return value


def _report_group(report, adopted_artifacts):
    def canonical(values):
        return sorted(
            {json.dumps(value, sort_keys=True, ensure_ascii=False) for value in values}
        )

    return _key(
        {
            "results": canonical(
                {
                    key: value.get(key)
                    for key in ("result_handle", "input_id", "content_result_id")
                }
                for value in report["results"] or []
            ),
            "records": canonical(value["id"] for value in report["records"] or []),
            "evidence": canonical(report["evidence_refs"] or []),
            "artifacts": canonical(adopted_artifacts),
            "visualizations": canonical(
                {
                    key: value.get(key)
                    for key in ("visualization_id", "reading", "object_keys")
                }
                for finding in report["findings"] or []
                for value in finding.get("visualizations", [])
            ),
        }
    )


def read(service, owner, research_id):
    with service.database.session() as session:
        session.execute(text("BEGIN"))
        record = service.owned(session, owner, research_id)
        return _read(session, record)


def _read(session, record, *, node_id=None, edge_id=None):
    rid = record.id
    # All source identities must participate: an incoming relation can originate in
    # later work. Only materialize the requested neighborhood and its merged reasons.
    nodes, edges, report_groups = {}, {}, {}
    groups = {
        (kind, identity): (analysis["id"], analysis["title"])
        for analysis in record.payload.get("analyses", [])
        for kind in ("relationship_plan_ids", "code_run_ids", "visualization_ids")
        for identity in analysis.get(kind, [])
    }

    def node(
        identity,
        kind,
        title,
        summary,
        status,
        *,
        target=None,
        group=None,
        created=None,
        role=None,
        record_id=None,
    ):
        analysis, group_title = group or (None, None)
        item = dict(
            id=identity,
            kind=kind,
            role=role or {"work": "record", "material": "material", "finding": "finding"}[kind],
            record_id=record_id,
            title=title,
            summary=summary,
            status=status,
            target=target,
            analysis_id=analysis,
            group_title=group_title,
            created_at=created,
        )
        nodes[identity] = item
        return identity

    def edge(source, target, kind, label, reason):
        if source not in nodes or target not in nodes or source == target:
            return
        if node_id is not None and node_id not in (source, target):
            return
        identity = "edge:" + _key([source, target, kind])
        if edge_id is not None and edge_id != identity:
            return
        if identity in edges:
            prior = edges[identity]
            if reason not in prior.reason.split("\n"):
                edges[identity] = prior.model_copy(update={"reason": prior.reason + "\n" + reason})
            if label not in edges[identity].label.split("／"):
                edges[identity] = edges[identity].model_copy(
                    update={"label": edges[identity].label + "／" + label}
                )
            return
        edges[identity] = PathEdge(
            id=identity, source=source, target=target, kind=kind, label=label, reason=reason
        )

    task_rows = session.execute(
        select(
            TaskRow.id,
            TaskRow.status,
            *_fields(
                TaskRow,
                {
                    "review": "worker.review",
                    "title": "worker.title",
                    "created_at": "created_at",
                    "resolution": "review_resolution",
                },
            ),
        )
        .where(TaskRow.research_id == rid)
    ).mappings()
    task_ids, reviews = set(), []
    for row in task_rows:
        task = _unpack(row)
        task_ids.add(task["id"])
        if task["review"] and task["resolution"]:
            reviews.append(task)

    current_materials = {m["id"]: m for m in record.payload.get("materials", [])}

    def material(value, original_target=None):
        identity = value["id"]
        key = "material:" + _key(material_identity(value))
        if key not in nodes:
            current = same_material(current_materials.get(identity), value)
            target = (
                PathTarget(kind="material", id=identity)
                if current
                else original_target
            )
            summary = "原测量与保存范围" if current else "该次分析保存的材料版本"
            node(key, "material", value["name"], summary, "saved", target=target)
        return key

    job_fields = {
        "revision": "revision",
        "input_job_id": "input_job_id",
        "input_id": "input_id",
        "result_handle": "result_handle",
        "content_result_id": "content_result_id",
        "created_at": "created_at",
        "error": "error",
    }
    frozen_fields = {
        "frozen_research": "plan.research_id",
        "frozen_plan": "plan.id",
        "frozen_revision": "plan.revision",
        "title": "plan.workspace_plan.title",
        "method_id": "plan.workspace_plan.id",
        "variables": "plan.workspace_plan.variables",
        "definition": "plan.workspace_plan.definition",
    }
    jobs = [
        _unpack(row)
        for row in session.execute(
            select(
                RelationshipJobRow.id,
                RelationshipJobRow.plan_id,
                RelationshipJobRow.kind,
                RelationshipJobRow.status,
                *_fields(RelationshipJobRow, job_fields),
                *_fields(RelationshipJobRow, frozen_fields, payload=RelationshipJobRow.binding),
            ).where(RelationshipJobRow.research_id == rid)
        ).mappings()
    ]
    by_job = {j["id"]: j for j in jobs}
    input_nodes, model_nodes = {}, {}
    for job in sorted(jobs, key=lambda j: (j["created_at"] or "", j["id"])):
        if job["kind"] not in {"input", "run"}:
            continue
        if (
            job["frozen_research"] != rid
            or job["frozen_plan"] != job["plan_id"]
            or job["frozen_revision"] != job["revision"]
        ):
            raise ConflictError("研究路径的原执行方案绑定不一致")
        if job["kind"] == "input":
            if not job["input_id"]:
                node(
                    "input-work:" + job["id"],
                    "work",
                    job["title"] or "准备模型输入",
                    job["error"] or "原输入尚未生成",
                    job["status"],
                    role="analysis",
                    target=PathTarget(kind="job", id=job["id"]),
                    group=groups.get(("relationship_plan_ids", job["plan_id"])),
                    created=job["created_at"],
                )
                continue
            # Content identity, never language count or the currently edited method.
            identity = "input:" + job["input_id"]
            input_nodes[job["id"]] = identity
            node(
                identity,
                "material",
                "原模型输入",
                "使用保存的原输入；不代表当前编辑方法",
                job["status"],
                target=PathTarget(kind="job", id=job["id"]),
                created=job["created_at"],
            )
            inputs = plan_input_materials(job) if job["definition"] else ()
            for value in inputs:
                edge(
                    material(value, PathTarget(kind="job", id=job["id"])),
                    identity,
                    "uses",
                    "纳入原输入",
                    "来自该输入冻结方法中的材料身份与范围",
                )
    for job in sorted(jobs, key=lambda j: (j["created_at"] or "", j["id"])):
        if job["kind"] != "run":
            continue
        original_input = by_job.get(job["input_job_id"])
        if (
            original_input is None
            or original_input["kind"] != "input"
            or original_input["input_id"] != job["input_id"]
            or original_input["plan_id"] != job["plan_id"]
            or original_input["revision"] != job["revision"]
        ):
            raise ConflictError("研究路径的运行与原输入不一致")
        identity = "model:" + _key([job["plan_id"], job["revision"], job["input_id"]])
        model_nodes[job["id"]] = identity
        node(
            identity,
            "work",
            job["title"] or "模型分析",
            job["error"] or "原模型运行与保存产物",
            job["status"],
            role="analysis",
            target=PathTarget(kind="job", id=job["id"]),
            group=groups.get(("relationship_plan_ids", job["plan_id"])),
            created=nodes[identity]["created_at"] if identity in nodes else job["created_at"],
        )
        edge(
            input_nodes.get(job["input_job_id"]),
            identity,
            "uses",
            "使用原输入",
            "绑定原 input_job_id 与 input_id",
        )
    result_nodes = {}
    result_bindings = {}
    owned_results = set()
    result_query = (
        select(
            RelationshipResultRow.id,
            RelationshipResultRow.run_id,
            published_result_binding().label("readable"),
            *_fields(
                RelationshipResultRow,
                {
                    "input_id": "input_id",
                    "input_job_id": "input_job_id",
                    "content_result_id": "content_result_id",
                },
            ),
        )
        .join(RelationshipJobRow, RelationshipResultRow.run_id == RelationshipJobRow.id)
        .where(RelationshipJobRow.research_id == rid)
    )
    result_rows = session.execute(result_query).mappings() if jobs else ()
    for projected in result_rows:
        result = _unpack(projected)
        owned_results.add(result["id"])
        if result["readable"] and result["run_id"] in model_nodes:
            result_nodes[result["id"]] = model_nodes[result["run_id"]]
            result_bindings[result["id"]] = dict(result)

    code_rows = [
        _unpack(row)
        for row in session.execute(
            select(
                CodeRunRow.id,
                *_fields(
                    CodeRunRow,
                    {
                        "title": "title",
                        "status": "status",
                        "created_at": "created_at",
                        "error": "error",
                        "science_choices": "science_choices",
                    },
                ),
                array_fields(CodeRunRow, "source_refs", {"reference": "reference"}),
                mount_fields(CodeRunRow, include_materials=True),
                array_fields(CodeRunRow, "artifacts", {
                    "name": "name", "sha256": "sha256",
                    "source_run": "view.chart.source.run_id", "source_name": "view.chart.source.artifact_name",
                }),
            ).where(CodeRunRow.research_id == rid)
        ).mappings()
    ]
    for run in code_rows:
        node(
            "code:" + run["id"],
            "work",
            run["title"],
            run["error"] or "代码运行及原产物",
            run["status"],
            target=PathTarget(kind="code", id=run["id"]),
            group=groups.get(("code_run_ids", run["id"])),
            created=run["created_at"],
        )
    catalogs = {run["id"]: {a["name"]: a for a in run["artifacts"] or []} for run in code_rows}
    scientific_code = set()
    for run in code_rows:
        for artifact in catalogs[run["id"]].values():
            source_run = artifact["source_run"] or run["id"]
            if artifact["source_name"] in catalogs.get(source_run, {}):
                scientific_code.add(run["id"])
    # Published measurements carry the producing run, exact output and checksum.
    for product in record.payload.get("products", []):
        method = product.get("method", {})
        if method.get("kind") != "code":
            continue
        artifact = catalogs.get(method["run_id"], {}).get(method["artifact_name"])
        if artifact and artifact.get("sha256") == method["artifact_sha256"]:
            scientific_code.add(method["run_id"])

    visual_rows = [
        _unpack(row)
        for row in session.execute(
            select(
                VisualizationRow.id,
                *_fields(
                    VisualizationRow,
                    {
                        "title": "title",
                        "created_at": "created_at",
                        "materials": "materials",
                    },
                ),
            ).where(VisualizationRow.research_id == rid)
        ).mappings()
    ]
    for visual in visual_rows:
        identity = node(
            "visualization:" + visual["id"],
            "work",
            visual["title"],
            "保存的覆盖与分布视图",
            "saved",
            role="analysis",
            target=PathTarget(kind="visualization", id=visual["id"]),
            group=groups.get(("visualization_ids", visual["id"])),
            created=visual["created_at"],
        )
        for value in visual["materials"] or []:
            original = PathTarget(kind="visualization", id=visual["id"])
            edge(
                material(value, original), identity, "uses", "读取材料", "保存视图的原材料版本"
            )

    # Resolve reference roots using a narrow identity projection. In particular,
    # no result distributions, data rows, request code or input datasets are loaded.
    artifacts = [
        {
            "task_id": row.task_id,
            "ref": row.ref,
            **dict(zip(PATH_ARTIFACT_FIELDS, row.projection, strict=True)),
        }
        for row in session.execute(PATH_ARTIFACT_QUERY, {"research_id": rid})
    ]
    references = {}

    def result_source(identity, input_id, content_id):
        saved = result_bindings.get(identity)
        if saved is None:
            return None
        if saved["input_id"] != input_id or saved["content_result_id"] != content_id:
            raise ConflictError("研究路径的证据结果身份与原输入不一致")
        return result_nodes[identity]

    def read_result_source(request_id, identity, input_id, content_id):
        if request_id != identity or identity not in owned_results:
            raise ConflictError("研究路径的读取响应与请求或原结果归属不一致")
        return result_source(identity, input_id, content_id)

    for artifact in artifacts:
        if artifact["status"] != "ok":
            continue
        if artifact["research_id"] != rid or artifact["result_ref"] != artifact["ref"]:
            raise ConflictError("研究路径的证据身份或研究归属不一致")
        tool = artifact["tool"]
        target = None
        if tool == "analysis.result":
            target = read_result_source(
                artifact["result_id"],
                artifact["binding_result"],
                artifact["binding_input"],
                artifact["binding_content"],
            )
        elif tool == "analysis.predictive":
            target = (
                result_source(
                    artifact["owned_result"], artifact["owned_input_id"], artifact["owned_content"]
                )
                if artifact["owned_result"]
                else input_nodes.get(artifact["owned_input"])
            )
        elif tool == "analysis.input":
            target = input_nodes.get(artifact["input_job_id"])
        elif tool in {"code.read", "code.artifact", "code.execute"}:
            target = "code:" + str(
                artifact["run_id"] or artifact["code_run_id"] or artifact["code_id"]
            )
        elif tool == "workspace.visualization.read":
            target = "visualization:" + str(artifact["visualization_id"])
        elif tool == "analysis.model_comparison":
            left, right = artifact["comparison_left"] or {}, artifact["comparison_right"] or {}
            sources = [
                read_result_source(
                    (request or {}).get("result_id"),
                    side.get("result_id"),
                    side.get("input_id"),
                    side.get("content_result_id"),
                )
                for request, side in zip(
                    (artifact["left"], artifact["right"]), (left, right), strict=True
                )
            ]
            if all(sources):
                target = "comparison:" + _key([left, right])
                node(
                    target,
                    "work",
                    "两模型对照",
                    "读取两份明确绑定的保存结果",
                    "saved",
                    role="comparison",
                    target=PathTarget(kind="task", id=artifact["task_id"]),
                )
                for source in sources:
                    edge(source, target, "uses", "对照原结果", "来自保存的模型对照请求")
        if target in nodes:
            references.setdefault(artifact["ref"], target)

    # Successful reopens are issued against the original selection. An operation
    # field (e.g. a reader's input) is not evidence from the work it opened.
    for artifact in artifacts:
        if artifact["tool"] != "evidence.result" or artifact["status"] != "ok":
            continue
        original = artifact["evidence_ref"]
        if not isinstance(original, str):
            continue
        root, _, pointer = original.partition("#")
        if pointer in {"", "/data", "/original"} or pointer.startswith(("/data/", "/original/")):
            if target := references.get(root):
                references[artifact["ref"]] = target

    def referenced(reference):
        return references.get(reference.partition("#")[0])

    def basis(identity, refs, label="依据"):
        for reference in refs:
            edge(referenced(reference), identity, "basis", label, reference)

    from grammosaic.research.records import read_records

    entries = read_records(session, record)
    # A reused input retains its original resolved source, even after a shelf edit.
    sample_refs = {
        source["sample_ref"]
        for run in code_rows
        for source in run["resolved_files"]
        if source["kind"] == "common_sample" and source["sample_ref"]
    }
    sample_refs.update(t.id for e in entries for t in [*e.targets, *e.evidence_objects] if t.kind == "common_sample")
    samples = sample_summaries(session, rid, sample_refs)
    for ref, info in samples.items():
        unit = {
            "language_society_pair": "组语言与社会配对",
            "original_language": "种语言",
            "original_society": "个社会",
        }[info["unit"]]
        node(
            ref, "material", info["title"],
            f"{info['count']} {unit}", "saved", target=PathTarget(kind="common_sample", id=ref),
        )

    for run in code_rows:
        identity = "code:" + run["id"]
        for source in run["source_refs"] or []:
            if not isinstance(source.get("reference"), str):
                continue  # Descriptive supplied-material metadata is not a canonical reference.
            edge(referenced(source["reference"]), identity, "available", "提供给脚本", source["reference"])
        declared = {d["name"] for d in declarations(run)}
        for source in run["resolved_files"]:
            role, label = (("declared", "作者注明使用") if source["name"] in declared
                           else ("available", "可供脚本读取"))
            if source["kind"] == "artifact":
                edge(
                    "code:" + source["run_id"],
                    identity,
                    role,
                    label,
                    source["artifact_name"],
                )
            elif source["kind"] == "common_sample" and source["sample_ref"] in samples:
                reason = (
                    "输入表中每种语言的总权重相同"
                    if source["weighting"] == "equal_language"
                    else "输入表中每个样本成员的权重相同"
                )
                ref = source["sample_ref"]
                if source["weighting"] == "equal_language":
                    weighted_ref = ref + ":equal_language"
                    node(weighted_ref, "material", samples[ref]["title"] + "（每种语言等权）",
                         f"{samples[ref]['count']} 组记录，{reason}", "saved", target=PathTarget(kind="common_sample", id=ref,
                         sample_reading=SampleReading(weighting="equal_language")))
                    ref = weighted_ref
                edge(ref, identity, role, label, reason)
            elif source["kind"] in {"materials", "context", "sample"}:
                for value in source["materials"] or []:
                    original = PathTarget(kind="code", id=run["id"])
                    edge(
                        material(value, original), identity, role, label,
                        "运行时保存的材料版本",
                    )

    from grammosaic.research.memory_contracts import reading_status

    # Routine adoption changes and check receipts belong to judgment details.
    # Keep scientific revisions and checks that explicitly motivate further work.
    entries = [
        entry
        for entry in entries
        if (entry.operation or {}).get("name") != "material_adoption_changed"
        and not (entry.record_type == "reason" and entry.judgment_review and not entry.motivates)
    ]
    record_nodes = {entry.id: "finding:" + entry.id for entry in entries}
    records_by_id = {entry.id: entry for entry in entries}
    for entry in entries:
        summary = entry.summary or ""
        # Closure records explain a delivery; they do not supply another finding,
        # including older records stored under record_type=finding.
        role = "reason" if entry.record_type == "reason" or entry.closure_review else "finding"
        status = "retired" if entry.action == "retire" else reading_status(entry)
        node(
            record_nodes[entry.id],
            "finding",
            entry.title or ("不再采用的判断" if entry.action == "retire" else "研究判断"),
            summary,
            status,
            role=role,
            created=entry.created_at,
            record_id=entry.id,
        )
        # A reason can request an inspection, and a closure can list every read
        # made during delivery. Neither makes those executions scientific analyses.
        # Promote only explicitly adopted findings; views, measurements and report
        # finding artifacts independently retain their scientific role above/below.
        work_targets = (
            entry.targets if entry.record_type == "finding" and not entry.closure_review else []
        )
        for target in work_targets:
            if (
                target.kind == "code"
                and target.id in catalogs
                and (target.artifact_name is None or target.artifact_name in catalogs[target.id])
            ):
                scientific_code.add(target.id)

    # Keep evidence values inside SQLite. The graph needs only exact references;
    # extracting the evidence array would serialize old reports and prediction draws.
    from grammosaic.app.reports import visible_report

    evidence = func.json_each(ReportRow.payload, "$.materials.evidence").table_valued("value")
    evidence_refs = (
        select(func.json_group_array(func.json_extract(evidence.c.value, "$.reference")))
        .select_from(evidence)
        .correlate(ReportRow)
        .scalar_subquery()
    )
    report_rows = session.execute(
        select(
            ReportRow.id,
            *_fields(
                ReportRow,
                {
                    "title": "title",
                    "created_at": "created_at",
                    "results": "materials.results",
                    "records": "materials.records",
                    "findings": "materials.narrative.findings",
                },
            ),
            func.json_quote(evidence_refs, type_=JSON).label("evidence_refs"),
        ).where(ReportRow.research_id == rid, visible_report())
    ).mappings()
    for projected in report_rows:
        report = _unpack(projected)
        identity = node(
            "report:" + report["id"],
            "work",
            report["title"],
            "综合已保存结果与判断；打开原报告",
            "saved",
            role="report",
            target=PathTarget(kind="report", id=report["id"]),
            created=report["created_at"],
        )
        adopted_artifacts = [
            {"run_id": artifact.get("run_id"), "name": artifact.get("name")}
            for finding in report["findings"] or []
            for artifact in finding.get("artifacts", [])
        ]

        report_groups[identity] = (report, adopted_artifacts)
        for result in report["results"] or []:
            edge(
                result_source(
                    result["result_handle"], result["input_id"], result["content_result_id"]
                ),
                identity,
                "uses",
                "纳入原结果",
                "报告保存的原结果引用",
            )
        for value in report["records"] or []:
            edge(
                "finding:" + value["id"], identity, "uses", "采用保存判断", "报告保存的研究记录身份"
            )
        for reference in report["evidence_refs"] or []:
            if isinstance(reference, str):
                edge(referenced(reference), identity, "uses", "采用原证据", reference)
        # Only explicit adoption by a finding marks code as scientific work.
        for finding in report["findings"] or []:
            for adopted in finding.get("artifacts", []):
                run_id, artifact_name = adopted.get("run_id"), adopted.get("name")
                if artifact_name in catalogs.get(run_id, {}):
                    scientific_code.add(run_id)
    for run_id in scientific_code:
        identity = "code:" + run_id
        nodes[identity]["role"] = "analysis"

    def target_nodes(target):
        if target.kind == "code":
            ids = ["code:" + target.id]
        elif target.kind == "common_sample":
            ref = target.id
            if target.sample_reading and target.sample_reading.weighting == "equal_language" and ref in samples:
                ref += ":equal_language"
                if ref not in nodes:
                    node(ref, "material", "共同样本（每种语言等权）", "每种语言的总权重相同", "saved",
                         target=PathTarget(kind="common_sample", id=target.id,
                                           sample_reading=SampleReading(weighting="equal_language")))
            ids = [ref]
        elif target.kind == "visualization":
            ids = ["visualization:" + target.id]
        elif target.kind == "result":
            ids = [result_nodes.get(target.id)]
        elif target.kind == "job":
            ids = [
                model_nodes.get(target.id)
                or input_nodes.get(target.id)
                or "input-work:" + target.id
            ]
        elif target.kind == "report":
            ids = ["report:" + target.id]
        elif target.kind in {"analysis", "plan"}:
            # Editable content/group identities do not identify an executed
            # input. Later work must not enlarge an earlier record's basis.
            ids = []
        elif target.kind == "material":
            ids = [material(current_materials[target.id])] if target.id in current_materials else []
        else:
            ids = []  # A task identifies discussion, not an inferred analysis.
        return list(dict.fromkeys(identity for identity in ids if identity in nodes))

    for entry in entries:
        identity = record_nodes[entry.id]
        targets = [identity for target in entry.targets for identity in target_nodes(target)]
        explicit = next(
            (
                target
                for target in [*entry.evidence_objects, *entry.targets]
                if target.kind == "common_sample" or (
                    target.kind in {"code", "visualization", "report", "job"} and target_nodes(target)
                )
            ),
            None,
        )
        if explicit and explicit.kind == "code" and not (explicit.row_indices or explicit.selection_ids):
            selections = [source for source in entry.evidence_objects if (
                source.kind == "code" and source.id == explicit.id
                and (not explicit.artifact_name or explicit.artifact_name == source.artifact_name)
                and (source.row_indices or source.selection_ids)
            )]
            if len(selections) == 1:
                explicit = selections[0]
        primary = (
            PathTarget(kind=explicit.kind, id=explicit.id, artifact_name=explicit.artifact_name,
                       selection_ids=explicit.selection_ids, row_indices=explicit.row_indices, **explicit.part())
            if explicit
            else next((nodes[target]["target"] for target in targets if nodes[target]["target"]), None)
        )
        if primary is None:
            direct = next(
                (target for target in entry.targets if target.kind in {"plan", "task"}), None
            )
            if direct:
                primary = PathTarget(kind=direct.kind, id=direct.id)
            elif entry.source_task in task_ids:
                primary = PathTarget(kind="task", id=entry.source_task)
        nodes[identity]["target"] = primary
        basis(identity, entry.evidence_refs)
        cited = {work for obj in entry.evidence_objects for work in target_nodes(obj)}
        by_receipt = set(filter(None, (referenced(ref) for ref in entry.evidence_refs)))
        for work in sorted(cited - by_receipt):
            edge(work, identity, "basis", "引用依据", "判断引用的原件")
        cited.update(by_receipt)
        motivated = {work for target in entry.motivates for work in target_nodes(target)}
        for target in targets:
            if target in motivated or target in cited:
                continue  # The subject of a reason is not evidence for its own motivation.
            edge(
                target,
                identity,
                "discusses",
                "讨论对象",
                entry.summary or entry.title or "研究记录明确关联的对象",
            )
        for related in entry.related_record_ids:
            source = records_by_id.get(related)
            if source and source.status == "active" and source.action != "retire":
                edge(
                    record_nodes[related],
                    identity,
                    "basis",
                    "依据研究记录",
                    source.summary or source.text,
                )
        if entry.supersedes in record_nodes:
            edge(
                record_nodes[entry.supersedes],
                identity,
                "revises",
                "撤回原判断" if entry.action == "retire" else "修订原判断",
                entry.revision_reason or entry.summary or entry.text,
            )
        for challenged in entry.challenges_record_ids:
            edge(
                identity,
                record_nodes.get(challenged),
                "challenges",
                "质疑原判断",
                entry.concern.why_it_matters if entry.concern else entry.summary or entry.text,
            )
        if entry.status == "active" and entry.action != "retire":
            for target in entry.motivates:
                for work in target_nodes(target):
                    if nodes[work]["kind"] == "work":
                        edge(identity, work, "motivates", "据此开展", entry.summary or entry.text)

    # Only a saved scientific disposition with explicit shared-record links
    # contributes a review to the path. Dispatch, reads, phases and retries stay
    # in task details. Coverage is not evidence of adoption or causal influence.
    represented_treatments = set()
    for review in sorted(reviews, key=lambda row: (row["created_at"] or "", row["id"])):
        resolution = review["resolution"] or {}
        linked = [
            identity for identity in resolution.get("record_ids", []) if identity in record_nodes
        ]
        if not review["review"] or not linked or not resolution.get("responses"):
            continue
        treatment_key = tuple(sorted(linked))
        if treatment_key in represented_treatments:
            continue
        represented_treatments.add(treatment_key)
        identity = node(
            "review:" + review["id"],
            "finding",
            review["title"] or "重要核查",
            resolution["summary"],
            review["status"],
            role="review",
            target=nodes[record_nodes[linked[0]]]["target"],
            record_id=linked[0],
            created=review["created_at"],
        )
        for key in review["review"].get("nodes", {}):
            kind, _, record_id = key.partition(":")
            if kind in {"finding", "closure"}:
                edge(
                    record_nodes.get(record_id),
                    identity,
                    "uses",
                    "核查原判断",
                    "明确核查范围；不表示采纳",
                )
        for record_id in linked:
            edge(identity, record_nodes[record_id], "basis", "保存核查处置", resolution["summary"])

    question_rows = session.execute(
        select(
            ResearchActionRow.id,
            ResearchActionRow.consumed_by,
            *_fields(
                ResearchActionRow,
                {
                    "question": "question",
                    "origin": "origin",
                    "refs": "evidence_refs",
                    "created_at": "created_at",
                },
            ),
        ).where(ResearchActionRow.research_id == rid, ResearchActionRow.kind == "question")
    ).mappings()
    for projected in question_rows:
        question = _unpack(projected)
        origin = (question["origin"] or {}).get("task_id")
        identity = node(
            "question:" + question["id"],
            "finding",
            "研究问题",
            question["question"],
            "answered" if question["consumed_by"] else "waiting_for_input",
            target=PathTarget(kind="task", id=origin) if origin in task_ids else None,
            created=question["created_at"],
        )
        basis(identity, question["refs"] or [])

    def describe(identity):
        fields = nodes[identity]
        if entry := records_by_id.get(fields["record_id"]):
            if identity == record_nodes[entry.id]:
                fields.update(
                    judgment_kind=entry.judgment_kind, qualification=entry.qualification,
                    limitations=entry.limitations, judgment_checks=entry.judgment_checks,
                    pending_impacts=entry.pending_impacts,
                )
        if identity in report_groups:
            fields["report_group"] = _report_group(*report_groups[identity])
        return PathNode(**fields)

    def ordered(identities):
        return [describe(identity) for identity in sorted(
            identities, key=lambda key: (nodes[key]["created_at"] or "", key)
        )]

    relations = sorted(edges.values(), key=lambda edge: edge.id)
    if node_id is not None or edge_id is not None:
        if (node_id is not None and node_id not in nodes) or (edge_id is not None and edge_id not in edges):
            raise NotFoundError("本研究中没有该路径选择")
        adjacent = {identity for relation in relations for identity in (relation.source, relation.target)}
        adjacent.discard(node_id)
        return PathSelection(
            research_id=rid, node=describe(node_id) if node_id is not None else None,
            edge=edges.get(edge_id), nodes=ordered(adjacent), edges=relations,
        )
    return ResearchPath(
        research_id=rid,
        title=record.payload["title"],
        nodes=ordered(nodes),
        edges=relations,
        activities=activity_readings(session, rid, entries=entries),
    )


def read_selection(service, owner, research_id, *, node_id=None, edge_id=None):
    if node_id is not None and edge_id is not None:
        raise ConflictError("选择一个研究路径节点或连线")
    if node_id is None and edge_id is None:
        path = read(service, owner, research_id)
        return PathSelection(
            research_id=research_id, nodes=path.nodes, edges=path.edges, activities=path.activities
        )
    with service.database.session() as session:
        session.execute(text("BEGIN"))
        record = service.owned(session, owner, research_id)
        return _read(session, record, node_id=node_id, edge_id=edge_id)
