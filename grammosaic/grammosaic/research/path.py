"""Read-only research relationships projected from saved, owned work and evidence."""

import hashlib
import json
from typing import Literal

from pydantic import ConfigDict, Field
from sqlalchemy import JSON, func, select, text

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.activities import Activity, activity_readings
from grammosaic.research.code_basis import array_fields, declarations, mount_fields
from grammosaic.research.common_samples import sample_summaries
from grammosaic.research.evidence_parts import EvidencePart, SampleReading
from grammosaic.research.materials import material_identity, same_material
from grammosaic.research.memory_contracts import JudgmentCheck, JudgmentImpact, JudgmentKind
from grammosaic.research.objects import RecordTarget, VisualizationReference
from grammosaic.research.report_content import located_parts
from grammosaic.research.report_editions import ReportEditionRef
from grammosaic.research.report_evidence import report_origin, visible_report
from grammosaic.research.report_judgments import DeliveredCitations
from grammosaic.research.report_products import report_blocks
from grammosaic.storage.workspace import (
    PATH_ARTIFACT_FIELDS,
    PATH_ARTIFACT_FILTER_SQL,
    PATH_ARTIFACT_INDEX,
    PATH_ARTIFACT_PROJECTION_SQL,
    CodeRunRow,
    ReportRow,
    ResearchActionRow,
    TaskRow,
    VisualizationRow,
)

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
        "analysis",
        "code",
        "visualization",
        "material",
        "report",
        "task",
        "common_sample",
        "evidence",
        "personal_note",
        "script_revision",
    ]
    from_revision: str | None = Field(default=None, exclude_if=lambda v: v is None)
    location: RecordTarget | None = Field(default=None, exclude_if=lambda v: v is None)
    scenario_ref: str | None = Field(default=None, exclude_if=lambda v: v is None)
    design_ref: str | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    artifact_name: str | None = None
    selection_ids: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    row_indices: list[int] | None = Field(default=None, exclude_if=lambda value: value is None)
    visualization_reading: VisualizationReference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class PathNode(Model):
    id: str
    kind: Literal["work", "material", "finding"]
    role: Literal[
        "analysis", "comparison", "report", "reason", "finding", "record", "material"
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
    edition: ReportEditionRef | None = Field(default=None, exclude_if=lambda v: v is None)
    judgment_checks: list[JudgmentCheck] = Field(default_factory=list)
    pending_impacts: list[JudgmentImpact] = Field(default_factory=list)


class PathEdge(Model):
    id: str
    source: str
    target: str
    kind: Literal[
        "uses", "basis", "motivates", "revises", "challenges", "available", "declared", "discusses"
    ]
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


def _report_rows(session, rid):
    # Saved records include background, counterexamples and closure reviews.
    # Only the citations of this particular edition establish passage links.
    report_rows = session.execute(
        select(
            ReportRow.id,
            TaskRow.id.label("task_id"),
            *_fields(
                ReportRow,
                {
                    "title": "title",
                    "created_at": "created_at",
                    "edition": "edition",
                    "citations": "materials.judgment_citations",
                },
            ),
            report_blocks(),
            array_fields(
                ReportRow, "materials.evidence",
                {"reference": "reference", "targets": "workbench_objects"},
            ).label("evidence"),
            array_fields(
                ReportRow,
                "materials.science.results",
                {
                    "run_id": "run_id",
                    "manifest": "manifest",
                    "item": "item.key",
                    "uses": "uses",
                },
            ).label("science_refs"),
        ).select_from(ReportRow).outerjoin(TaskRow, report_origin())
        .where(ReportRow.research_id == rid, visible_report())
    ).mappings()
    for projected in report_rows:
        report = _unpack(projected)
        evidence = {item["reference"]: item["targets"] or () for item in report.pop("evidence")}
        report["sources"] = [
            (path, ref, evidence[ref])
            for path, part in located_parts(report)
            for field in ("evidence_refs", "source_refs", "result_refs")
            for ref in part[field]
            if ref in evidence
        ]
        yield report


def read(service, owner, research_id):
    with service.database.session() as session:
        session.execute(text("BEGIN"))
        record = service.owned(session, owner, research_id)
        return _read(session, record)


def _read(session, record, *, node_id=None, edge_id=None):
    rid = record.id
    # All source identities must participate: an incoming relation can originate in
    # later work. Only materialize the requested neighborhood and its merged reasons.
    nodes, edges = {}, {}
    groups = {
        (kind, identity): (analysis["id"], analysis["title"])
        for analysis in record.payload.get("analyses", [])
        for kind in ("code_run_ids", "visualization_ids")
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
        edition=None,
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
            edition=edition,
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

    task_ids = set(session.scalars(select(TaskRow.id).where(TaskRow.research_id == rid)))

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
                    "source_run": "view.chart.source.run_id",
                    "source_name": "view.chart.source.artifact_name",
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

    for artifact in artifacts:
        if artifact["status"] != "ok":
            continue
        if artifact["research_id"] != rid or artifact["result_ref"] != artifact["ref"]:
            raise ConflictError("研究路径的证据身份或研究归属不一致")
        tool = artifact["tool"]
        target = None
        if tool in {"code.read", "code.artifact", "code.execute"}:
            target = "code:" + str(
                artifact["run_id"] or artifact["code_run_id"] or artifact["code_id"]
            )
        elif tool == "workspace.visualization.read":
            target = "visualization:" + str(artifact["visualization_id"])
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
        if (
            pointer in {"", "/data", "/original"} or pointer.startswith(("/data/", "/original/"))
        ) and (target := references.get(root)):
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
    sample_refs.update(
        ref
        for analysis in record.payload.get("analyses", [])
        for ref in analysis.get("common_sample_refs", [])
    )
    sample_refs.update(
        t.id
        for e in entries
        for t in [*e.targets, *e.evidence_objects]
        if t.kind == "common_sample"
    )
    reports = list(_report_rows(session, rid))
    sample_refs.update(
        target["id"]
        for report in reports
        for _, _, targets in report["sources"]
        for target in targets
        if target["kind"] == "common_sample"
    )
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

    def sample_node(ref, reading):
        if ref not in samples or not reading:
            return ref
        if reading == SampleReading(weighting="members"):
            return ref
        key = (
            "equal_language"
            if reading == SampleReading(weighting="equal_language")
            else _key(reading.model_dump(exclude_none=True))
        )
        identity = f"{ref}:{key}"
        if identity not in nodes:
            node(
                identity,
                "material",
                reading.title(samples[ref]["title"]),
                samples[ref]["title"] if reading.cell else f"共同样本共 {samples[ref]['count']} 条",
                "saved",
                target=PathTarget(kind="common_sample", id=ref, sample_reading=reading),
            )
        return identity

    for run in code_rows:
        identity = "code:" + run["id"]
        for source in run["source_refs"] or []:
            if not isinstance(source.get("reference"), str):
                continue  # Descriptive supplied-material metadata is not a canonical reference.
            edge(
                referenced(source["reference"]), identity, "available", "提供给脚本",
                source["reference"],
            )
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
                reading = SampleReading.model_validate(
                    source.get("sample_reading") or {"weighting": source["weighting"]}
                )
                edge(sample_node(source["sample_ref"], reading), identity, role, label, reason)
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
        # A closure review explains the delivery even when filed with a finding.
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
        # Views, measurements and selected report products independently retain
        # their scientific role above/below.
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

    citations = DeliveredCitations(session, rid)
    for report in reports:
        edition = ReportEditionRef.project(report["edition"])
        identity = node(
            "report:" + report["id"],
            "work",
            report["title"],
            "综合已保存的结果与判断",
            "saved",
            role="report",
            target=PathTarget(kind="report", id=report["id"]),
            created=(edition and edition.delivered_at) or report["created_at"],
            edition=edition,
        )
        parts = set()
        for path, part in located_parts(report):
            parts.add(path)
            if part.get("kind") == "artifact" and part["name"] in catalogs.get(part["run_id"], {}):
                run_id = part["run_id"]
                scientific_code.add(run_id)
                edge("code:" + run_id, identity, "uses", "纳入原结果", f"{path} · {part['name']}")
            elif part.get("kind") == "visualization":
                edge(
                    "visualization:" + part["visualization_id"], identity, "uses", "纳入视图", path
                )
        for path, ref, targets in report["sources"]:
            if not targets:
                edge(referenced(ref), identity, "basis", "引用原证据", f"{path} · {ref}")
            for saved in targets:
                kind = saved["kind"]
                if kind not in {"input", "code", "visualization", "common_sample"}:
                    continue
                source = saved["id"]
                if kind == "common_sample":
                    reading = RecordTarget.model_validate(saved).sample_reading
                    source = sample_node(source, reading)
                else:
                    source = ("code" if kind == "input" else kind) + ":" + source
                label = "引用运行时输入" if kind == "input" else "引用原证据"
                detail = " · ".join(filter(None, (path, saved.get("artifact_name"), ref)))
                edge(source, identity, "basis", label, detail)
        for saved in report["science_refs"]:
            run_id, name = saved["run_id"], saved["manifest"]
            if name not in catalogs.get(run_id, {}):
                continue
            for path in saved["uses"] or ():
                if path in parts:
                    scientific_code.add(run_id)
                    detail = " · ".join(filter(None, (path, name, saved["item"])))
                    edge("code:" + run_id, identity, "uses", "纳入原结果", detail)
        for citation in citations.read(report["citations"], report["task_id"]):
            if citation.claim_path not in parts:
                continue
            historical = citation.use == "historical"
            edge(
                record_nodes.get(citation.record_id), identity,
                "discusses" if historical else "basis",
                "引述历史判断" if historical else "引用判断",
                " · ".join(filter(None, (citation.claim_path, citation.question_id))),
            )
    for run_id in scientific_code:
        identity = "code:" + run_id
        nodes[identity]["role"] = "analysis"

    def target_nodes(target):
        if target.kind == "code":
            ids = ["code:" + target.id]
        elif target.kind == "common_sample":
            ids = [sample_node(target.id, target.sample_reading)]
        elif target.kind == "visualization":
            ids = ["visualization:" + target.id]
        elif target.kind == "report":
            ids = ["report:" + target.id]
        elif target.kind == "analysis":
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
                if target.kind == "common_sample"
                or (target.kind in {"code", "visualization", "report"} and target_nodes(target))
            ),
            None,
        )
        if explicit and explicit.kind == "code" and not (
            explicit.row_indices or explicit.selection_ids
        ):
            selections = [source for source in entry.evidence_objects if (
                source.kind == "code" and source.id == explicit.id
                and (not explicit.artifact_name or explicit.artifact_name == source.artifact_name)
                and (source.row_indices or source.selection_ids)
            )]
            if len(selections) == 1:
                explicit = selections[0]
        primary = (
            PathTarget(
                kind=explicit.kind, id=explicit.id, artifact_name=explicit.artifact_name,
                selection_ids=explicit.selection_ids, row_indices=explicit.row_indices,
                **explicit.part(),
            )
            if explicit
            else next(
                (nodes[target]["target"] for target in targets if nodes[target]["target"]), None
            )
        )
        if primary is None:
            direct = next(
                (target for target in entry.targets if target.kind in {"analysis", "task"}), None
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
        if (entry := records_by_id.get(fields["record_id"])) and identity == record_nodes[entry.id]:
            fields.update(
                judgment_kind=entry.judgment_kind, qualification=entry.qualification,
                limitations=entry.limitations, judgment_checks=entry.judgment_checks,
                pending_impacts=entry.pending_impacts,
            )
        return PathNode(**fields)

    def ordered(identities):
        return [describe(identity) for identity in sorted(
            identities, key=lambda key: (nodes[key]["created_at"] or "", key)
        )]

    relations = sorted(edges.values(), key=lambda edge: edge.id)
    if node_id is not None or edge_id is not None:
        if (node_id is not None and node_id not in nodes) or (
            edge_id is not None and edge_id not in edges
        ):
            raise NotFoundError("本研究中没有该路径选择")
        adjacent = {
            identity for relation in relations for identity in (relation.source, relation.target)
        }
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
