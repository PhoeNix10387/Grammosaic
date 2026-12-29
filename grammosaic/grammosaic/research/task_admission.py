"""Task generations and pending user messages govern admission to a study write."""

from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import select

from grammosaic.storage.workspace import TaskRow

ACTIVE_TASK_STATES = ("queued", "running", "waiting_for_input", "stopping")


def work_ended(row):
    return (row.payload.get("work_resolution") or {}).get("generation") == row.generation


class QuestionWaiting(Exception):
    """The next decision belongs after a researcher message already in the queue."""


_foreground_action = ContextVar("foreground_action", default=None)


@contextmanager
def foreground_action(task_id, generation):
    """Only an in-flight foreground tool can yield to its own queued question."""
    token = _foreground_action.set((task_id, generation))
    try:
        yield
    finally:
        _foreground_action.reset(token)


def yield_if_queued(session, task, *, during_write=False):
    if during_write and _foreground_action.get() != (task.id, task.generation):
        return
    queued = queued_question(task.research_id, task.id, task.generation)
    if session.scalar(queued.with_only_columns(TaskRow.id)):
        raise QuestionWaiting


def queued_question(research_id, task_id, generation):
    link = TaskRow.payload["interrupted_work"]
    return (
        select(TaskRow)
        .where(
            TaskRow.research_id == research_id,
            TaskRow.status == "queued",
            TaskRow.payload["origin"].as_string() == "user",
            link["task_id"].as_string() == task_id,
            link["generation"].as_integer() == generation,
        )
        .order_by(TaskRow.payload["session_context"]["through_event"].as_integer(), TaskRow.id)
        .limit(1)
    )
