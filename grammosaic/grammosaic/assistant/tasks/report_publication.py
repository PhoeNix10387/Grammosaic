"""Verify the saved edition read by the author before publication."""

from grammosaic import policy
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.report_evidence import report_body_read
from grammosaic.storage.workspace import ReportRow

REPORT_BODY_REQUIRED = "Read the rendered body of this saved report before publication."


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
    if not policy.MULTI_AGENT_ENABLED:
        return []
    from grammosaic.assistant.tasks.reviewers import require_independent_report_review

    return require_independent_report_review(session, research, saved, reader_id)
