"""Locate saved drafts and completed handovers within their original request."""

from sqlalchemy import func, select

from grammosaic.research.report_evidence import visible_report
from grammosaic.research.user_messages import bound_user_message
from grammosaic.storage.workspace import ReportRow, ResearchRecord


def report_request_id(session, task):
    message = bound_user_message(session, task)
    return message.event_id if message is not None else None


def saved_draft_id(session, task):
    """Use the latest saved work, falling back to a pending review only if none exists."""
    resume = (task.payload.get("report_review_resume") or {}).get("report_id")
    delegation_id = task.payload.get("delegation_id")
    request_id = report_request_id(session, task)
    if request_id is not None:
        scope = ReportRow.payload["request_id"].as_integer() == request_id
    elif delegation_id:
        scope = ReportRow.payload["authored_for_delegation_id"].as_string() == delegation_id
    else:
        return resume
    saved = session.execute(
        select(ReportRow.id, ReportRow.payload["publication"].as_string())
        .where(
            ReportRow.research_id == task.research_id,
            ReportRow.payload["proposal"]["state"].as_string().is_(None),
            scope,
        )
        .order_by(ReportRow.payload["created_at"].as_string().desc(), ReportRow.id.desc())
        .limit(1)
    ).one_or_none()
    if saved is None:
        return resume
    identity, publication = saved
    return identity if publication == "draft" else None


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
        request_id = report_request_id(session, task)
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
