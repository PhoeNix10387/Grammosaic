"""Independent scientific review over saved research nodes and ordinary child tasks."""

import hashlib
import json
import re

from pydantic import ValidationError
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import load_only

from grammosaic import assistant
from grammosaic.app.research.user_messages import bound_user_message
from grammosaic.app.storage import (
    ArtifactRow,
    CodeRunRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    ReportRow,
    TaskRow,
)
from grammosaic.assistant.tasks.store import ACTIVE, task_output
from grammosaic.assistant.tasks.workers import _parent, projection
from grammosaic.assistant.tasks.workers import start as start_worker
from grammosaic.assistant.tools.handlers.workers import WorkerStart
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import ConflictError
from grammosaic.research.code_inputs import value_manifest
from grammosaic.research.delegations import find as find_delegation
from grammosaic.research.reading import current_requirements
from grammosaic.research.workspace import now


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def guidance_reference(context, authoritative):
    """Reference identical guidance in model input without changing saved review facts."""
    if "expert_guidance" not in context or context["expert_guidance"] != authoritative:
        return context
    return {
        **{key: value for key, value in context.items() if key != "expert_guidance"},
        "expert_guidance_from": "Use top-level expert_guidance; it contains exactly the same "
        "guidance and versions as this context.",
    }


def compact_guidance(frame):
    """Project exact duplicate review guidance afresh after every context refresh."""
    if "expert_guidance" not in frame:
        return frame
    result = dict(frame)
    for key in ("scientific_facts", "current_author_basis"):
        if isinstance(frame.get(key), dict):
            result[key] = guidance_reference(frame[key], frame["expert_guidance"])
    return result


def compact_evidence(frame):
    """One source directory per model frame; nodes retain their exact reference edges."""
    result = dict(frame)
    directory = {entry["reference"]: entry for entry in frame.get("evidence_directory", [])}
    for field in ("scientific_facts", "current_author_basis"):
        if not isinstance(frame.get(field), dict):
            continue
        section = dict(frame[field])
        nodes = {}
        for key, original in section.get("nodes", {}).items():
            node = dict(original)
            for entry in node.pop("evidence", []):
                directory[entry["reference"]] = entry
            nodes[key] = node
        if "nodes" in section:
            section["nodes"] = nodes
        evidence = section.pop("evidence", [])
        if evidence:
            section["evidence_refs"] = [entry["reference"] for entry in evidence]
            # Current informed permissions supersede the independent directory entry.
            for entry in evidence:
                directory[entry["reference"]] = entry
        result[field] = section
    result["evidence_directory"] = list(directory.values())
    return result


def source_evidence_directory(service, ctx, references, *, review_stage="independent", loaded=None):
    """Name actual saved facts without giving the independent reader author judgments."""
    from grammosaic.assistant.tasks.session import saved_evidence
    from grammosaic.assistant.tools.worker_scope import review_saved_source_allowed
    from grammosaic.assistant.workflows.tool_feedback import evidence_reading
    from grammosaic.errors import NotFoundError

    # Reuse immutable receipts only within this assembly, never across research updates.
    loaded = {} if loaded is None else loaded

    def load(reference):
        root = reference.partition("#")[0]
        if root not in loaded:
            loaded[root] = saved_evidence(service, ctx.owner, ctx.research_id, root)
        return loaded[root]

    directory = []
    for reference in dict.fromkeys(references):
        entry = {"reference": reference}
        try:
            artifact = load(reference)
            original, seen = artifact, set()
            while original["tool"] == "evidence.result":
                root = original["input"]["result_ref"].partition("#")[0]
                if root in seen:
                    raise ValueError("Cyclic saved review evidence")
                seen.add(root)
                original = load(root)
            tool = original["tool"]
            entry["source_tool"] = tool
            entry["reading_identity"] = "immutable_saved_receipt"
            if tool == "analysis.predictive" and original.get("input"):
                entry["current_read"] = {
                    "tool": tool,
                    "arguments": original["input"],
                }
                entry["status_meaning"] = (
                    "The receipt records status at its original read time. Use current_read "
                    "for today's saved check on the same input/result; it does not recompute."
                )
            elif tool == "analysis.result" and (original.get("input") or {}).get("result_id"):
                entry["current_read"] = {
                    "tool": tool,
                    "arguments": {"result_id": original["input"]["result_id"]},
                }
            if tool == "workspace.reference":
                tool = {
                    "report": "workspace.report.read",
                    "plan": "workspace.plan.read",
                    "research_path": "workspace.path.read",
                    "activity": "workspace.activity.read",
                }.get(original["data"]["value"]["kind"], tool)
            if not review_saved_source_allowed({"review_stage": review_stage}, tool):
                entry["availability"] = (
                    "available_in_informed_review"
                    if review_saved_source_allowed({"review_stage": "informed"}, tool)
                    else "outside_independent_reading"
                )
            else:
                entry["read"] = {"tool": "evidence.result", "arguments": {"result_ref": reference}}
                # Describe source identities, never serialize source chapters or result tables.
                data = artifact.get("data") or {}
                items = data.get("items") or [data.get("value")]
                names = []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    definition = item.get("definition")
                    if isinstance(definition, dict):
                        names.append(
                            {
                                key: definition.get(key)
                                for key in (
                                    "id",
                                    "name",
                                    "object_kind",
                                    "observation_unit",
                                )
                            }
                        )
                    elif item.get("parameter"):
                        parameter = item["parameter"]
                        names.append(
                            {
                                "id": item.get("id"),
                                "name": parameter.get("Name"),
                            }
                        )
                entry["measurements"] = names
                if tool != "code.execute":
                    entry["original_request"] = original.get("input")
                else:
                    entry["reading_note"] = (
                        "Exact saved execution output; the directory does not repeat the "
                        "script. Read its supplied stdout/artifact location as needed."
                    )
                if tool.startswith("literature.") or tool in {"research.files", "web.search", "web.fetch"}:
                    reading = evidence_reading(
                        {
                            "tool": "evidence.result",
                            "status": "ok",
                            "result_ref": "review-directory",
                            "input": {"result_ref": reference},
                        },
                        loaded,
                    )
                    # Metadata must not replace the supplied, possibly narrow read.
                    entry.update(
                        {
                            key: reading[key]
                            for key in ("reading_kind", "answers", "source", "reading")
                            if key in reading
                        }
                    )
                entry["availability"] = artifact["status"]
        except NotFoundError:
            entry["availability"] = "saved_evidence_not_found"
        directory.append(entry)
    return directory


def report_review_stamp(payload):
    """Identify the immutable document originally read by a reviewer."""
    return fingerprint([payload["id"], payload["html"]])


def _report_lineage(payload):
    request = payload.get("request_id")
    if request is not None:
        return ("request_id", request, payload.get("plan_id"))
    mandate = payload.get("authored_for_delegation_id")
    task = payload.get("source_task_id")
    if mandate:
        return ("authored_for_delegation_id", mandate, payload.get("plan_id"))
    if task:
        return ("source_task_id", task, payload.get("plan_id"))
    return None


def _closure_citation(session, payload, evidence):
    """A pointer to the same report's separately gated closure is administrative."""
    closure_id = payload["materials"].get("closure_record_id")
    if not closure_id or evidence["tool"] != "research.record.read":
        return False
    reference, marker, _ = evidence["reference"].partition("#")
    return not marker and bool(
        session.scalar(
            select(ArtifactRow.ref)
            .where(
                ArtifactRow.ref == reference,
                ArtifactRow.payload["research_id"].as_string() == payload["research_id"],
                ArtifactRow.payload["status"].as_string() == "ok",
                ArtifactRow.payload["tool"].as_string() == "research.record.read",
                ArtifactRow.payload["input"]["record_id"].as_string() == closure_id,
                ArtifactRow.payload["data"]["value"]["id"].as_string() == closure_id,
                ArtifactRow.payload["data"]["value"]["closure_review"].as_string().is_not(None),
            )
            .limit(1)
        )
    )


def _report_science(session, payload):
    """Read the saved claims and scientific inputs of a structured report edition."""
    from grammosaic.app.report_narrative import PROSE, ReportDraft

    materials = payload.get("materials") or {}
    try:
        draft = ReportDraft.model_validate(materials.get("narrative"))
    except ValidationError:
        return None
    closure_refs = {
        item["reference"]
        for item in materials.get("evidence", [])
        if _closure_citation(session, payload, item)
    }

    def prose(value):
        # Keep visible wording and links while ignoring wrapping and simple typography.
        html = PROSE.render(value)
        parts = re.split(r"(<(?:pre|code)\b[^>]*>.*?</(?:pre|code)>)", html, flags=re.S)
        for index in range(0, len(parts), 2):
            part = re.sub(r"</?(?:em|strong)>", "", parts[index])
            part = re.sub(r"<(/?)h[1-6]>", r"<\1h>", part)
            parts[index] = re.sub(r"\s+", " ", part)
        return "".join(parts).strip()

    def claim(value):
        return {
            "basis": value.basis,
            "text": prose(value.text),
            "qualification": prose(value.qualification),
            "evidence_refs": sorted(set(value.evidence_refs) - closure_refs),
            "analysis_fact_refs": sorted(set(value.analysis_fact_refs)),
        }

    narrative = {
        "title": prose(draft.title),
        "answer": claim(draft.answer),
        "introduction": [claim(item) for item in draft.introduction],
        "process": [claim(item) for item in draft.process],
        "limitations": [claim(item) for item in draft.limitations],
        "findings": [
            {
                **item.model_dump(mode="json", exclude={"title", "claim"}),
                "title": prose(item.title),
                "claim": claim(item.claim),
            }
            for item in draft.findings
        ],
    }
    cited = {
        ref for item in draft.claims() for ref in [*item.evidence_refs, *item.analysis_fact_refs]
    } - closure_refs
    evidence = sorted(
        (item for item in materials.get("evidence", []) if item["reference"] in cited),
        key=lambda item: item["reference"],
    )
    bindings = [item.get("binding") or {} for item in evidence]
    analysis_ids = {item["analysis_plan"] for item in bindings if item.get("analysis_plan")}
    explicit_plan = payload.get("plan_id")
    plans = [
        plan for plan in materials.get("plans", [])
        if plan["id"] == explicit_plan or plan.get("analysis_plan_id") in analysis_ids
    ]
    material_ids = {
        item["material_id"] for item in bindings if item.get("material_id")
    } | {
        item["id"] for plan in plans for item in plan.get("variables", [])
    }
    targets = {("plan", plan["id"]) for plan in plans} | {
        ("material", identity) for identity in material_ids
    }
    research = materials.get("research") or {}
    return fingerprint({
        "question": research.get("question"),
        "guidance": [
            item for item in current_requirements(research.get("requirements", []))
            if not item.get("targets")
            or any((target["kind"], target["id"]) in targets for target in item["targets"])
        ],
        "materials": [
            {
                key: item.get(key)
                for key in ("id", "measurement", "scope", "included_codes", "adoption")
            }
            for item in research.get("bag", []) if item["id"] in material_ids
        ],
        "plans": [plan_scope(item) for item in plans],
        "narrative": narrative,
        "evidence": evidence,
        "artifacts": sorted(
            (item["run_id"], item["name"], item.get("sha256"))
            for item in materials.get("code_artifacts", [])
            if any(
                item["run_id"] == artifact.run_id and item["name"] == artifact.name
                for finding in draft.findings for artifact in finding.artifacts
            )
        ),
        "results": materials.get("results", []),
        "fulfilled_results": sorted(materials.get("fulfilled_result_ids", [])),
    })


def _report_editions(session, saved):
    """Match prior immutable documents in the same authored work."""
    origin = saved.payload
    editions = {saved.id: report_review_stamp(origin)}
    lineage = _report_lineage(origin)
    if lineage is None:
        return editions, editions[saved.id]
    field, identity, plan_id = lineage
    lineage_value = ReportRow.payload[field]
    lineage_value = (
        lineage_value.as_integer() if field == "request_id" else lineage_value.as_string()
    )
    candidates = session.scalars(
        select(ReportRow).where(
            ReportRow.research_id == saved.research_id,
            ReportRow.id != saved.id,
            lineage_value == identity,
            ReportRow.payload["materials"]["narrative"].as_string().is_not(None),
        )
    )
    science = _report_science(session, origin)
    if science is None:
        return editions, editions[saved.id]
    for candidate in candidates:
        if _report_lineage(candidate.payload) == (field, identity, plan_id) and (
            _report_science(session, candidate.payload) == science
        ):
            editions[candidate.id] = report_review_stamp(candidate.payload)
    return editions, fingerprint([lineage, science])


def _reviewed_edition(task, editions):
    for identity, stamp in editions.items():
        if task["worker"]["review"]["nodes"].get("report:" + identity) == stamp:
            return identity
    return None


REPORT_BODY_REQUIRED = "Read the rendered body of this saved report before publication."


def _report_body_read(session, task_id, report_id):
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


def report_review_node(session, research_id, report_id=None):
    """Select an exact authored document, or the latest; progress exports are excluded."""
    row = session.execute(
        select(
            ReportRow.id,
            ReportRow.payload["html"].as_string(),
            ReportRow.payload["materials"]["evidence"],
            ReportRow.payload["materials"]["closure_record_id"].as_string(),
        )
        .where(
            ReportRow.research_id == research_id,
            ReportRow.payload["materials"]["narrative"].as_string().is_not(None),
            *([ReportRow.id == report_id] if report_id is not None else []),
        )
        .order_by(ReportRow.payload["created_at"].as_string().desc(), ReportRow.id.desc())
        .limit(1)
    ).first()
    if row is None:
        if report_id is not None:
            raise ConflictError("Select an existing authored report in this research")
        return None
    identity, html, evidence, closure_id = row
    refs = list(dict.fromkeys(item["reference"] for item in evidence or []))
    results = list(
        dict.fromkeys(
            item["binding"]["analysis_result"]
            for item in evidence or []
            if (item.get("binding") or {}).get("analysis_result")
        )
    )
    return (
        "report:" + identity,
        report_review_stamp({"id": identity, "html": html}),
        {
            "report_id": identity,
            **({"closure_record_id": closure_id} if closure_id else {}),
            "evidence_refs": refs,
            "results": [
                {"tool": "analysis.result", "arguments": {"result_id": result}}
                for result in results
            ],
            "report_reading": "The saved document is supplied in the informed reading.",
        },
    )


def require_report_covered(session, research, report_id, *, task_context=None):
    """Require review of this actual document, with ordinary recorded disagreement allowed."""
    from grammosaic.research.records import read_records

    saved = session.get(ReportRow, report_id)
    if saved is None or saved.research_id != research.id:
        raise ToolFailure("invalid_reference", "Report does not belong to this research")
    reader_id = (
        task_context["task_id"]
        if task_context and saved.payload.get("publication") == "draft"
        else None
    )
    checked_caption = saved.payload.get("checked_caption_changes") or {}
    previous_read = (
        checked_caption.get("base_report_id")
        if task_context
        and saved.payload.get("source_task_id") == reader_id
        and saved.payload.get("source_task_generation") == task_context["generation"]
        else None
    )
    if reader_id and not (
        _report_body_read(session, reader_id, report_id)
        or (previous_read and _report_body_read(session, reader_id, previous_read))
    ):
        raise ToolFailure("review_pending", REPORT_BODY_REQUIRED)
    if not assistant.MULTI_AGENT_ENABLED:
        return []
    editions, _ = _report_editions(session, saved)
    review = TaskRow.payload["worker"]["review"]
    exact_key = "report:" + report_id
    rows = session.scalars(
        select(TaskRow).where(
            TaskRow.research_id == research.id,
            or_(
                *[
                    review["nodes"]["report:" + identity].as_string() == stamp
                    for identity, stamp in editions.items()
                ],
                (
                    review["consultation"].as_boolean().is_(True)
                    & (review["facts"]["nodes"][exact_key]["report_id"].as_string() == report_id)
                ),
            ),
        )
    ).all()
    retried = {(row.payload.get("worker", {}).get("review") or {}).get("retry_of") for row in rows}
    records = {item.id: item for item in read_records(session, research)}
    eligible, warnings = False, []
    for row in rows:
        if row.id in retried:
            continue
        review = row.payload["worker"]["review"]
        identity = _reviewed_edition(row.payload, editions)
        # Older whole-study consultations did not stamp facts already queued for review.
        if (
            identity is None
            and review.get("consultation")
            and review.get("facts", {}).get("nodes", {}).get(exact_key, {}).get("report_id")
            == report_id
        ):
            identity = report_id
        if identity is None:
            continue
        eligible = True
        if row.status in ACTIVE:
            break
        if reader_id and not session.scalar(
            select(ArtifactRow.ref).where(
                ArtifactRow.task_id == reader_id,
                ArtifactRow.payload["tool"].as_string() == "research.worker.read",
                ArtifactRow.payload["status"].as_string() == "ok",
                ArtifactRow.payload["input"]["worker_id"].as_string() == row.id,
                ArtifactRow.payload["data"]["value"]["status"].as_string() == row.status,
                ArtifactRow.payload["data"]["value"]["generation"].as_integer() == row.generation,
            ).limit(1)
        ):
            raise ToolFailure(
                "review_pending",
                "Read this terminal independent review with research.worker.read before publication.",
            )
        output = (row.payload.get("result") or {}).get("worker_output") or {}
        read = _report_body_read(session, row.id, identity)
        succeeded = (
            row.status == "succeeded"
            and bool(output)
            and (row.payload.get("result") or {}).get("disposition") != "blocked"
        )
        resolution = row.payload.get("review_resolution") or {}
        treatment = bool(resolution.get("record_ids")) and all(
            identity in records
            and records[identity].status == "active"
            and records[identity].action != "retire"
            for identity in resolution["record_ids"]
        )
        if succeeded and read and (not output.get("review_concerns") or treatment):
            continue
        if treatment and (not succeeded or not read):
            warnings.append(
                "报告独立科学审阅未完成；助手已记录影响与处置：" + resolution["summary"]
            )
            continue
        break
    else:
        if eligible:
            return warnings
    raise ToolFailure(
        "review_pending",
        "This saved report has not received an informed scientific reading of its actual "
        "body, or its concerns remain unhandled. Complete the report-stage review and "
        "record its treatment, then finalize the same report_id. Do not regenerate an "
        "unchanged report or treat a closure review as review of the document.",
    )


def plan_scope(plan):
    if not plan.get("definition") or not plan.get("variables"):
        return None
    return {
        "definition": plan["definition"],
        "scope": plan.get("scope"),
        "variables": [
            {key: value.get(key) for key in ("id", "measurement", "scope")}
            for value in plan["variables"]
        ],
    }


def _adopted_plan(session, research_id, plan, scope):
    """Use the compiled method and its current-revision scientific evidence."""
    from grammosaic.app.relationships.service import published_result_matches

    identity = plan.get("analysis_plan_id")
    if not identity:
        return None
    compiled = session.get(RelationshipPlanRow, identity)
    if compiled is None or compiled.research_id != research_id:
        return None
    preparation = compiled.payload["preparation"]
    method = compiled.payload.get("workspace_plan")
    if (
        not method
        or method["id"] != plan["id"]
        or plan_scope(method) != scope
        or preparation["preparation_job_id"] != plan.get("preparation_job_id")
    ):
        return None
    jobs = list(
        session.execute(
            select(RelationshipJobRow, RelationshipResultRow)
            .options(
                load_only(
                    RelationshipJobRow.id,
                    RelationshipJobRow.kind,
                    RelationshipJobRow.status,
                    RelationshipJobRow.generation,
                    RelationshipJobRow.payload,
                )
            )
            .outerjoin(
                RelationshipResultRow,
                RelationshipResultRow.id == RelationshipJobRow.payload["result_handle"].as_string(),
            )
            .where(
                RelationshipJobRow.research_id == research_id,
                RelationshipJobRow.plan_id == identity,
                RelationshipJobRow.payload["revision"].as_integer() == compiled.revision,
                or_(
                    (RelationshipJobRow.kind == "input") & (RelationshipJobRow.status == "ready"),
                    RelationshipJobRow.payload["result_handle"].as_string().is_not(None),
                ),
            )
            .order_by(RelationshipJobRow.id)
        )
    )
    ready = {
        job.id: job.payload["input_id"]
        for job, _ in jobs
        if job.kind == "input" and job.payload.get("input_id")
    }
    inputs, results = {}, {}
    for job_id, input_id in ready.items():
        inputs.setdefault(
            input_id, {"tool": "analysis.input", "arguments": {"input_job_id": job_id}}
        )
    for job, result in jobs:
        if result is not None and published_result_matches(job, result):
            input_id = result.payload["input_id"]
            if ready.get(result.payload["input_job_id"]) == input_id:
                content_id = result.payload["content_result_id"]
                results.setdefault(
                    (input_id, content_id),
                    {"tool": "analysis.result", "arguments": {"result_id": result.id}},
                )
    facts = {
        "preparation": preparation,
        "compiled_method": {
            "tool": "analysis.plan",
            "arguments": {"plan_id": identity, "revision": compiled.revision},
        },
        "inputs": [{"input_id": key, "read": inputs[key]} for key in sorted(inputs)],
        "results": [
            {"input_id": key[0], "content_result_id": key[1], "read": results[key]}
            for key in sorted(results)
        ],
    }
    science = [
        compiled.payload["specification"],
        {key: value for key, value in preparation.items() if key != "preparation_job_id"},
        sorted(inputs),
        sorted(results),
    ]
    return facts, science


_SCIENTIFIC_FIELDS = (
    "id",
    "status",
    "action",
    "judgment_kind",
    "research_question",
    "summary",
    "content",
    "text",
    "basis",
    "evidence_scope",
    "qualification",
    "limitations",
    "targets",
    "evidence_refs",
    "bindings",
    "related_record_ids",
    "challenges_record_ids",
    "concern",
    "closure_review",
    "review_reasons",
    "reconsider_when",
)


def record_basis(records, record):
    """Current explicit support and objections; unrelated notes do not change coverage."""
    from grammosaic.assistant.tasks.memory import select_entries
    from grammosaic.research.memory_contracts import MemoryEntry

    entries = [MemoryEntry.model_validate(value) for value in records]
    related = select_entries(
        entries,
        record_ids=[record["id"]],
        include_global=False,
        scoped=True,
        include_related_concerns=False,
    )
    return [
        {key: value.get(key) for key in _SCIENTIFIC_FIELDS
         if key != "evidence_scope" or value.get(key) is not None}
        for value in sorted(
            (item.model_dump(mode="json") for item in related), key=lambda v: v["id"]
        )
    ]


def record_stamp(research, records, record):
    related = record_basis(records, record)
    targets = {(target["kind"], target["id"]) for item in related for target in item["targets"]}
    guidance = [
        item
        for item in current_requirements(research.get("requirements", []))
        if not item.get("targets")
        or any((target["kind"], target["id"]) in targets for target in item["targets"])
    ]
    scopes = [
        {
            "id": plan["id"],
            "definition": plan.get("definition"),
            "scope": plan.get("scope"),
            "variables": [
                {key: value.get(key) for key in ("id", "measurement", "scope")}
                for value in plan.get("variables", [])
            ],
        }
        for plan in research.get("plans", [])
        if ("plan", plan["id"]) in targets
    ]
    return fingerprint(
        [{"goal": research.get("question"), "expert_guidance": guidance}, related, scopes]
    )


def require_closure_covered(session, research, record, records):
    """Check coverage and actual treatment in the report's commit transaction."""
    if not assistant.MULTI_AGENT_ENABLED:
        return []
    key = "closure:" + record.id
    values = [item.model_dump(mode="json") for item in records]
    stamp = record_stamp(research.payload, values, record.model_dump(mode="json"))
    rows = session.execute(
        select(
            TaskRow.id,
            TaskRow.status,
            TaskRow.payload["result"],
            TaskRow.payload["review_resolution"],
            TaskRow.payload["worker"]["review"]["retry_of"].as_string(),
        ).where(
            TaskRow.research_id == research.id,
            or_(
                TaskRow.payload["worker"]["review"]["nodes"][key].as_string() == stamp,
                TaskRow.payload["review_resolution_nodes"][key].as_string() == stamp,
            ),
        )
    )
    by_id = {item.id: item for item in records}
    rows = list(rows)
    retried = {row[4] for row in rows}
    eligible, warnings = False, []
    for identity, status, result, resolution, _ in rows:
        if identity in retried:
            continue
        eligible = True
        output = (result or {}).get("worker_output")
        succeeded = (
            status == "succeeded"
            and (result or {}).get("disposition") != "blocked"
            and bool(output)
        )
        treatment = (
            bool(resolution)
            and bool(resolution.get("record_ids"))
            and all(
                identity in by_id
                and by_id[identity].status == "active"
                and by_id[identity].action != "retire"
                for identity in resolution["record_ids"]
            )
        )
        if succeeded and (not output.get("review_concerns") or treatment):
            continue
        if status not in ACTIVE and treatment:
            warnings.append("独立审阅未完成；主助手已记录实际影响与处置：" + resolution["summary"])
            continue
        break
    else:
        if eligible:
            return warnings
    raise ToolFailure(
        "review_pending",
        "The current closure basis lacks an independent review or current recorded treatment. "
        "Reread guidance and related records, continue the original research loop to review "
        "the changed basis or handle the actual failure, or save an interim report.",
    )


def _research_intent(session, research, parent):
    """Keep the task-linked research request separate from the current workspace goal."""
    if delegation_id := parent.payload.get("delegation_id"):
        delegation = find_delegation(research, delegation_id)
        return {
            "source": "research_delegation",
            "delegation_id": delegation_id,
            "text": delegation["request"],
            "origin": delegation["origin"],
            "deliverable": delegation["deliverable"],
            "source_task_id": delegation.get("source_task_id"),
            "message_event_id": delegation.get("message_event_id"),
        }
    if message := bound_user_message(session, parent):
        return {
            "source": "actual_user_message",
            "text": message.text,
            "source_task_id": message.task_id,
            "message_event_id": message.event_id,
            "generation": message.generation,
        }
    return None


def with_source_directories(service, ctx, review):
    """Expand selected review sources once, after deciding that a review is needed."""
    nodes = review["facts"]["nodes"]
    pending = {
        key: node for key, node in nodes.items()
        if "evidence_refs" in node and "evidence" not in node
    }
    if not pending:
        return review
    directory = {
        item["reference"]: item
        for item in source_evidence_directory(
            service, ctx, [ref for node in pending.values() for ref in node["evidence_refs"]]
        )
    }
    return {
        **review,
        "facts": {**review["facts"], "nodes": {
            **nodes,
            **{key: {
                **node,
                "evidence": [directory[ref] for ref in dict.fromkeys(node["evidence_refs"])],
            } for key, node in pending.items()},
        }},
    }


def _record_review_node(research, records, record):
    key = ("closure:" if record.get("closure_review") else "finding:") + record["id"]
    fact = {field: record.get(field) for field in ("targets", "bindings")}
    fact["evidence_refs"] = list(
        dict.fromkeys(
            reference
            for support in record_basis(records, record)
            for reference in support.get("evidence_refs", [])
        )
    )
    return key, record_stamp(research, records, record), fact


def snapshot(runtime, ctx, research=None, *, consultation=False, report_id=None,
             include_evidence=True):
    """Read actual scientific objects, excluding names, layout and execution chatter."""
    service = runtime.store.service
    if research is None:
        research = service.get(ctx.owner, ctx.research_id)
    guidance = current_requirements(research.get("requirements", []))
    basis = {"goal": research.get("question"), "expert_guidance": guidance}
    nodes, facts, reasoning = {}, {}, {}
    with service.database.session() as session:
        from grammosaic.research.records import read_records

        row = service.owned(session, ctx.owner, ctx.research_id)
        intent = None
        if ctx.task_id is not None:
            parent = runtime.store.owned(session, ctx.owner, ctx.research_id, ctx.task_id)
            intent = _research_intent(session, row, parent)
        if report_id is not None:
            key, stamp, fact = report_review_node(session, ctx.research_id, report_id)
            nodes[key], facts[key] = stamp, fact
            if closure_id := fact.get("closure_record_id"):
                records = [item.model_dump(mode="json") for item in read_records(session, row)]
                closure = next(
                    (
                        item for item in records
                        if item["id"] == closure_id and item["status"] == "active"
                        and item.get("closure_review") and item.get("action") != "retire"
                    ),
                    None,
                )
                if closure:
                    closure_key, stamp, closure_fact = _record_review_node(
                        research, records, closure
                    )
                    nodes[closure_key], facts[closure_key] = stamp, closure_fact
                    reasoning[closure_key] = {
                        field: closure.get(field) for field in _SCIENTIFIC_FIELDS
                    }
            review = {
                "subject": "report",
                "nodes": nodes,
                "facts": {**basis, "research_intent": intent, "nodes": facts},
                "reasoning": reasoning,
            }
            return with_source_directories(service, ctx, review) if include_evidence else review
        records = [r.model_dump(mode="json") for r in read_records(session, row)]
        for plan in research.get("plans", []):
            value = plan_scope(plan)
            if value is None:
                continue
            execution = _adopted_plan(session, ctx.research_id, plan, value)
            if execution is None and not consultation:
                continue
            key = "scope:plan:" + plan["id"]
            facts[key] = dict(value)
            if execution is not None:
                execution_facts, execution_science = execution
                nodes[key] = fingerprint([basis, value, execution_science])
                facts[key]["execution"] = execution_facts
            reasoning[key] = {
                "question": plan.get("question"),
                "choices": plan.get("choice_reasons"),
            }
        code_query = (
            select(
                CodeRunRow.id,
                CodeRunRow.payload["inputs"],
                CodeRunRow.payload["resolved_files"],
                CodeRunRow.payload["source_refs"],
                CodeRunRow.payload["science_choices"],
            )
            .where(CodeRunRow.research_id == ctx.research_id)
            .order_by(CodeRunRow.payload["created_at"].as_string(), CodeRunRow.id)
        )
        if not consultation:
            code_query = code_query.where(CodeRunRow.payload["status"].as_string() == "succeeded")
        code = list(session.execute(code_query))
        document = report_review_node(session, ctx.research_id)
    if document is not None:
        key, stamp, fact = document
        nodes[key] = stamp
        facts[key] = fact
    # Open code is evidence for a scientific checkpoint or an explicit consultation.
    for run_id, inputs, files, source_refs, choices in code:
        if not inputs and not files and choices is None:
            continue
        value = {
            "inputs": inputs,
            "files": [
                {key: f.get(key) for key in ("name", "kind", "sha256", "rows", "provenance")}
                for f in (files or [])
            ],
        }
        declared = None
        if choices is not None:
            declared = {key: value for key, value in choices.items() if key != "rationale"}
            value["science_choices"] = declared
        # A presentation-only script change does not create new scientific scope.
        # Changes to inputs or declared choices do, without hashing the script or its rationale.
        key = "scope:code:" + fingerprint(value)
        if key in nodes:
            continue
        nodes[key] = fingerprint([basis, value])
        # Inline inputs and file provenance can contain per-observation tables.
        # The stamp above keeps the exact basis; the reviewer gets a directory.
        facts[key] = {
            "input_manifest": [
                item.model_dump(mode="json") for item in value_manifest(inputs or {})
            ],
            "source_refs": source_refs or [],
            "files": [
                {key: f[key] for key in ("name", "kind", "sha256", "rows")} for f in value["files"]
            ],
            "science_choices_declared": declared is not None,
            "science_choices": declared,
            "run_id": run_id,
        }
        if choices is not None and choices.get("rationale"):
            reasoning[key] = {"rationale": choices["rationale"]}
    current = [r for r in records if r["status"] != "superseded" and r.get("action") != "retire"]
    for record in current:
        if not (
            record.get("closure_review")
            or (
                record.get("record_type") == "finding"
                and record.get("judgment_kind") != "hypothesis"
                and (
                    consultation
                    or record.get("basis") in {"inference", "researcher_decision"}
                    or any(t.get("kind") == "result" for t in record.get("targets", []))
                    or any(b.get("analysis_result") for b in record.get("bindings", []))
                )
            )
        ):
            continue
        # A saved inventory, schema check or source observation is evidence, not
        # an adopted scientific choice or an analytical inference. Explicit
        # consultation can still inspect it without guessing intent from prose.
        key, stamp, fact = _record_review_node(research, records, record)
        value = {key: record.get(key) for key in _SCIENTIFIC_FIELDS}
        nodes[key] = stamp
        # Supporting knowledge is inspectable without disclosing the author's
        # interpretation or unrelated records during the independent reading.
        facts[key] = fact
        reasoning[key] = value
    # Objections and ignored alternatives are available, without priming phase one
    # with the author's answer to them. Complete records remain phase-two readers.
    questions = [
        {"id": r["id"], "question": r["concern"]["question"]}
        for r in current
        if r.get("concern") and r["concern"]["status"] == "open"
    ]
    reasoning["other_choices"] = [
        {
            "id": r["id"],
            "summary": r.get("summary") or r["text"],
            "concern": r.get("concern"),
            "qualification": r.get("qualification"),
            **({"evidence_scope": r["evidence_scope"]} if r.get("evidence_scope") else {}),
            "read": {"tool": "research.record.read", "arguments": {"record_id": r["id"]}},
        }
        for r in current
        if r.get("record_type") == "reason"
    ]
    review = {
        "nodes": nodes,
        "facts": {
            **basis,
            "research_intent": intent,
            "nodes": facts,
            "unresolved_questions": questions,
            "materials": [
                {key: m.get(key) for key in ("id", "measurement", "name", "scope")}
                for m in research.get("materials", [])
            ],
        },
        "reasoning": reasoning,
    }
    return with_source_directories(service, ctx, review) if include_evidence else review


def author_context(runtime, ctx, review):
    """Current author records for the original review, without expanding its coverage."""
    from grammosaic.assistant.tasks.memory import select_entries
    from grammosaic.research.objects import RecordTarget
    from grammosaic.research.records import read_records

    service = runtime.store.service
    research = service.get(ctx.owner, ctx.research_id)
    # A consultation considered the original fact set, even when those nodes
    # already had review coverage. Automatic reviews concern only changed nodes.
    keys = set(review["nodes"])
    if review.get("consultation"):
        keys.update(review["facts"]["nodes"])
    record_ids, targets, code_runs = set(), [], set()
    documents = []
    for key in keys:
        # New interpretations and expert corrections can address the reviewed
        # result directly without replacing or linking to an author's old claim.
        targets.extend(
            RecordTarget.model_validate(target)
            for target in review["facts"]["nodes"].get(key, {}).get("targets", [])
        )
        if key.startswith(("finding:", "closure:")):
            record_ids.add(key.partition(":")[2])
        elif key.startswith("scope:plan:"):
            targets.append(RecordTarget(kind="plan", id=key.removeprefix("scope:plan:")))
        elif key.startswith("scope:code:"):
            fact = review["facts"]["nodes"][key]
            identity = fact["run_id"]
            code_runs.add(identity)
            targets.append(RecordTarget(kind="code", id=identity))
        elif key.startswith("report:"):
            fact = review["facts"]["nodes"][key]
            targets.append(RecordTarget(kind="report", id=fact["report_id"]))
            documents.append(
                {
                    "report_id": fact["report_id"],
                    "read": {
                        "tool": "workspace.report.read",
                        "arguments": {"report_id": fact["report_id"], "reading": "body"},
                    },
                    "evidence_refs": fact.get("evidence_refs", []),
                }
            )
    # A report's materials snapshot may include uncited records. Only actual
    # cited record-read receipts and direct report targets establish relevance.
    loaded_sources = {}
    for document in documents:
        for source in source_evidence_directory(
            service, ctx, document["evidence_refs"], review_stage="informed", loaded=loaded_sources
        ):
            if source.get("source_tool") == "research.record.read":
                identity = (source.get("original_request") or {}).get("record_id")
                if identity:
                    record_ids.add(identity)
    with service.database.session() as session:
        row = service.owned(session, ctx.owner, ctx.research_id)
        entries = read_records(session, row)
        plans = {plan["id"]: plan for plan in research.get("plans", [])}
        plan_states = {}
        for key in keys:
            if key.startswith("scope:plan:"):
                plan = plans.get(key.removeprefix("scope:plan:"))
                value = plan_scope(plan) if plan else None
                if value is not None:
                    plan_states[key] = (
                        plan,
                        value,
                        _adopted_plan(session, ctx.research_id, plan, value),
                    )
        existing_code = (
            set(
                session.scalars(
                    select(CodeRunRow.id).where(
                        CodeRunRow.research_id == ctx.research_id, CodeRunRow.id.in_(code_runs)
                    )
                )
            )
            if code_runs
            else set()
        )
    records = [item.model_dump(mode="json") for item in entries]
    by_id = {item["id"]: item for item in records}
    selected = select_entries(
        entries, record_ids=record_ids, targets=targets, include_global=False, scoped=True
    )
    selected_ids = {item.id for item in selected}
    reason_ids = {
        item.id
        for item in entries
        if item.record_type == "reason" and selected_ids.intersection(item.related_record_ids)
    }
    if reason_ids - selected_ids:
        selected = select_entries(
            entries, record_ids=selected_ids | reason_ids, include_global=False, scoped=True
        )
    targets.extend(target for item in selected for target in item.targets)
    target_keys = {(target.kind, target.id) for target in targets}
    guidance = [
        item
        for item in current_requirements(research.get("requirements", []))
        if not item.get("targets")
        or any((target["kind"], target["id"]) in target_keys for target in item["targets"])
    ]
    reasoning, states = {}, {}

    def record_reading(value, fields):
        reading = {field: value.get(field) for field in fields}
        if reading.get("content") and reading.get("text") == reading["content"]:
            reading.pop("text")
        return reading

    for key in keys:
        original = review["nodes"].get(key)
        state = {"original_stamp": original, "current_stamp": None, "status": "removed"}
        if key.startswith(("finding:", "closure:")):
            value = by_id.get(key.partition(":")[2])
            if value:
                state["record_status"] = value["status"]
                state["replacement_record_id"] = value.get("superseded_by")
                if value["status"] == "superseded":
                    state["status"] = "replaced"
                elif value.get("action") == "retire":
                    state["status"] = "retired"
                else:
                    state["current_stamp"] = record_stamp(research, records, value)
                    state["status"] = (
                        "unchanged" if state["current_stamp"] == original else "changed"
                    )
                    reasoning[key] = record_reading(value, _SCIENTIFIC_FIELDS)
        elif key.startswith("scope:plan:"):
            if key in plan_states:
                plan, value, execution = plan_states[key]
                if execution is not None:
                    state["current_stamp"] = fingerprint(
                        [
                            {
                                "goal": research.get("question"),
                                "expert_guidance": current_requirements(
                                    research.get("requirements", [])
                                ),
                            },
                            value,
                            execution[1],
                        ]
                    )
                state["status"] = "unchanged" if state["current_stamp"] == original else "changed"
                reasoning[key] = {
                    "question": plan.get("question"),
                    "choices": plan.get("choice_reasons"),
                }
        elif key.startswith("scope:code:"):
            identity = review["facts"]["nodes"][key]["run_id"]
            if identity in existing_code:
                # Saved inputs remain readable under their original identity.
                # Do not hash or inline scientific tables to refresh author prose.
                state["status"] = "original_saved_input"
                if key in review["reasoning"]:
                    reasoning[key] = review["reasoning"][key]
        elif key.startswith("consult:"):
            state["status"] = "consultation"
        elif key.startswith("report:"):
            state["status"] = "immutable_saved_document"
            state["current_stamp"] = original
        if original is None and state["status"] in {"changed", "unchanged"}:
            state["status"] = "context_only"
        states[key] = state
    related = []
    for item in selected:
        if {"finding:" + item.id, "closure:" + item.id}.intersection(
            keys
        ) and item.status != "superseded":
            continue
        value = item.model_dump(mode="json")
        fields = ("id", "status", "action", "supersedes", "superseded_by")
        if item.status != "superseded":
            fields = (*fields, *_SCIENTIFIC_FIELDS)
        related.append(
            {
                **record_reading(value, fields),
                "read": {"tool": "research.record.read", "arguments": {"record_id": item.id}},
            }
        )
    if "consultation" in review["reasoning"]:
        reasoning["consultation"] = review["reasoning"]["consultation"]
    return {
        "reasoning": reasoning,
        "documents": documents,
        "related_records": related,
        "evidence": source_evidence_directory(
            service,
            ctx,
            [reference for item in selected for reference in item.evidence_refs]
            + [reference for document in documents for reference in document["evidence_refs"]],
            review_stage="informed",
            loaded=loaded_sources,
        ),
        "reviewed_nodes": states,
        "goal": research.get("question"),
        "expert_guidance": guidance,
        "coverage_note": "Original review coverage is unchanged. Changed nodes and current "
        "related or replacement records are context for reassessment, not already reviewed "
        "scientific inputs. Read their evidence before assessing them; report unreviewed gaps.",
    }


def reviews(runtime, ctx):
    with runtime.store.database.session() as session:
        runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        worker = TaskRow.payload["worker"]
        review = worker["review"]
        fields = (
            "result",
            "review_resolution",
            "review_resolution_nodes",
            "reviewer_initial",
            "partial_delivery",
            "error",
            "worker_consumed_by",
        )
        return [
            {
                "id": row[0],
                "generation": row[1],
                "status": row[2],
                "worker": {
                    "title": row[3],
                    "question": row[4],
                    "review": {
                        "nodes": row[5],
                        "retry_of": row[6],
                        "consultation": row[7],
                    },
                },
                **dict(zip(fields, row[8:], strict=True)),
            }
            for row in session.execute(
                select(
                    TaskRow.id,
                    TaskRow.generation,
                    TaskRow.status,
                    worker["title"].as_string(),
                    worker["question"].as_string(),
                    review["nodes"],
                    review["retry_of"].as_string(),
                    review["consultation"].as_boolean(),
                    *(TaskRow.payload[key] for key in fields),
                )
                .where(
                    TaskRow.research_id == ctx.research_id,
                    review.as_string().is_not(None),
                )
                .order_by(TaskRow.id)
            )
        ]


def _outstanding(task):
    output = (task.get("result") or {}).get("worker_output") or {}
    return (
        task["status"] != "succeeded"
        or (task.get("result") or {}).get("disposition") == "blocked"
        or not output
        or bool(output.get("review_concerns"))
    )


def status(tasks, nodes=None):
    """Unresolved opinions remain visible across turns, not only after child completion."""
    result = []
    retried = {task["worker"]["review"].get("retry_of") for task in tasks}
    for task in tasks:
        review = task["worker"]["review"]
        covered = review["nodes"]
        current = nodes is None or any(nodes.get(key) == stamp for key, stamp in covered.items())
        if task.get("review_resolution") or task["id"] in retried:
            continue
        # An automatic snapshot can establish supersession only for automatic review nodes.
        if (
            not current
            and not review.get("consultation")
            and not any(key.startswith("report:") for key in covered)
            and task["status"] not in (*ACTIVE, "succeeded")
            and not (
                task.get("reviewer_initial")
                or (task.get("partial_delivery") or {}).get("items")
                or (task.get("result") or {}).get("worker_output")
            )
        ):
            continue
        if _outstanding(task) or (current and not task.get("worker_consumed_by")):
            item = projection(task)
            if nodes is not None:
                item["current_basis"] = current
            result.append(item)
    return result


def refresh(runtime, ctx, *, request=None, research=None, saved=None, stage_baseline=None):
    """Coalesce a delivered stage's scientific changes or an explicit request."""
    if not assistant.MULTI_AGENT_ENABLED:
        return []
    if ctx.worker_scope is not None or ctx.task_id is None:
        return []
    if request is None:
        with runtime.store.database.session() as session:
            parent = runtime.store.owned(session, ctx.owner, ctx.research_id, ctx.task_id)
            delegation_id = parent.payload.get("delegation_id")
            if delegation_id:
                current = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
                if any(
                    item["id"] == delegation_id and item["status"] == "completed"
                    for item in current.payload.get("delegations", [])
                ):
                    return []
    if saved is None:
        saved = snapshot(
            runtime, ctx, research, consultation=request is not None,
            report_id=request.report_id if request is not None else None,
            include_evidence=request is not None and request.report_id is None,
        )
    previous = reviews(runtime, ctx)
    report_key = next((key for key in saved["nodes"] if key.startswith("report:")), None)
    report_basis, report_matches, report_aliases = None, {}, {}
    if report_key is not None:
        with runtime.store.database.session() as session:
            document = session.get(ReportRow, report_key.partition(":")[2])
            editions, report_basis = _report_editions(session, document)

        report_matches = {
            task["id"]: identity
            for task in previous
            if (identity := _reviewed_edition(task, editions)) is not None
        }
        report_aliases = {"report:" + identity: stamp for identity, stamp in editions.items()}
    covered = {
        (key, stamp)
        for task in previous
        for key, stamp in {
            **task["worker"]["review"]["nodes"],
            **(task.get("review_resolution_nodes") or {}),
        }.items()
    }
    if report_matches:
        covered.add((report_key, saved["nodes"][report_key]))
    changed = {key: stamp for key, stamp in saved["nodes"].items() if (key, stamp) not in covered}
    report_fact = saved["facts"]["nodes"].get(report_key, {})
    report_records = {
        key for key, fact in saved["facts"]["nodes"].items()
        if key.startswith(("closure:", "finding:"))
        and (
            key == "closure:" + (report_fact.get("closure_record_id") or "")
            or any(
                target["kind"] == "report" and "report:" + target["id"] in report_aliases
                for target in fact.get("targets", [])
            )
        )
    }
    non_code = {key for key in changed if not key.startswith("scope:code:")}
    report_checkpoint = bool(non_code) and non_code <= ({report_key} | report_records)
    if report_checkpoint:
        # Attached reports and their records supply their own evidence references.
        # Earlier open-code probes do not need a fresh whole-study inventory.
        changed = {key: changed[key] for key in changed if key in non_code}
    if request is None and not any(
        not key.startswith("scope:code:")
        and (stage_baseline is None or stage_baseline.get(key) != stamp)
        for key, stamp in changed.items()
    ):
        # An open-code run may be a probe, a replot, or an interim analysis.
        # Include completed code when a scientific checkpoint actually changes.
        changed = {}
    requested_nodes = {}
    retry = None
    started_report_review = None
    if request is not None and (not request.report_id or request.retry_worker_id):
        key = "consult:" + fingerprint(
            [request.question, request.report_id] if request.report_id else request.question
        )
        # Reuse the same consultation on unchanged facts; failures need an explicit
        # retry, not a paid automatic retry on every native-loop iteration.
        stamp = fingerprint([saved["nodes"], saved["facts"], request.question, request.rationale])
        requested_nodes[key] = stamp
        if (key, stamp) not in covered:
            changed[key] = stamp
        if request.retry_worker_id:
            retry = next((task for task in previous if task["id"] == request.retry_worker_id), None)
            missing_report_read = False
            if request.report_id and retry and retry["id"] in report_matches:
                with runtime.store.database.session() as session:
                    missing_report_read = not _report_body_read(
                        session, retry["id"], report_matches[retry["id"]]
                    )
            if (
                not retry
                or retry["status"] in ACTIVE
                or (request.report_id and retry["id"] not in report_matches)
                or (
                    retry["status"] == "succeeded"
                    and (retry.get("result") or {}).get("disposition") != "blocked"
                    and not missing_report_read
                )
            ):
                raise ConflictError("Select an ended review with an actual failure")
            if any(task["worker"]["review"].get("retry_of") == retry["id"] for task in previous):
                return status(previous, saved["nodes"])
            changed.update({key: stamp})
            changed.update(saved["nodes"])
    if request is not None and changed and any(task["status"] in ACTIVE for task in previous):
        raise ConflictError(
            "An independent review is already running; read it before requesting another"
        )
    if changed and not any(task["status"] in ACTIVE for task in previous):
        with runtime.store.database.session() as session:
            active = session.scalar(
                select(func.count())
                .select_from(TaskRow)
                .where(
                    TaskRow.research_id == ctx.research_id,
                    TaskRow.status.in_(ACTIVE),
                    TaskRow.payload["worker"].as_string().is_not(None),
                )
            )
            capacity = active < 2
        if capacity:
            report_only = report_key in changed and set(changed) <= ({report_key} | report_records)
            question = (
                request.question
                if request
                else "Review the scientific claims of the supplied saved report. First inspect "
                "its bound measurement and result evidence; then read the actual document in "
                "the informed phase. Identify consequential mismatches in measurement meaning, "
                "comparison, uncertainty or inference. Assess its scientific argument using "
                "supplied literature, expert guidance and actual analyses. "
                "Reuse existing scientific work; "
                "do not restart a whole-study review or demand extra analyses for completeness."
                if report_only
                else "Independently assess whether the question, measures, sample, method "
                "and conclusion fit together, using supplied literature, expert guidance "
                "and actual analyses. "
                "Identify a consequential gap or plausible "
                "alternative that could change the answer. Return any necessary detailed "
                "check to the coordinator. No concern is a valid outcome."
            )
            consultation = request is not None and (not request.report_id or retry is not None)
            review = {**saved, "nodes": changed, "consultation": consultation}
            if report_checkpoint and not consultation:
                review = {
                    **review,
                    "subject": "report" if report_only else "records",
                    "facts": {
                        **{key: value for key, value in saved["facts"].items()
                           if key in {"goal", "expert_guidance", "research_intent"}},
                        "nodes": {key: saved["facts"]["nodes"][key] for key in changed},
                    },
                    "reasoning": {
                        key: saved["reasoning"][key]
                        for key in changed
                        if key in saved["reasoning"]
                    },
                }
            if report_key in changed and not retry and (request is None or request.report_id):
                review["report_basis"] = report_basis
            if retry:
                review["retry_of"] = retry["id"]
            if request:
                review["reasoning"]["consultation"] = request.rationale
            review = with_source_directories(runtime.store.service, ctx, review)
            started = start_worker(
                runtime,
                ctx,
                WorkerStart(
                    operation_id="review-"
                    + fingerprint(
                        [
                            ctx.research_id,
                            changed,
                            request.operation_id if retry else None,
                            [ctx.task_id, ctx.task_generation, question]
                            if review.get("report_basis") else None,
                        ]
                    ),
                    title="独立科学审阅",
                    question=question,
                    rationale="Independent assessment at a saved scientific node",
                    expected_output="Concerns, evidence, answer changes and minimal remedies",
                    allow_computation=False,
                ),
                review=review,
            )
            if request is not None and request.report_id is not None:
                started_report_review = started["id"]
            previous = reviews(runtime, ctx)
        elif request:
            raise ConflictError(
                "Both child-task slots are occupied; continue or wait for existing work"
            )
    output = status(previous, {**report_aliases, **saved["nodes"], **requested_nodes, **changed})
    if requested_nodes or (request is not None and request.report_id):
        retried = {task["worker"]["review"].get("retry_of") for task in previous}
        for task in previous:
            if task["id"] in retried:
                continue
            reviewed = _reviewed_edition(task, editions) if report_key else None
            matches_request = requested_nodes and all(
                task["worker"]["review"]["nodes"].get(k) == v
                for k, v in requested_nodes.items()
            )
            if not matches_request and not (request.report_id and reviewed):
                continue
            existing = next((item for item in output if item.get("id") == task["id"]), None)
            if existing is None:
                existing = projection(task)
                output.append(existing)
            if request.report_id and reviewed and reviewed != request.report_id:
                existing["reviewed_report_id"] = reviewed
                existing["requested_report_id"] = request.report_id
    if started_report_review:
        for item in output:
            if item.get("id") == started_report_review:
                item["started_report_review"] = True
    if changed and not any(
        all(
            task["worker"]["review"]["nodes"].get(k) == v
            or (k == report_key and _reviewed_edition(task, editions) is not None)
            for k, v in changed.items()
        )
        for task in previous
    ):
        output.append(
            {
                "status": "queued",
                "reason": "Awaiting an available child-task slot",
                "nodes": list(changed),
            }
        )
    return output


def request_report(runtime, ctx, report_id):
    """Start the saved document's review or wait for an occupied review slot."""
    from grammosaic.assistant.tools.handlers.workers import ReviewRequest

    request = ReviewRequest(
        operation_id="saved-report-" + report_id,
        report_id=report_id,
        question="Review the actual saved document's scientific argument and evidence.",
        rationale="Identify consequential errors or unsupported claims before delivery.",
    )
    try:
        output = refresh(runtime, ctx, request=request)
    except ConflictError:
        # A different review can occupy the review slot, or both child slots
        # may be occupied. A completion wakes the parent to retry the checkpoint.
        with runtime.store.database.session() as session:
            blockers = session.scalars(
                select(TaskRow.id).where(
                    TaskRow.research_id == ctx.research_id,
                    TaskRow.status.in_(ACTIVE),
                    TaskRow.payload["worker"].as_string().is_not(None),
                )
            ).all()
        if blockers:
            return blockers
        output = refresh(runtime, ctx, request=request)
    matched = report_review_ids(output, report_id)
    if not matched:
        raise RuntimeError("The report review did not produce a saved task")
    return matched


def recover_report(runtime, ctx):
    """Resume the latest draft belonging to the original, still-bound report request."""
    with runtime.store.database.session() as session:
        task = runtime.store.owned(session, ctx.owner, ctx.research_id, ctx.task_id)
        resume = task.payload.get("report_review_resume")
        delegation_id = task.payload.get("delegation_id")
        request = bound_user_message(session, task)
        if request is not None:
            scope = ReportRow.payload["request_id"].as_integer() == request.event_id
        elif delegation_id:
            scope = ReportRow.payload["authored_for_delegation_id"].as_string() == delegation_id
        else:
            return resume
        saved = session.scalar(
            select(ReportRow)
            .where(
                ReportRow.research_id == ctx.research_id,
                scope,
            )
            .order_by(ReportRow.payload["created_at"].as_string().desc(), ReportRow.id.desc())
            .limit(1)
        )
        if saved is None:
            return resume
        if saved.payload.get("publication") != "draft":
            return None
        return {"report_id": saved.id, "publish": True}


def report_review_ids(output, report_id):
    return [
        item["id"]
        for item in output
        if "id" in item and (
            "report:" + report_id in (item.get("review") or {})
            or item.get("requested_report_id") == report_id
        )
    ]


def wait_for_report(report_id, worker_ids):
    return {
        "status": "answered",
        "disposition": "wait_background",
        "text": "报告草稿已保存，独立审阅结束后将继续处理。",
        "delivery": {"status": "partial", "items": []},
        "report_review_wait": {"report_id": report_id, "worker_ids": worker_ids},
    }


def require_handled(runtime, ctx):
    if not assistant.MULTI_AGENT_ENABLED:
        return []
    pending = refresh(runtime, ctx)
    if any(
        item["status"] != "succeeded"
        or item.get("disposition") == "blocked"
        or not item.get("worker_output")
        or (item.get("worker_output") or {}).get("review_concerns")
        for item in pending
    ):
        raise ToolFailure(
            "review_pending",
            "Independent review is pending or has unhandled concerns/failure. Read the saved "
            "review with research.worker.read, handle consequential opinions in shared records "
            "and research.review.resolve. Continue unrelated work or wait_background. "
            "An interim report remains available; disagreement does not require reviewer approval.",
        )


def resolve(runtime, ctx, args):
    """Save the coordinator's disposition with real shared-record links, never a vote."""
    from grammosaic.research.records import read

    records = [
        read(runtime.store.service, ctx.owner, ctx.research_id, identity)
        for identity in args.record_ids
    ]
    with runtime.store.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        _parent(runtime, session, ctx)
        row = runtime.store.owned(session, ctx.owner, ctx.research_id, args.worker_id)
        worker = row.payload.get("worker") or {}
        if not worker.get("review"):
            raise ConflictError("Task is not an independent review")
        if row.status in ACTIVE:
            raise ConflictError("Review is still running")
        output = (row.payload.get("result") or {}).get("worker_output") or {}
        concerns = output.get("review_concerns", [])
        if {item.concern_index for item in args.responses} != set(range(len(concerns))):
            raise ConflictError("Respond to every saved concern by its zero-based index")
        if len(args.responses) != len(concerns):
            raise ConflictError("Each concern needs one disposition")
        if _outstanding(task_output(row)) and not records:
            raise ConflictError(
                "Save the actual treatment or failure limitation in a shared record"
            )
        value = args.model_dump(mode="json", exclude={"operation_id", "worker_id"})
        prior = row.payload.get("review_resolution")
        if prior and prior != value:
            raise ConflictError("This review already has a saved disposition")
        if prior:
            return {"worker_id": args.worker_id, "resolution": prior}
        from grammosaic.research.records import read_records

        research = runtime.store.service.owned(session, ctx.owner, ctx.research_id)
        entries = read_records(session, research)
        by_id = {item.id: item for item in entries}

        def replacement(record):
            seen = set()
            while record and record.superseded_by and record.id not in seen:
                seen.add(record.id)
                record = by_id.get(record.superseded_by)
            return record

        invalid = []
        for identity in args.record_ids:
            record = by_id.get(identity)
            if record is not None and record.status == "active":
                continue
            latest = replacement(record)
            impacts = []
            for impact in record.pending_impacts if record else []:
                dependency = by_id.get(impact.dependency_record_id)
                impacts.append(
                    {
                        "trigger_record_id": impact.trigger_record_id,
                        "dependency_record_id": impact.dependency_record_id,
                        "reason": impact.reason,
                        "dependency_superseded_by": dependency.superseded_by
                        if dependency
                        else None,
                        "dependency_related_records": [
                            {
                                "record_id": support,
                                "status": by_id[support].status
                                if support in by_id
                                else "unavailable",
                                "superseded_by": by_id[support].superseded_by
                                if support in by_id
                                else None,
                            }
                            for support in dependency.related_record_ids
                        ]
                        if dependency
                        else [],
                    }
                )
            invalid.append(
                {
                    "record_id": identity,
                    "status": record.status if record else "unavailable",
                    "review_reasons": record.review_reasons if record else [],
                    "replacement_id": latest.id if latest and latest.id != identity else None,
                    "replacement_status": latest.status
                    if latest and latest.id != identity
                    else None,
                    "related_record_ids": record.related_record_ids if record else [],
                    "pending_impacts": impacts,
                    "self_trigger": any(
                        impact["trigger_record_id"] == identity for impact in impacts
                    ),
                }
            )
        if invalid:
            effective = [
                identity
                for identity in args.record_ids
                if identity not in {item["record_id"] for item in invalid}
            ]
            raise ConflictError(
                "Use current effective records documenting the actual treatment. "
                + json.dumps({"invalid_records": invalid, "effective_record_ids": effective})
                + " Resolve the listed dependency/judgment issues; keep the effective IDs "
                "and submit the actual current revised findings/closure, not an unlinked "
                "treatment note alone."
                + (
                    " A self-trigger can arise when the current closure supports itself through "
                    "a finding that cites its superseded predecessor: follow dependency_record_id, "
                    "dependency_related_records and superseded_by to read the actual chain. Read "
                    "that finding and correct its actual supporting records with a revision if "
                    "the old closure was only discussion context, or explicitly reassess the "
                    "actual changed dependency. Saving another note alone does not repair "
                    "that supporting relationship; no dependency or status was changed here."
                    if any(item["self_trigger"] for item in invalid)
                    else ""
                )
            )
        current = [item.model_dump(mode="json") for item in entries]
        resolution_nodes = {}
        for key in worker["review"]["nodes"]:
            kind, _, identity = key.partition(":")
            record = by_id.get(identity)
            if kind not in {"closure", "finding"} or record is None:
                continue
            if record.status == "superseded":
                # Only an explicit replacement of an originally reviewed record can
                # acquire treatment coverage; unrelated new science cannot.
                latest = replacement(record)
                replacement_id = latest.id if latest and latest.id != identity else None
                if replacement_id not in args.record_ids or (
                    kind == "closure" and not by_id[replacement_id].closure_review
                ):
                    continue
                record = by_id[replacement_id]
                source = session.get(TaskRow, record.source_task) if record.source_task else None
                source_delegation = source.payload.get("delegation_id") if source else None
                if source_delegation != worker.get("delegation_id") or (
                    record.source_task and (source is None or source.research_id != research.id)
                ):
                    continue
                key = kind + ":" + replacement_id
            resolution_nodes[key] = record_stamp(
                research.payload, current, record.model_dump(mode="json")
            )
        reviewed_keys = worker["review"]["nodes"]
        if (reviewed_keys and all(key.startswith("finding:") for key in reviewed_keys)
                and any(response.disposition == "revised" for response in args.responses)):
            for key in reviewed_keys:
                identity = key.partition(":")[2]
                latest = replacement(by_id.get(identity))
                if latest and latest.id != identity and latest.id in args.record_ids:
                    break
            else:
                raise ConflictError(
                    "A revised finding needs its current replacement in record_ids. "
                    "If the finding still holds, record the check, disagreement or remaining uncertainty."
                )
        row.version += 1
        row.payload = {
            **row.payload,
            "review_resolution": value,
            "review_resolution_nodes": resolution_nodes,
            "updated_at": now(),
        }
        runtime.store.event(session, row, "review_resolved", value)
        session.commit()
    return {"worker_id": args.worker_id, "resolution": value}
