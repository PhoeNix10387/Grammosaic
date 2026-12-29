"""Verify the saved edition read by the author before publication."""

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.report_evidence import report_body_read

REPORT_BODY_REQUIRED = "Read the rendered body of this saved report before publication."


def require_report_covered(session, saved, task, *, same_turn):
    """A checked caption edit may reuse the same turn's reading of the base edition."""
    if report_body_read(session, task.id, saved.id):
        return
    checked_caption = saved.payload.get("checked_caption_changes") or {}
    previous_read = checked_caption.get("base_report_id") if same_turn else None
    if not previous_read or not report_body_read(session, task.id, previous_read):
        raise ToolFailure("review_pending", REPORT_BODY_REQUIRED)
