"""Verify the saved edition read by the author before publication."""

from sqlalchemy import or_, select

from grammosaic import assistant
from grammosaic.app.storage import ArtifactRow, ReportRow
from grammosaic.assistant.tools.types import ToolFailure

REPORT_BODY_REQUIRED = "Read the rendered body of this saved report before publication."


def report_body_read(session, task_id, report_id):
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


def require_report_covered(session, research, report_id, *, task_context=None):
    """Require review of this actual document, with ordinary recorded disagreement allowed."""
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
        report_body_read(session, reader_id, report_id)
        or (previous_read and report_body_read(session, reader_id, previous_read))
    ):
        raise ToolFailure("review_pending", REPORT_BODY_REQUIRED)
    if not assistant.MULTI_AGENT_ENABLED:
        return []
    from grammosaic.assistant.tasks.reviewers import require_independent_report_review

    return require_independent_report_review(session, research, saved, reader_id)
