"""Collect, save, revise, read and deliver research report editions."""

import re
from html import escape, unescape
from uuid import uuid4

from sqlalchemy import JSON, func, select
from sqlalchemy import text as sql_text

from grammosaic.app.report_contracts import (
    ProgressReport,
    ReportDiscussion,
    ReportMaterials,
    ReportPreview,
    ReportReading,
    ReportResearch,
    ReportSummary,
)
from grammosaic.app.report_judgments import (
    DeliveredCitations,
    affected_passages,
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
    ReportRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.time import utc_now
from grammosaic.research.report_editions import add_preferences, next_edition, require_current
from grammosaic.research.report_evidence import evidence_updates, report_origin, visible_report


def _report_projection(model):
    fields = [
        field
        for field in model.model_fields
        if field not in {
            "judgment_updates", "affected_passages", "evidence_updates",
            "primary", "suggestion", "awaiting_researcher",
        }
    ]
    if model is ReportPreview:
        fields.append("judgment_citations")
    if model is not ReportSummary:
        # Use the same SQLite projection for the decision state as for the text.
        # A preview must never decode the full proposal or materials in Python.
        fields.append("proposal.state")
    paths = [
        f"$.materials.{field}"
        if field in {"narrative", "records", "closure_record_id", "judgment_citations"}
        else f"$.{field}"
        for field in fields
    ]
    return fields, func.json_extract(ReportRow.payload, *paths, type_=JSON)


def list_reports(researches, owner, research_id, *, include_drafts=True):
    fields, projection = _report_projection(ReportSummary)
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        query = select(projection).where(ReportRow.research_id == research_id)
        # An unaccepted suggestion is available on its base, never as a draft
        # that the assistant could resume, publish or list as a separate work.
        readable = visible_report()
        if include_drafts:
            readable |= ReportRow.payload["proposal"]["state"].as_string().is_(None)
        rows = session.scalars(query.where(readable))
        values = [ReportSummary.model_validate(dict(zip(fields, row, strict=True))) for row in rows]
        add_preferences(session, research_id, values)
    return sorted(values, key=lambda item: (
        (item.edition and item.edition.delivered_at) or item.created_at, item.id
    ), reverse=True)


def _annotated(session, report):
    """Recheck direct citations for this reading or delivery, leaving stored prose intact."""
    if report.materials.narrative:
        report.evidence_updates = evidence_updates(session, report.research_id, report.id).get(
            report.id, {}
        )
    return report


def read_report(researches, owner, research_id, report_id, *, as_base=False):
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        row = session.get(ReportRow, report_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("研究中找不到这份报告。")
        report = ProgressReport.model_validate(row.payload)
        if as_base and report.materials.judgment_citations:
            origin = session.scalar(
                select(TaskRow.id).select_from(ReportRow).join(TaskRow, report_origin())
                .where(ReportRow.id == row.id)
            )
            report.materials.judgment_citations = DeliveredCitations(session, research_id).read(
                report.materials.judgment_citations, origin,
            )
        return _annotated(session, report)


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
            select(
                ReportRow.payload["materials"]["judgment_citations"],
                TaskRow.id,
            ).select_from(ReportRow).outerjoin(TaskRow, report_origin()).where(
                ReportRow.id == report_id, ReportRow.research_id == research_id, visible_report()
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError("研究中找不到这份报告。")
        citations = DeliveredCitations(session, research_id).read(*row)
        return affected_passages(
            _report_changes(session, study, citations),
            evidence_updates(session, research_id, report_id).get(report_id),
        )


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
        query = select(projection, TaskRow.id).select_from(ReportRow).outerjoin(
            TaskRow, report_origin()
        ).where(
            ReportRow.id == report_id, ReportRow.research_id == research_id
        )
        row = session.execute(
            query if include_drafts else query.where(visible_report())
        ).one_or_none()
        if row is None:
            raise NotFoundError("研究中找不到这份报告。")
        projected, origin = row
        value = dict(zip(fields, projected, strict=True))
        proposal = value.pop("proposal.state")
        if proposal and value["publication"] == "draft":
            if proposal != "pending":
                raise NotFoundError("这项修订已撤回。请从已交付的报告继续。")
            from grammosaic.research.report_editions import ReportEdition

            require_current(session, research_id, ReportEdition.model_validate(value["edition"]))
            if discussion:
                value["awaiting_researcher"] = True
        citations = DeliveredCitations(session, research_id).read(
            value.pop("judgment_citations"), origin
        )
        changes = _report_changes(session, study, citations)
        direct = evidence_updates(session, research_id, report_id).get(report_id, {})
        passages = affected_passages(changes, direct)
        if discussion:
            value["judgment_citations"] = citations
            value["judgment_updates"] = changes
            value["evidence_updates"] = {
                path: passage.evidence_changes
                for path, passage in passages.items()
                if passage.evidence_changes
            }
        else:
            value["affected_passages"] = passages
        result = model.model_validate(value)
        add_preferences(session, research_id, [result])
        return result


def collect_materials(
    researches,
    owner,
    research_id,
    *,
    delegation_id=None,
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
            delegated_tasks = {
                identity
                for identity in session.scalars(
                    select(TaskRow.id).where(
                        TaskRow.research_id == research_id,
                        TaskRow.payload["delegation_id"].as_string() == delegation_id,
                    )
                )
            }
    if delegation is not None:
        research = {
            **research,
            "question": delegation["request"],
        }
    records = [
        item
        for item in records
        if item.id in cited_record_ids
        or (
            item.concern is not None
            and item.status != "superseded"
            and item.action != "retire"
            and any(identity in cited_record_ids for identity in item.challenges_record_ids)
        )
        or not cited_only
        and item.status != "superseded"
        and (item.content is not None or item.kind == "researcher_note")
        and (delegation is None or item.source_task in delegated_tasks)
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
        records=records,
        delegations=[
            value
            for value in research.get("delegations", [])
            if not cited_only and (not delegation_id or value["id"] == delegation_id)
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


def _closure_delivery_basis(research, records, review):
    from grammosaic.assistant.tasks.reviewers import record_stamp

    return {
        "records": record_stamp(
            research.payload,
            [item.model_dump(mode="json") for item in records],
            review.model_dump(mode="json"),
        ),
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
            "Bind the current closure_record_id to the draft with report_id and complete=false, "
            "then check and publish that exact edition."
        )
    source = session.get(TaskRow, review.source_task)
    if (
        source is None
        or source.research_id != current.id
        or source.payload.get("delegation_id") != delegation_id
    ):
        raise InvalidInputError("The closure review belongs to a different research mandate.")
    if row.payload.get("closure_delivery_basis") != _closure_delivery_basis(
        current, records, review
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
            ReportRow.payload["edition"]["work_id"].as_string() == payload["edition"]["work_id"],
            ReportRow.payload["publication"].as_string() == "draft",
            ReportRow.payload["proposal"]["state"].as_string().is_(None),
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
        or delegation is not None
        or report.authored_for_delegation_id is not None
        or report.materials.narrative is None
    ):
        raise ConflictError("Publish an authored draft saved for this report request.")


def confirmed_handover(session, task):
    """Can the exact committed edition itself discharge this interrupted request?"""
    from grammosaic.research.delegations import find

    scope = task.payload
    mandate = scope.get("delegation_id")
    if (
        task.status != "running" or scope.get("withdrawn") or scope.get("worker")
        or scope.get("interrupted_work")
    ):
        return None
    if mandate:
        study = session.get(ResearchRecord, task.research_id)
        agreement = find(study, mandate)
        if agreement["status"] != "completed" or agreement["task_id"] != task.id:
            return None
        match = ReportRow.payload["final_for_delegation_id"].as_string() == mandate
    elif (scope.get("request") or {}).get("requested_output") == "report":
        # An ordinary chat can also publish a report as one part of a larger request.
        # Only a dedicated handover may get a receipt in place of the lost reply.
        request_id = _report_request(session, task)
        if request_id is None:
            return None
        match = (
            (ReportRow.payload["request_id"].as_integer() == request_id)
            & ReportRow.payload["authored_for_delegation_id"].as_string().is_(None)
            # A maintenance suggestion, even if accepted by the reader, is
            # not the requested handover by the assistant.
            & ReportRow.payload["proposal"]["state"].as_string().is_(None)
        )
        # The host can confirm only one work. Include drafts left by earlier
        # attempts at this request. Superseded drafts share (or precede) the
        # delivered edition number, whereas an unfinished revision advances it.
        edition = ReportRow.payload["edition"]
        number = edition["number"].as_integer()
        works, latest = session.execute(
            select(func.count(edition["work_id"].as_string().distinct()), func.max(number))
            .where(ReportRow.research_id == task.research_id, match)
        ).one()
        if works != 1:
            return None
        match &= number == latest
    else:
        return None
    editions = session.scalars(select(ReportRow.id).where(
        ReportRow.research_id == task.research_id,
        ReportRow.payload["source_task_id"].as_string() == task.id,
        ReportRow.payload["source_task_generation"].as_integer() == task.generation,
        visible_report(), match,
    ).limit(2)).all()
    return editions[0] if len(editions) == 1 else None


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
        if row.payload.get("proposal"):
            raise ConflictError("修订建议由研究者对照原文后采用，助手不能直接发布。")
        report = ProgressReport.model_validate(row.payload)
        if delegation_id is None:
            _require_bounded_report_request(session, current, task, row, report)
            if report.publication == "published":
                return _annotated(session, report)
        else:
            if (
                row.payload.get("final_for_delegation_id") == delegation_id
                and task.payload.get("delegation_id") == delegation_id
            ):
                return _annotated(session, report)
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
        require_current(session, research_id, report.edition)
        # A checked draft can precede the same turn's explicit application.
        # Validate the reading shown in preview without editing the saved edition.
        same_turn = (
            row.payload.get("source_task_id") == task.id
            and row.payload.get("source_task_generation") == task.generation
            and not task.payload.get("withdrawn")
        )
        citations = DeliveredCitations(session, research_id).read(
            report.materials.judgment_citations, task.id if same_turn else None
        )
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
            # A resumed task can publish an earlier checked draft. It is this
            # attempt that delivered the edition, not the one that drafted it.
            "source_task_id": task.id,
            "source_task_generation": task.generation,
            "publication": "published",
            "edition": {**row.payload["edition"], "delivered_at": utc_now().isoformat()},
            "final_review_limitations": list(dict.fromkeys(limitations)),
        }
        if delegation_id is not None:
            if "report" not in delegation.get("requested_outputs", []):
                raise InvalidInputError(
                    "This mandate does not request a formal report. Deliver its agreed answer "
                    "and products through finish."
                )
            finalize(current, task, narrative=report.materials.narrative)
            publication["final_for_delegation_id"] = delegation_id
        row.payload = publication
        report = ProgressReport.model_validate(row.payload)
        session.commit()
        return _annotated(session, report)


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
    owner,
    research_id,
    *,
    delegation_id=None,
    task_context=None,
    operation_id=None,
    cited_record_ids: set[str] | None = None,
    narrative: ReportDraft | None = None,
    evidence: list[ReportEvidence] | None = None,
    caption_revision: tuple[str, str, str] | None = None,
    revision_of: str | None = None,
    suggestion: str | None = None,
    retain_paths: bool = False,
    wording_from: ReportMaterials | None = None,
    complete: bool = False,
    closure_record_id: str | None = None,
    report_id: str | None = None,
):
    from grammosaic.research.operation_receipts import read_receipt, request_digest

    if complete:
        if report_id is None or narrative is not None or revision_of is not None or suggestion:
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
    receipt_digest = request_digest("progress_report", research_id, None, {})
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
    cited_record_ids = cited_record_ids or set()
    bounded = narrative is not None and task_context is not None and delegation_id is None
    if cited_record_ids and delegation_id is None and not bounded:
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
    cited_record_ids = cited_record_ids | {
        item.judgment_id for item in evidence or [] if item.judgment_id is not None
    }
    materials = wording_from or collect_materials(
        researches,
        owner,
        research_id,
        delegation_id=delegation_id,
        cited_record_ids=cited_record_ids
        | (narrative.judgment_record_ids() if narrative else set()),
        cited_only=bounded,
    )
    # Authored claims belong to this document. Scientific judgments enter shared
    # memory through research.record.save; cited records retain their own identity.
    review = closure_record(materials.records, closure_record_id, complete=complete)
    materials.closure_record_id = closure_record_id
    delivery_basis = None
    if delegation_id is not None and review is not None:
        from grammosaic.research.records import read_records

        with researches.database.session() as session:
            current = researches.owned(session, owner, research_id)
            delivery_basis = _closure_delivery_basis(
                current, read_records(session, current), review
            )
    if narrative is not None:
        if wording_from is None:
            from grammosaic.app.report_narrative import cited_method_evidence

            materials.evidence = [*(evidence or ()), *cited_method_evidence(narrative)]
        # Resolve source-only citations before freezing even a wording-only revision.
        report_source_issues(narrative, materials.evidence, annotate=True)
        materials.narrative = narrative.model_dump(mode="json")
    if narrative is not None and wording_from is None:
        from grammosaic.app import report_science
        from grammosaic.app.code_reports import collect_artifacts

        materials.judgment_citations = bind_citations(narrative, materials)
        materials.code_artifacts = collect_artifacts(
            researches, owner, research_id, narrative, evidence=materials.evidence
        )
        materials.science = report_science.collect(
            researches, owner, research_id, narrative, materials
        )
    report_id = str(uuid4())
    report = render_report(materials, report_id=report_id)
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
                    _closure_delivery_basis(record, current_records, current_review)
                    != delivery_basis
                ):
                    raise InvalidInputError(
                        "The scientific basis changed while rendering; save an updated report."
                    )
        report.authored_for_delegation_id = delegation_id if narrative is not None else None
        report.publication = "snapshot" if narrative is None else "draft"
        proposal = None
        if narrative is not None:
            report.edition = next_edition(session, research_id, revision_of)
            if report.edition.previous_id:
                from grammosaic.app.report_revisions import record_changes

                record_changes(session, report)
        if suggestion is not None:
            from grammosaic.app.report_revisions import prepare_suggestion

            if task is None or not retain_paths or not revision_of or not report.edition:
                raise InvalidInputError("修订建议需针对已交付版本中的具体段落。")
            proposal = prepare_suggestion(session, report, revision_of, suggestion, task.id)
            if isinstance(proposal, ProgressReport):
                return _annotated(session, proposal)
        if narrative is not None and task is not None:
            report.request_id = _report_request(session, task)
        if caption_revision is not None and task is not None and delegation_id is None:
            report._checked_caption_changes = checked_caption_revision(
                session, task, report, caption_revision
            )
        session.add(
            ReportRow(
                id=report.id,
                research_id=research_id,
                payload={
                    **report.model_dump(
                        mode="json", exclude={"final_for_delegation_id", "evidence_updates"}
                    ),
                    "source_task_id": task_context["task_id"] if task_context else None,
                    "source_task_generation": task_context["generation"] if task_context else None,
                    **({"revision_of": revision_of} if revision_of else {}),
                    **({"proposal": proposal} if proposal else {}),
                    **({"closure_delivery_basis": delivery_basis} if delivery_basis else {}),
                    **({"checked_caption_changes": report._checked_caption_changes}
                       if report._checked_caption_changes else {}),
                },
            )
        )
        session.commit()
        return _annotated(session, report)
