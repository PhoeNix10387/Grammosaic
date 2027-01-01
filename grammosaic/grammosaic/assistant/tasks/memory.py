"""Current judgments, with object-based discovery and original detail readers."""

import json
from types import SimpleNamespace
from typing import Literal

from pydantic import Field
from sqlalchemy import select, text

from grammosaic.errors import NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.memory_contracts import (
    ResearchMemory,
    reading_status,
    record_reading,
    study_wide_guidance,
)
from grammosaic.research.objects import ChartMemberFocus, RecordTarget
from grammosaic.research.records import read_record_relations, revision
from grammosaic.storage.workspace import TaskRow


class MemoryRead(Model):
    targets: list[RecordTarget] = Field(default_factory=list)
    delegation_id: str | None = None
    record_types: list[Literal["finding", "expert_guidance", "reason"]] = Field(
        default_factory=list
    )
    include_global: bool = Field(
        default=True, description="Include study-wide guidance with a scoped reading."
    )
    include_superseded: bool = False


def snapshot(session, research, *, targets=()):
    """Shared judgments only; calls, candidates and failed attempts stay in history."""
    return ResearchMemory(
        version=revision(session, research.id),
        research_id=research.id,
        entries=read_record_relations(session, research, targets=targets),
    )


def select_entries(
    entries,
    *,
    targets=(),
    task_ids=(),
    record_ids=(),
    include_global=True,
    scoped=False,
    include_related_concerns=True,
    question_id=None,
):
    """Select explicit object/turn relationships; never guess relevance from prose."""
    if not scoped and not targets and not task_ids and not record_ids:
        return list(entries)

    def local_sources(entry):
        for use in entry.question_uses:
            if use.status != "history" and (not question_id or use.question_id == question_id):
                yield from (argument.source for argument in use.evidence_roles)

    anchors = {
        entry.id
        for entry in entries
        if entry.id in record_ids
        or entry.source_task in task_ids
        or any(target.overlaps(requested) for target in entry.targets for requested in targets)
        or any(
            source.evidence_for(requested) for source in entry.evidence_objects for requested in targets
        )
        or any(source.evidence_for(t) for source in local_sources(entry) for t in targets)
    }
    by_id = {entry.id: entry for entry in entries}

    def triggers(entry):
        if question_id and entry.question_uses:
            return (
                cause.id for use in entry.question_uses if use.question_id == question_id
                for cause in use.causes
            )
        if question_id and entry.id not in anchors:
            # A supporting record reached only via another finding has no
            # independent use here. That finding already names its open causes.
            return ()
        return (impact.trigger_record_id for impact in entry.pending_impacts)

    # Dissent is discoverable from the finding it questions. Shared supporting
    # ancestors (especially global guidance) must not pull unrelated studies in.
    reverse = {}
    for entry in entries:
        challenged = [*entry.challenges_record_ids]
        # An explicit change lookup can list all affected records. Following a
        # question to its evidence must not expand out to every sibling claim.
        if not question_id:
            challenged.extend(triggers(entry))
        if entry.judgment_review is not None:
            challenged.append(entry.judgment_review.reviewed_record_id)
            if entry.judgment_review.resulting_record_id:
                challenged.append(entry.judgment_review.resulting_record_id)
        if include_related_concerns and entry.concern is not None:
            challenged.extend(entry.related_record_ids)
        for identity in challenged:
            reverse.setdefault(identity, []).append(entry.id)
    pending = list(anchors)
    while pending:
        entry = by_id[pending.pop()]
        for identity in [entry.supersedes, entry.superseded_by, *reverse.get(entry.id, [])]:
            if identity not in by_id:
                continue
            if identity not in anchors:
                anchors.add(identity)
                pending.append(identity)
    selected = anchors | {entry.id for entry in entries if include_global and study_wide_guidance(entry)}
    pending = list(selected)
    while pending:
        entry = by_id[pending.pop()]
        for identity in [
            entry.supersedes,
            entry.superseded_by,
            *entry.related_record_ids,
            *entry.challenges_record_ids,
            *(s.id for s in local_sources(entry) if s.kind == "record"),
            *triggers(entry),
            *(
                [
                    entry.judgment_review.reviewed_record_id,
                    entry.judgment_review.resulting_record_id,
                    *entry.judgment_review.trigger_record_ids,
                ]
                if entry.judgment_review is not None
                else []
            ),
        ]:
            if identity in by_id and identity not in selected:
                selected.add(identity)
                pending.append(identity)
    return [entry for entry in entries if entry.id in selected]


def read_memory(session, research, query):
    tasks = set()
    if query.delegation_id is not None:
        if not any(d["id"] == query.delegation_id for d in research.payload.get("delegations", [])):
            raise NotFoundError("Research delegation not found")
        tasks.update(
            session.scalars(
                select(TaskRow.id).where(
                    TaskRow.research_id == research.id,
                    TaskRow.payload["delegation_id"].as_string() == query.delegation_id,
                )
            )
        )
    memory = snapshot(session, research, targets=query.targets)
    entries = select_entries(
        memory.entries,
        targets=query.targets,
        task_ids=tasks,
        include_global=query.include_global,
        scoped=bool(query.targets or query.delegation_id),
    )
    return memory.model_copy(
        update={
            "entries": [
                entry
                for entry in entries
                if (query.include_superseded or entry.status != "superseded")
                and (not query.record_types or entry.record_type in query.record_types)
            ]
        }
    )


def _question_impacts(value, pending):
    for impact in value.get("pending_impacts", ()):
        cause = pending.get(impact["trigger_record_id"])
        if not cause:
            continue
        if not impact.get("check_record_id"):
            yield impact
            continue
        # The global projection has one example path. A different branch may
        # be the one still open here. Only cite the locally identified support.
        local = dict(kind=impact["kind"], trigger_record_id=cause["id"], reason=cause["reason"])
        source = cause.get("source")
        if source and source["kind"] == "record" and source["id"] != cause["id"]:
            local["check_record_id"] = source["id"]
        yield local


def directory(entries, *, include_superseded_content=False, question_id=None, selected_records=()):
    """One compact representation shared by initial context and the discovery tool."""
    fields = (
        "id",
        "kind",
        "title",
        "summary",
        "record_type",
        "judgment_kind",
        "research_question",
        "origin",
        "recorder",
        "source_message_event_id",
        "source_task",
        "status",
        "action",
        "supersedes",
        "superseded_by",
        "basis",
        "evidence_refs",
        "quantity_readings",
        "source_readings",
        "evidence_objects",
        "key_comparisons",
        "evidence_scope",
        "qualification",
        "limitations",
        "targets",
        "related_record_ids",
        "challenges_record_ids",
        "reconsider_when",
        "motivates",
        "applicability",
        "applicability_note",
        "review_reasons",
        "concern",
        "closure_review",
        "judgment_review",
        "judgment_checks",
        "material_dependencies",
        "pending_impacts",
    )
    values = []
    for entry in entries:
        value = entry.model_dump(mode="json") if hasattr(entry, "model_dump") else entry
        other_question = False
        if question_id and value.get("question_uses"):
            uses = [u for u in value["question_uses"] if u["question_id"] == question_id]
            if uses:
                # The same finding can be pending, current or replaced independently.
                pending = {cause["id"]: cause for cause in uses[0].get("causes", ())}
                value = {
                    **value, "question_uses": uses, "scope_basis": uses[0]["scope_basis"],
                    "pending_impacts": list(_question_impacts(value, pending)),
                    "judgment_checks": [
                        check for check in value.get("judgment_checks", ())
                        if check["judgment_review"]["outcome"] != "pending"
                        or check["record_id"] in pending
                    ],
                }
            elif value["id"] in selected_records:
                # An explicit reference can ask about another question without applying
                # that finding to this one. Retain the original decision and its limits.
                other_question = True
            else:
                continue
        item = {key: value[key] for key in fields if value.get(key) not in (None, [], "")}
        if item.get("source_readings"):
            item["source_readings"] = [
                {k: v for k, v in reading.items() if v}
                for reading in item["source_readings"]
            ]
        item["reading_role"] = record_reading(value)
        if other_question:
            item["question_scope"] = "This reference applies only to the listed questions."
            if item["reading_role"] == "current":
                item["reading_role"] = "context"
        if value.get("scope_basis") in {"current", "frozen"}:
            item["scope_basis"] = value["scope_basis"]
        if uses := value.get("question_uses"):
            # Keep the selected condition and interpretation discoverable without
            # repeating every correction, row index and passage in a directory.
            item["question_uses"] = [
                {
                    **{key: use[key] for key in (
                        "question_id", "question", "status", "scope_basis", "decision_id",
                        "scope_limit", "researcher_confirmed",
                    ) if key in use},
                    **({"argument_roles": list(dict.fromkeys(
                        item["role"] for item in use["evidence_roles"]
                    ))} if use.get("evidence_roles") and use["status"] != "history" else {}),
                }
                for use in uses
            ]
        if uses or value.get("fact_checks"):
            item["status"] = reading_status(value)
        if (item.get("record_type") == "finding" and item["reading_role"] != "history"
                and item.get("basis") == "source" and not item.get("evidence_scope")):
            item["evidence_scope_status"] = "not recorded; applicability to another material or sample is unverified"

        if item["reading_role"] == "history" and not include_superseded_content:
            # Keep the addressed historical object discoverable without supplying
            # its replaced scientific explanation as current writing material.
            for key in (
                "summary",
                "judgment_kind",
                "research_question",
                "basis",
                "key_comparisons",
                "qualification",
                "evidence_scope",
                "quantity_readings",
                "source_readings",
                "limitations",
                "applicability",
                "applicability_note",
                "review_reasons",
                "concern",
                "closure_review",
                "judgment_review",
                "judgment_checks",
                "pending_impacts",
                "reconsider_when",
            ):
                item.pop(key, None)
        else:
            item["summary"] = value.get("summary") or value.get("content") or value.get("text", "")
            if comparisons := item.get("key_comparisons"):
                item["key_comparisons"] = [
                    {"kind": comparison["kind"], "caption": comparison["caption"]}
                    for comparison in comparisons
                ]
        if item["reading_role"] == "closure":
            # A stopping assessment is not another scientific finding. Its full
            # answer remains available from the exact original record reader.
            item.pop("summary", None)
            item["closure_review"] = {
                key: value["closure_review"][key] for key in ("outcome", "stop_reason")
            }
            uncertainties = value["closure_review"].get("remaining_uncertainties")
            if uncertainties:
                item["closure_review"]["remaining_uncertainties"] = uncertainties
        item["read"] = {"tool": "research.record.read", "arguments": {"record_id": value["id"]}}
        values.append(item)
    return values


def _path_selection(value):
    """A node selects itself. An edge selects the relationship between both endpoints."""
    nodes = [value["node"]] if value.get("node") else value.get("nodes", [])
    edge = value.get("edge") or {}
    cites_work = edge.get("kind") == "basis" and any(
        node.get("id") == edge.get("target") and node.get("record_id") for node in nodes
    )
    targets = []
    for node in nodes:
        if node.get("analysis_id"):
            targets.append(RecordTarget(kind="analysis", id=node["analysis_id"]))
        target = node.get("target") or {}
        kind = target.get("kind")
        if not kind or kind in {"script_revision", "personal_note"}:
            continue
        # A run groups many outputs on the graph. Keep the endpoint for navigation
        # but use the cited locations on the finding to select files and rows.
        if (
            cites_work and node.get("id") == edge.get("source") and not node.get("record_id")
            and kind == "code" and not target.get("artifact_name") and not target.get("pointer")
        ):
            continue
        if kind == "evidence":
            if target.get("location"):
                targets.append(RecordTarget.model_validate(target["location"]))
        else:
            targets.append(RecordTarget.model_validate({
                key: part for key, part in target.items() if key in RecordTarget.model_fields
            }))
    return targets, {node["record_id"] for node in nodes if node.get("record_id")}


def discussion_targets(references, *, object_readings=(), requested_reads=()):
    """Use send-time objects, never the current browser position."""
    targets, record_ids = [], set()
    for reference in references:
        kind = reference["kind"]
        request = reference.get("request", reference)
        field = {
            "material": "material_id",
            "analysis": "analysis_id",
            "reduction": "calculation_id",
            "common_sample": "sample_ref",
            "upload": "file_id",
            "code": "run_id",
            "visualization": "visualization_id",
            "report": "report_id",
        }.get(kind)
        identity = request.get(field) if field else None
        if kind == "common_sample" and identity and request.get("source_record"):
            targets.append(RecordTarget.sample_source(identity, request["source_record"]))
        if kind == "code" and request.get("selection_ids"):
            focus = request.get("member_focus")
            if focus:
                focus = ChartMemberFocus.model_validate(focus)
            scope = focus.scope_rows() if focus else None
            if scope:
                targets.append(focus.target(scope))
            selected = reference.get("visual_selection")
            if selected is None:
                selected = next((
                    value.get("visual_selection") for read in requested_reads
                    if read.get("tool") == "workspace.reference" and read.get("status") == "ok"
                    and (value := (read.get("data") or {}).get("value") or {}).get("request") == request
                ), None)
            for mark in (selected or {}).get("items", []):
                for binding in mark.get("sources", []):
                    origin = binding.get("reference", binding)
                    if upload := origin.get("upload"):
                        if scope is None or not focus.upload or (
                            focus.upload.file_id, focus.upload.sha256
                        ) != (upload["file_id"], upload["sha256"]):
                            targets.append(RecordTarget(
                                kind="upload", id=upload["file_id"], version=upload["sha256"],
                                row_indices=origin["row_indices"],
                            ))
                        continue
                    # The mark can cover more records than the subgroup under discussion.
                    if scope is not None and (
                        origin.get("run_id"), origin.get("artifact_name")
                    ) == (focus.run_id, focus.artifact_name):
                        continue
                    if origin.get("run_id") and origin.get("artifact_name"):
                        targets.append(RecordTarget(
                            kind="code", id=origin["run_id"],
                            artifact_name=origin["artifact_name"],
                            row_indices=origin.get("row_indices"),
                        ))
        if kind == "activity":
            value = reference.get("value", {})
            record_ids.update(value.get("record_ids", []))
            original = value.get("original_message") or {}
            if original.get("task_id"):
                targets.append(RecordTarget(kind="task", id=original["task_id"]))
            source = request.get("source") or {}
            if source.get("kind") == "record":
                record_ids.add(source["id"])
            elif source.get("kind") in {
                "material",
                "analysis",
                "code",
                "visualization",
                "report",
                "task",
                "reduction",
            }:
                targets.append(RecordTarget(kind=source["kind"], id=source["id"]))
            attached_targets, attached_records = discussion_targets(
                value.get("original_references", [])
            )
            targets.extend(attached_targets)
            record_ids.update(attached_records)
        if kind == "research_path":
            graph_targets, graph_records = _path_selection(reference.get("value", {}))
            targets.extend(graph_targets)
            record_ids.update(graph_records)
        if kind in {"exploration", "visualization"}:
            query = request.get("query", {})
            for material in [*query.get("variables", []), *(query.get("sample_variables") or [])]:
                targets.append(RecordTarget(kind="material", id=material))
            materials = (
                reference.get("materials") if kind == "visualization"
                else (reference.get("read_query") or {}).get("input_materials")
            )
            for material in materials or ():
                targets.append(RecordTarget(kind="material", id=material["id"]))
        if kind == "processing_draft":
            for variable in request["draft"]["variables"]:
                adoption = variable.get("adoption")
                if adoption and adoption["id"] == variable["id"]:
                    targets.append(RecordTarget(kind="material", id=variable["id"]))
        if identity:
            targets.append(
                RecordTarget(
                    kind=kind,
                    id=identity,
                    artifact_name=request.get("artifact_name") if kind == "code" else None,
                    row_indices=request.get("row_indices") if kind in {"code", "upload"} else None,
                    version=request.get("sha256") if kind == "upload" else None,
                    column=request.get("column") if kind == "upload" else None,
                    selection_ids=request.get("selection_ids") if kind == "code" else None,
                    member_focus=request.get("member_focus") if kind == "code" else None,
                    sample_reading=request.get("sample_reading")
                    if kind == "common_sample"
                    else None,
                )
            )
    for reading in object_readings:
        # A plot and its backing table may have different runs. The chart
        # declares that relationship; the enclosing run is not a join key.
        if reading.get("kind") == "code" and reading.get("run_id"):
            source = (reading.get("encoding") or {}).get("source") or {}
            if source.get("artifact_name") and not any(
                t.kind == "code" and t.id == (source.get("run_id") or reading["run_id"])
                and t.artifact_name == source["artifact_name"] for t in targets
            ):
                targets.append(RecordTarget(
                    kind="code", id=source.get("run_id") or reading["run_id"],
                    artifact_name=source["artifact_name"],
                ))
    return list({target.model_dump_json(): target for target in targets}.values()), record_ids


def activity_record_ids(activity_context):
    """Resolve current work and its parent purposes; other topics stay discoverable."""
    activity_context = activity_context or {}
    activities = {entry["id"]: entry for entry in activity_context.get("activities", [])}
    pending = list(activity_context.get("current_activity_ids", []))
    if activity_context.get("primary_activity_id"):
        pending.append(activity_context["primary_activity_id"])
    selected, record_ids = set(), set()
    while pending:
        identity = pending.pop()
        if identity in selected:
            continue
        selected.add(identity)
        activity = activities.get(identity, {})
        if activity.get("parent_id"):
            pending.append(activity["parent_id"])
        record_ids.update(record["id"] for record in activity.get("key_records", []))
    return selected, record_ids


def _memory_inputs(session, owner, research_id, task_id):
    """Read the owned research and selected delegation targets in one snapshot."""
    row = session.execute(
        text("""
            WITH turn AS MATERIALIZED (
                SELECT research_id, json_extract(payload, '$.parent_id') AS predecessor,
                       json_extract(payload, '$.delegation_id') AS delegation_id
                FROM workspace_tasks WHERE id=:task_id
            )
            SELECT r.id, r.owner_id, r.updated_at, json_extract(r.payload, '$.requirements'),
                   turn.research_id, turn.predecessor, turn.delegation_id,
                   CASE WHEN turn.research_id=r.id AND turn.delegation_id IS NOT NULL THEN (
                       SELECT coalesce(json_extract(d.value, '$.targets'), '[]')
                       FROM json_each(r.payload, '$.delegations') AS d
                       WHERE json_extract(d.value, '$.id')=turn.delegation_id
                       ORDER BY d.key LIMIT 1
                   ) END
            FROM workspace_researches AS r LEFT JOIN turn ON TRUE
            WHERE r.id=:research_id AND r.owner_id=:owner
        """),
        {"owner": owner, "research_id": research_id, "task_id": task_id or None},
    ).one_or_none()
    if row is None:
        raise NotFoundError
    identity, owner_id, updated_at, requirements, study, predecessor, delegation_id, targets = row
    if study is not None and study != identity:
        raise NotFoundError("Research turn not found")
    if delegation_id and targets is None:
        raise NotFoundError("Research delegation not found")
    research = SimpleNamespace(
        id=identity,
        owner_id=owner_id,
        updated_at=updated_at,
        payload={"requirements": json.loads(requirements or "[]")},
    )
    return research, study is not None, predecessor, delegation_id, json.loads(targets or "[]")


def current_memory(
    service,
    owner,
    research_id,
    task_id,
    references,
    *,
    activity_context=None,
    viewing=None,
    scope=None,
    object_readings=(),
):
    """Refresh related judgments, without storing a second research summary."""

    with service.database.session() as session:
        research, task_found, predecessor, delegation_id, delegation_targets = _memory_inputs(
            session, owner, research_id, task_id
        )
        task_ids = set()
        if task_found:
            from grammosaic.research.task_history import parent_links

            task_ids.add(task_id)
            if predecessor and predecessor != task_id:
                task_ids.update(parent_links(session, research_id, predecessor, task_id))
        if scope is not None:
            targets, record_ids = scope.targets, set(scope.record_ids)
        else:
            targets, record_ids = discussion_targets(
                references or ([viewing] if viewing else []), object_readings=object_readings
            )
        activity_ids, activity_records = activity_record_ids(activity_context)
        record_ids.update(activity_records)
        if delegation_id:
            task_ids.update(
                session.scalars(
                    select(TaskRow.id).where(
                        TaskRow.research_id == research_id,
                        TaskRow.payload["delegation_id"].as_string() == delegation_id,
                    )
                )
            )
            for item in delegation_targets:
                target = RecordTarget.model_validate(item)
                if target not in targets:
                    targets.append(target)
                    if scope is not None:
                        scope.identities.add(target.id)
                        scope.use_question_analyses = False
        from grammosaic.research import judgment_evolution
        from grammosaic.research.discussion import discussion_frame
        from grammosaic.research.judgment_dependencies import FrozenReads
        from grammosaic.research.records import read_records

        # Resolve question membership and corrections before discarding citation
        # addresses. A question can itself name the only relevant row or mark.
        decisions = judgment_evolution.changes(session, research.id)
        reads = FrozenReads(session, research)
        entries = read_records(
            session, research, decisions=decisions, reads=reads, include_citations=True
        )
        inquiry = discussion_frame(session, research, task_id, entries, decisions=decisions)
        question_id = inquiry.get("focus") if scope is not None else None
        selected_records = frozenset(scope.record_ids) if scope is not None else ()
        if scope is not None:
            scope.include_question(inquiry)
            record_ids.update(scope.record_ids)
            scope.locate_inputs(inquiry, entries, reads, selected_records)
            for entry in entries:
                if entry.id not in record_ids:
                    entry.evidence_objects = [
                        obj for obj in entry.evidence_objects if obj.id in scope.identities
                    ]
            record_ids.update(
                entry.id
                for entry in entries
                if not entry.id.startswith("requirement:") and (
                    entry.record_type == "expert_guidance"
                    or (entry.origin and entry.origin.actor == "user")
                    or (record_reading(entry, question_id=question_id) == "pending"
                        if question_id else entry.status == "needs_review")
                    or (entry.concern and entry.concern.status == "open")
                    # Original observations share a sample ID. Only an exact address
                    # in select_entries below can bring a sibling row into this reading.
                    or any(t.id in scope.identities and not t.source_record for t in entry.targets)
                    or any(
                        e.id in scope.identities and not e.source_record
                        for e in entry.evidence_objects
                    )
                )
            )
        # Current activity records can span several original turns. Their science
        # belongs here once, not in a second organization summary. Explicit object
        # references remain relevant even when the task has another primary activity.
        # An ungrouped new question still receives the research-wide overview.
        relevant = select_entries(
            entries,
            targets=targets,
            record_ids=record_ids,
            task_ids=task_ids if targets or record_ids or delegation_id or activity_ids else (),
            scoped=bool(activity_ids),
            question_id=question_id,
        )
        from grammosaic.research.report_editions import primary_reading

        context = {}
        # Reading preferences and proposed edits change independently of the
        # research version, including during a focused follow-up or a restart.
        if reading := primary_reading(session, research_id):
            context["primary_report"] = reading
        if scope is not None:
            from grammosaic.research.reading import current_requirements

            # Read current versions and their record links from the same research snapshot.
            context["requirements"] = current_requirements(research.payload["requirements"])
            relevant = [
                entry for entry in relevant
                if not entry.id.startswith("requirement:") or not entry.targets
                or any(t.overlaps(ref) for t in entry.targets for ref in targets)
                or entry.id in scope.record_ids
            ]
        return {
            **context,
            "updated_at": research.updated_at,
            "entries": directory(
                relevant,
                question_id=question_id,
                selected_records=selected_records,
            ),
            "study_record_count": len(entries),
            **({"inquiry": inquiry} if inquiry else {}),
            **({"read": {"tool": "research.memory", "arguments": {}}} if entries else {}),
        }
