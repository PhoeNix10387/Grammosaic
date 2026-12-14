"""Collect, save, revise, read and deliver research report editions."""

import re
from html import escape, unescape
from uuid import uuid4

from sqlalchemy import JSON, and_, func, or_, select
from sqlalchemy import text as sql_text

from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.relationships.published import published_result_matches
from grammosaic.app.report_contracts import (
    ProgressReport,
    ReportAnalysis,
    ReportDiscussion,
    ReportMaterials,
    ReportPreview,
    ReportReading,
    ReportResearch,
    ReportSummary,
)
from grammosaic.app.report_judgments import (
    ReportCitation,
    bind_citations,
    check_current,
    judgment_updates,
)
from grammosaic.app.report_narrative import (
    ReportDraft,
    ReportEvidence,
    report_source_issues,
)
from grammosaic.app.report_rendering import render_report
from grammosaic.app.storage import (
    ReceiptRecord,
    RelationshipJobRow,
    RelationshipResultRow,
    ReportRow,
    TaskRow,
)
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.memory_contracts import MemoryBinding


def _report_projection(model):
    fields = [field for field in model.model_fields if field != "judgment_updates"]
    if model is ReportPreview:
        fields.append("judgment_citations")
    paths = [
        f"$.materials.{field}"
        if field in {"narrative", "results", "records", "closure_record_id", "judgment_citations"}
        else f"$.{field}"
        for field in fields
    ]
    return fields, func.json_extract(ReportRow.payload, *paths, type_=JSON)


def visible_report():
    """Select published editions and legacy reports with no marker of interim work."""
    publication = ReportRow.payload["publication"].as_string()
    narrative_kind = func.json_type(ReportRow.payload, "$.materials.narrative")
    title = func.coalesce(ReportRow.payload["title"].as_string(), "")
    return or_(
        publication == "published",
        and_(
            publication.is_(None),
            or_(
                ReportRow.payload["final_for_delegation_id"].as_string().is_not(None),
                and_(
                    ReportRow.payload["authored_for_delegation_id"].as_string().is_(None),
                    func.coalesce(narrative_kind, "") != "null",
                    or_(narrative_kind.is_not(None), ~title.endswith(" · 研究进度报告")),
                ),
            ),
        ),
    )


def list_reports(researches, owner, research_id, *, include_drafts=True):
    fields, projection = _report_projection(ReportSummary)
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        query = select(projection).where(ReportRow.research_id == research_id)
        rows = session.scalars(query if include_drafts else query.where(visible_report()))
        values = [ReportSummary.model_validate(dict(zip(fields, row, strict=True))) for row in rows]
    return sorted(values, key=lambda item: (item.created_at, item.id), reverse=True)


def read_report(researches, owner, research_id, report_id):
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        row = session.get(ReportRow, report_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("研究中找不到这份报告。")
        return ProgressReport.model_validate(row.payload)


def _report_changes(session, research, citations):
    """Only locations sealed into this edition can receive a later annotation."""
    if not citations:
        return {}
    from grammosaic.research.records import read_records

    return judgment_updates(citations, read_records(session, research))


def read_report_updates(researches, owner, research_id, report_id):
    """On return to an open report, recheck only its citations and leave the edition in place."""
    with researches.database.session() as session:
        study = researches.owned(session, owner, research_id)
        row = session.execute(
            select(ReportRow.payload["materials"]["judgment_citations"]).where(
                ReportRow.id == report_id, ReportRow.research_id == research_id, visible_report()
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError("研究中找不到这份报告。")
        citations = [ReportCitation.model_validate(item) for item in row[0] or []]
        return _report_changes(session, study, citations)


def read_report_preview(
    researches,
    owner,
    research_id,
    report_id,
    *,
    discussion=False,
    include_html=True,
    include_drafts=False,
):
    """Read original prose and identities without loading the materials snapshot."""
    model = (ReportReading if include_html else ReportDiscussion) if discussion else ReportPreview
    fields, projection = _report_projection(model)
    with researches.database.session() as session:
        study = researches.owned(session, owner, research_id)
        query = select(projection).where(
            ReportRow.id == report_id, ReportRow.research_id == research_id
        )
        row = session.scalar(query if include_drafts else query.where(visible_report()))
        if row is None:
            raise NotFoundError("研究中找不到这份报告。")
        value = dict(zip(fields, row, strict=True))
        locations = value.pop("judgment_citations")
        citations = [ReportCitation.model_validate(c) for c in locations or []]
        value["judgment_updates"] = _report_changes(session, study, citations)
        if discussion:
            value["judgment_citations"] = citations
            for field in ("results", "records"):
                if value[field] is None:
                    value[field] = []
        return model.model_validate(value)


def _cited_result_job(session, research_id, binding):
    result = session.get(RelationshipResultRow, binding.analysis_result)
    run = session.get(RelationshipJobRow, result.run_id) if result else None
    if (
        run is None
        or run.research_id != research_id
        or run.plan_id != binding.analysis_plan
        or not published_result_matches(session, run, result)
        or run.binding["plan"]["revision"] != binding.analysis_revision
        or run.binding["plan"]["specification"]["version"] != binding.analysis_contract
        or result.payload.get("input_job_id") != binding.analysis_input_job
        or result.payload.get("input_id") != binding.analysis_input_id
        or result.payload.get("content_result_id") != binding.analysis_content_result_id
    ):
        raise ConflictError("报告引用了本次研究之外的结果或已改变的原身份。")
    return run


def collect_materials(
    researches,
    relationships,
    owner,
    research_id,
    plan_id=None,
    *,
    delegation_id=None,
    cited_bindings=(),
    cited_record_ids=(),
    cited_only=False,
):
    from grammosaic.research.records import read_records
    from grammosaic.research.workspace import output

    with researches.database.session() as session:
        record = researches.owned(session, owner, research_id)
        research = output(record)
        research["requirements"] = [
            {**item, "record_id": f"requirement:{item['id']}:{item['version']}"}
            for item in research["requirements"]
            if item.get("status", "active") == "active"
        ]
        records = read_records(session, record, include_citations=bool(cited_record_ids))
        delegation = None
        delegated_tasks = set()
        if delegation_id is not None:
            from grammosaic.research.delegations import find

            delegation = find(record, delegation_id)
            if delegation["deliverable"] != "research":
                raise ConflictError("这项委托不是研究报告委托。")
            delegated_tasks = {
                row.id
                for row in session.scalars(
                    select(TaskRow).where(TaskRow.research_id == research_id)
                )
                if row.payload.get("delegation_id") == delegation_id
            }
    plans = research["plans"]
    selected_plan_ids = (
        (
            {target["id"] for target in delegation["targets"] if target["kind"] == "plan"}
            | ({delegation["plan"]["id"]} if delegation.get("plan") else set())
        )
        if delegation is not None
        else set()
        if cited_only
        else {plan_id}
        if plan_id is not None
        else None
    )
    if selected_plan_ids is not None:
        plans = [plan for plan in plans if plan["id"] in selected_plan_ids]
        if not plans and selected_plan_ids:
            raise NotFoundError("研究中找不到选中的方案。")
    if delegation is not None:
        research = {
            **research,
            "question": delegation["request"],
        }
    analyses = [
        ReportAnalysis(
            plan=plan,
            jobs=relationships.jobs(owner, research_id, plan["id"]),
        )
        for plan in (relationships.plans(owner, research_id) if not cited_only else [])
        if selected_plan_ids is None
        or (plan.get("workspace_plan") or {}).get("id") in selected_plan_ids
        or any(current["analysis_plan_id"] == plan["id"] for current in plans)
    ]
    if cited_bindings:
        # Report reuse is read authority, independent of the plans this delegation
        # may edit. Add only exact original results actually cited in this turn.
        selected = {analysis.plan.id for analysis in analyses}
        extra = {}
        with researches.database.session() as session:
            researches.owned(session, owner, research_id)
            for binding in cited_bindings:
                if binding.analysis_plan in selected or binding.analysis_result is None:
                    continue
                run = _cited_result_job(session, research_id, binding)
                saved = run.binding["plan"]
                original = saved.get("workspace_plan")
                if delegation is not None and (not original or not original["variables"]):
                    raise ConflictError("解释引用了本次委托材料范围之外的原结果。")
                key = (run.plan_id, binding.analysis_revision)
                if key not in extra:
                    extra[key] = ReportAnalysis(plan=saved, jobs=[])
                if run.id not in {job.id for job in extra[key].jobs}:
                    extra[key].jobs.append(JobOut.model_validate(run.payload))
        analyses.extend(extra.values())
        for analysis in extra.values():
            original = analysis.plan.workspace_plan
            if original is not None and original.id not in {plan["id"] for plan in plans}:
                plans.append(original.model_dump(mode="json"))
    analysis_ids = {analysis.plan.id for analysis in analyses}
    records = [
        item
        for item in records
        if item.id in cited_record_ids
        or not cited_only
        and item.status != "superseded"
        and (item.content is not None or item.kind == "researcher_note")
        and (
            selected_plan_ids is None
            or (
                all(
                    binding.analysis_plan in analysis_ids
                    for binding in item.bindings
                    if binding.analysis_plan is not None
                )
                and (
                    delegation is None
                    or item.source_task in delegated_tasks
                    or any(binding.analysis_plan in analysis_ids for binding in item.bindings)
                )
            )
        )
    ]
    return ReportMaterials(
        research=ReportResearch.model_validate(
            {
                **research,
                "bag": [
                    next(item for item in research["materials"] if item["id"] == identity)
                    for identity in research["bag"]
                ],
            }
        ),
        plans=plans,
        analyses=analyses,
        records=records,
        delegations=[
            value
            for value in research.get("delegations", [])
            if not cited_only
            and (
                value["id"] == delegation_id
                if delegation_id is not None
                else selected_plan_ids is None
                or value["plan"] is not None
                and value["plan"]["id"] in selected_plan_ids
            )
        ],
    )


def closure_record(records, identity, *, complete):
    """Validate a declared review's identity/state, not the scientific sufficiency of its prose."""
    if identity is None:
        if complete:
            raise InvalidInputError(
                "Save the scientific closure_review with research.record.save, then supply "
                "closure_record_id for final delivery. Use complete=false for an interim report."
            )
        return None
    entry = next((item for item in records if item.id == identity), None)
    if entry is None or entry.closure_review is None:
        raise InvalidInputError(
            "closure_record_id must name a saved review in this research delegation."
        )
    if (
        entry.status == "superseded"
        or entry.action == "retire"
        or (complete and entry.status != "active")
    ):
        raise InvalidInputError(
            "The scientific closure review or its supporting records need review. "
            "Read and correct the affected judgment before using it for delivery."
        )
    if complete and entry.closure_review.outcome == "incomplete":
        raise InvalidInputError(
            "An incomplete scientific review cannot complete the research. "
            "Save an interim report with complete=false and retain the actual block or stop."
        )
    return entry


def _closure_delivery_basis(research, records, review, plan_ids):
    from grammosaic.assistant.tasks.reviewers import record_stamp

    return {
        "records": record_stamp(
            research.payload,
            [item.model_dump(mode="json") for item in records],
            review.model_dump(mode="json"),
        ),
        "scopes": [
            {
                "id": plan["id"],
                "definition": plan.get("definition"),
                "scope": plan.get("scope"),
                "variables": [
                    {key: value.get(key) for key in ("id", "measurement", "scope")}
                    for value in plan.get("variables", [])
                ],
            }
            for plan in research.payload.get("plans", [])
            if plan["id"] in plan_ids
        ],
    }


def _check_report_artifacts(researches, owner, research_id, materials, session):
    from grammosaic.app.code_reports import validate_current_artifacts
    from grammosaic.app.report_narrative import ReportContentError

    selections = (
        (item["run_id"], item["name"])
        for item in materials.code_artifacts
        if "run_id" in item
    )
    try:
        validate_current_artifacts(
            researches, owner, research_id, selections, evidence=materials.evidence, session=session
        )
    except ReportContentError as error:
        raise InvalidInputError(str(error)) from error


def _check_report_sources(materials):
    draft = ReportDraft.model_validate(materials.narrative)
    issues = report_source_issues(draft, materials.evidence)
    if issues:
        locations = ", ".join(dict.fromkeys(issue["claim_path"] for issue in issues))
        raise InvalidInputError(
            f"Resolve the source citations at {locations} before publishing. "
            "Read the saved draft and attach the exact saved reading in source_refs "
            "or its curated method URL in method_references, "
            "or revise the claim and its basis to reflect its actual support. "
            "Save and review the corrected draft before publishing."
        )


def _mandate_closure_limitations(
    session, current, row, report, delegation_id, closure_record_id, records
):
    from grammosaic.assistant.tasks.reviewers import require_closure_covered

    review = closure_record(records, closure_record_id, complete=True)
    if report.materials.closure_record_id != closure_record_id:
        raise InvalidInputError(
            "Save a report citing the current closure_record_id before final delivery."
        )
    source = session.get(TaskRow, review.source_task)
    if (
        source is None
        or source.research_id != current.id
        or source.payload.get("delegation_id") != delegation_id
    ):
        raise InvalidInputError("The closure review belongs to a different research mandate.")
    plan_ids = {plan.id for plan in report.materials.plans}
    if row.payload.get("closure_delivery_basis") != _closure_delivery_basis(
        current, records, review, plan_ids
    ):
        raise InvalidInputError(
            "The scientific basis changed; save and review an updated report."
        )
    return require_closure_covered(session, current, review, records)


def _report_request(session, task):
    from grammosaic.app.research.user_messages import bound_user_message

    message = bound_user_message(session, task)
    return message.event_id if message is not None else None


def _require_latest_draft(session, row):
    payload = row.payload
    field, identity = next(
        (
            (field, payload[field])
            for field in ("request_id", "authored_for_delegation_id", "source_task_id")
            if payload.get(field) is not None
        ),
        (None, None),
    )
    if field is None:
        return
    value = ReportRow.payload[field]
    scope = value.as_integer() if field == "request_id" else value.as_string()
    created = ReportRow.payload["created_at"].as_string()
    latest = session.scalar(
        select(ReportRow.id)
        .where(
            ReportRow.research_id == row.research_id,
            scope == identity,
            ReportRow.payload["materials"]["narrative"].as_string().is_not(None),
        )
        .order_by(created.desc(), ReportRow.id.desc())
        .limit(1)
    )
    if latest != row.id:
        raise ConflictError("Publish the latest saved revision for this report request.")


def _require_bounded_report_request(session, current, task, row, report):
    from grammosaic.research.delegations import find

    request_id = _report_request(session, task)
    delegation_id = task.payload.get("delegation_id")
    delegation = find(current, delegation_id) if delegation_id else None
    belongs = (
        report.request_id == request_id
        if request_id is not None
        else report.request_id is None
        and row.payload.get("source_task_id") == task.id
        and row.payload.get("source_task_generation") == task.generation
    )
    if (
        not belongs
        or (delegation is not None and delegation["deliverable"] == "research")
        or report.authored_for_delegation_id is not None
        or report.publication is None
        or report.materials.narrative is None
    ):
        raise ConflictError("Publish an authored draft saved for this report request.")


def publish_saved_report(
    researches, owner, research_id, report_id, *, task_context, delegation_id=None,
    closure_record_id=None,
):
    """Publish the exact reviewed edition and, for a mandate, close it in the same transaction."""
    from grammosaic.app.report_publication import require_report_covered
    from grammosaic.research.autoresearch import active_for_task, finalize
    from grammosaic.research.records import read_records

    if task_context is None:
        raise InvalidInputError("Publishing a report requires a durable assistant task.")
    if delegation_id is None and closure_record_id is not None:
        raise InvalidInputError("A bounded report cannot finalize a mandate closure.")
    with researches.database.session() as session:
        session.execute(sql_text("BEGIN IMMEDIATE"))
        current = researches.owned(session, owner, research_id)
        task = researches.check_task(session, research_id, task_context)
        row = session.get(ReportRow, report_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("研究中找不到这份报告。")
        report = ProgressReport.model_validate(row.payload)
        if delegation_id is None:
            _require_bounded_report_request(session, current, task, row, report)
            if report.publication == "published":
                return report
        else:
            if (
                row.payload.get("final_for_delegation_id") == delegation_id
                and task.payload.get("delegation_id") == delegation_id
            ):
                return report
            delegation = active_for_task(current, task)
            if delegation is None or delegation["id"] != delegation_id:
                raise ConflictError("报告必须来自当前研究委托。")
            if (
                report.authored_for_delegation_id != delegation_id
                or report.materials.narrative is None
            ):
                raise InvalidInputError(
                    "Final delivery requires an authored report saved for this mandate."
                )

        _require_latest_draft(session, row)
        citations = report.materials.judgment_citations
        if citations or delegation_id is not None:
            records = read_records(session, current)
            check_current(citations, records, report_id=report_id)
        _check_report_sources(report.materials)
        _check_report_artifacts(researches, owner, research_id, report.materials, session)
        limitations = []
        if delegation_id is not None:
            limitations = _mandate_closure_limitations(
                session, current, row, report, delegation_id, closure_record_id, records
            )
        limitations.extend(
            require_report_covered(session, current, report_id, task_context=task_context)
        )
        publication = {
            **row.payload,
            "publication": "published",
            "final_review_limitations": list(dict.fromkeys(limitations)),
        }
        if delegation_id is not None:
            finalize(current, task)
            publication["final_for_delegation_id"] = delegation_id
        row.payload = publication
        report = ProgressReport.model_validate(row.payload)
        session.commit()
        return report


def checked_caption_revision(session, task, report, revision):
    """Reuse the author's actual body read only for a verified, local rendered delta."""
    from grammosaic.app.report_publication import report_body_read

    base_id, before, after = revision
    base = session.get(ReportRow, base_id)
    if (
        base is None
        or base.research_id != report.research_id
        or base.payload.get("source_task_id") != task.id
        or base.payload.get("source_task_generation") != task.generation
        or base.payload.get("request_id") != report.request_id
        or base.payload.get("publication") != "draft"
        or not before
        or not after
        or not report_body_read(session, task.id, base_id)
    ):
        return None
    original_evidence = (base.payload.get("materials") or {}).get("evidence", [])
    if (base.payload["materials"].get("judgment_citations", []) != [
        item.model_dump(mode="json") for item in report.materials.judgment_citations
    ] or original_evidence != [item.model_dump(mode="json") for item in report.materials.evidence]):
        return None
    captions = rendered_caption_delta(
        base.payload["html"], base.payload["created_at"],
        report.html, report.created_at, before, after,
    )
    return {"base_report_id": base_id, **captions} if captions else None


def rendered_caption_delta(original, original_date, revised, revised_date, before, after):
    """Compare markup, allowing one caption, its matching alt text and the save time to change."""
    previous, replacement = escape(before), escape(after)
    captures = re.finditer(
        r'<(?:figcaption|p class="figure-caption")>([^<]*)</(?:figcaption|p)>', original
    )
    candidates = [
        (*match.span(1), match[1])
        for match in captures
        if match[1] == previous or match[1].startswith(previous + " ")
    ]
    if len(candidates) != 1:
        return None
    start, end, text = candidates[0]
    updated = replacement + text[len(previous):]
    expected = original[:start] + updated + original[end:]
    expected = expected.replace(
        '<p class="report-meta">' + escape(original_date) + "</p>",
        '<p class="report-meta">' + escape(revised_date) + "</p>",
        1,
    )
    if expected != revised:
        label = '<img alt="' + text + '"'
        if expected.count(label) != 1:
            return None
        expected = expected.replace(label, '<img alt="' + updated + '"', 1)
    if expected != revised:
        return None
    return {"rendered_before": unescape(text), "rendered_after": unescape(updated)}


def generate_report(
    researches,
    relationships,
    owner,
    research_id,
    plan_id=None,
    *,
    delegation_id=None,
    task_context=None,
    operation_id=None,
    cited_bindings: list[MemoryBinding] | None = None,
    cited_record_ids: set[str] | None = None,
    narrative: ReportDraft | None = None,
    evidence: list[ReportEvidence] | None = None,
    caption_revision: tuple[str, str, str] | None = None,
    complete: bool = False,
    closure_record_id: str | None = None,
    report_id: str | None = None,
):
    from grammosaic.research.operation_receipts import read_receipt, request_digest

    if complete:
        if report_id is None or narrative is not None:
            raise ConflictError(
                "Save the authored report with complete=false, read and review its saved body, "
                "then finalize with complete=true and report_id (without report prose)."
            )
        return publish_saved_report(
            researches,
            owner,
            research_id,
            report_id,
            delegation_id=delegation_id,
            task_context=task_context,
            closure_record_id=closure_record_id,
        )
    if report_id is not None:
        raise InvalidInputError("report_id is only used to finalize a reviewed saved report.")
    receipt_digest = request_digest("progress_report", research_id, plan_id, {})
    if operation_id is not None and (narrative is not None or delegation_id is not None):
        raise ConflictError("进度报告操作不能用于叙述报告。")
    if task_context is not None or operation_id is not None:
        with researches.database.session() as session:
            researches.owned(session, owner, research_id)
            if task_context is not None:
                researches.check_task(session, research_id, task_context)
            previous = (
                read_receipt(session, owner, operation_id, receipt_digest) if operation_id else None
            )
            if previous is not None:
                return read_report(researches, owner, research_id, previous["report_id"])
    cited_bindings = cited_bindings or []
    cited_record_ids = cited_record_ids or set()
    bounded = narrative is not None and task_context is not None and delegation_id is None
    if (cited_bindings or cited_record_ids) and delegation_id is None and not bounded:
        raise ConflictError("报告引用需要来自当前助手任务或研究委托。")
    if bounded and closure_record_id is not None:
        raise InvalidInputError(
            "Only a report for the current research mandate can attach a closure review."
        )
    if delegation_id is not None:
        from grammosaic.research.autoresearch import active_for_task

        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            task = researches.check_task(session, research_id, task_context)
            delegation = active_for_task(record, task)
            if delegation is None or delegation["id"] != delegation_id:
                raise ConflictError("报告必须来自当前研究委托。")
        if narrative is None:
            raise ConflictError("研究委托交付需要围绕研究问题撰写报告。")
        if plan_id is not None:
            raise ConflictError("委托报告按整个委托汇集方案，不单独切换方案范围。")
    cited_record_ids = cited_record_ids | {
        item.judgment_id for item in evidence or [] if item.judgment_id is not None
    }
    materials = collect_materials(
        researches,
        relationships,
        owner,
        research_id,
        plan_id,
        delegation_id=delegation_id,
        cited_bindings=cited_bindings,
        cited_record_ids=cited_record_ids
        | (narrative.judgment_record_ids() if narrative else set()),
        cited_only=bounded,
    )
    # Authored claims belong to this document. Scientific judgments enter shared
    # memory through research.record.save; cited records retain their own identity.
    review = closure_record(materials.records, closure_record_id, complete=complete)
    materials.closure_record_id = closure_record_id
    delivery_plan_ids = {plan.id for plan in materials.plans}
    delivery_basis = None
    if delegation_id is not None and review is not None:
        from grammosaic.research.records import read_records

        with researches.database.session() as session:
            current = researches.owned(session, owner, research_id)
            delivery_basis = _closure_delivery_basis(
                current, read_records(session, current), review, delivery_plan_ids
            )
    materials.evidence = list(evidence or [])
    if narrative is not None:
        from grammosaic.app.code_reports import collect_artifacts
        from grammosaic.app.report_narrative import cited_method_evidence

        materials.evidence.extend(cited_method_evidence(narrative))
        report_source_issues(narrative, materials.evidence, annotate=True)
        materials.judgment_citations = bind_citations(narrative, materials)
        materials.narrative = narrative.model_dump(mode="json")
        materials.code_artifacts = collect_artifacts(
            researches, owner, research_id, narrative, evidence=materials.evidence
        )
    materials.fulfilled_result_ids = sorted(
        {
            binding.analysis_result
            for binding in cited_bindings
            if binding.analysis_result is not None
        }
    )
    report_id = str(uuid4())
    report = render_report(materials, relationships, owner, plan_id=plan_id, report_id=report_id)
    with researches.database.session() as session:
        session.execute(sql_text("BEGIN IMMEDIATE"))
        record = researches.owned(session, owner, research_id)
        task = researches.check_task(session, research_id, task_context)
        if materials.judgment_citations or review is not None:
            from grammosaic.research.records import read_records

            current_records = read_records(session, record)
            check_current(materials.judgment_citations, current_records)
        _check_report_artifacts(researches, owner, research_id, materials, session)
        if operation_id is not None:
            previous = read_receipt(session, owner, operation_id, receipt_digest)
            if previous is not None:
                return read_report(researches, owner, research_id, previous["report_id"])
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=operation_id,
                    request_hash=receipt_digest,
                    result={"research_id": research_id, "report_id": report.id},
                )
            )
        if delegation_id is not None:
            from grammosaic.research.autoresearch import active_for_task

            delegation = active_for_task(record, task)
            if delegation is None or delegation["id"] != delegation_id:
                raise ConflictError("报告必须来自当前研究委托。")
            if review is not None:
                # Recheck inside the write transaction: expert correction or stop may
                # have occurred while the report and figures were being rendered.
                current_review = closure_record(
                    current_records, closure_record_id, complete=complete
                )
                source = session.get(TaskRow, current_review.source_task)
                if (
                    source is None
                    or source.research_id != research_id
                    or source.payload.get("delegation_id") != delegation_id
                ):
                    raise InvalidInputError(
                        "The closure review belongs to a different research mandate."
                    )
                if current_review != review:
                    raise InvalidInputError(
                        "The closure review changed while rendering; reread it."
                    )
                if (
                    _closure_delivery_basis(
                        record, current_records, current_review, delivery_plan_ids
                    )
                    != delivery_basis
                ):
                    raise InvalidInputError(
                        "The scientific basis changed while rendering; save an updated report."
                    )
        report.authored_for_delegation_id = delegation_id if narrative is not None else None
        report.publication = "snapshot" if narrative is None else "draft"
        if narrative is not None and task is not None:
            report.request_id = _report_request(session, task)
        if caption_revision is not None and task is not None and delegation_id is None:
            report._checked_caption_changes = checked_caption_revision(
                session, task, report, caption_revision
            )
        selected_analysis_ids = {analysis.plan.id for analysis in materials.analyses}
        for binding in cited_bindings:
            if delegation_id is not None and binding.analysis_plan not in selected_analysis_ids:
                raise ConflictError("解释引用了本次委托之外的方案。")
            if binding.analysis_result is not None:
                _cited_result_job(session, research_id, binding)
        session.add(
            ReportRow(
                id=report.id,
                research_id=research_id,
                payload={
                    **report.model_dump(mode="json", exclude={"final_for_delegation_id"}),
                    "source_task_id": task_context["task_id"] if task_context else None,
                    "source_task_generation": task_context["generation"] if task_context else None,
                    **({"closure_delivery_basis": delivery_basis} if delivery_basis else {}),
                    **({"checked_caption_changes": report._checked_caption_changes}
                       if report._checked_caption_changes else {}),
                },
            )
        )
        session.commit()
    return report
