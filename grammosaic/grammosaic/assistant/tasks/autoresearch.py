"""Native task boundaries for an explicitly authorized persistent research delegation."""

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import StaleVersionError

RESEARCH_ONLY = frozenset({"workspace.delegation.materials"})


def permitted(tools, delegation):
    names = set(tools) - {"variables.keyword", "variables.semantic"}
    if delegation:
        return names
    return names - RESEARCH_ONLY


def background_report_request(service, ctx):
    """Retain ordinary document authority from a real bounded background request.

    A host notice alone grants no write authority. Bounded workers retain their
    separate tool scope; this permits only an interim document, never calculation.
    """
    from grammosaic.research.user_messages import bound_user_message
    from grammosaic.storage.workspace import TaskRow

    if ctx.task_id is None:
        return None
    with service.database.session() as session:
        service.owned(session, ctx.owner, ctx.research_id)
        task = session.get(TaskRow, ctx.task_id)
        if (
            task is None
            or task.research_id != ctx.research_id
            or task.generation != ctx.task_generation
            or not task.payload.get("background_delivery")
            or task.payload.get("worker")
        ):
            return None
        message = bound_user_message(session, task)
        if message is None:
            return None
        source = session.get(TaskRow, message.task_id)
        return message if source is not None and not source.payload.get("worker") else None


def current(tools, ctx, required=True):
    from grammosaic.research.autoresearch import active_for_task

    if ctx.task_id is None:
        raise ToolFailure("cancelled", "Original research task is no longer live")
    with tools.service.database.session() as session:
        record = tools.service.owned(session, ctx.owner, ctx.research_id)
        try:
            task = tools.service.check_task(
                session,
                ctx.research_id,
                {"task_id": ctx.task_id, "generation": ctx.task_generation},
            )
        except StaleVersionError as error:
            raise ToolFailure("cancelled", "Original research task is no longer live") from error
        value = active_for_task(record, task)
        if required and value is None:
            raise ToolFailure(
                "invalid_authorization", "This tool requires an active research delegation"
            )
        return value


def frame(delegation):
    """A mandate owns its terms. Analyses and actual runs are shared study objects."""
    shelf_delivery = delegation.get("shelf_delivery")
    return {
        "delegation_id": delegation["id"],
        "runs": {"tool": "code.list", "arguments": {}},
        **({"shelf_delivery": shelf_delivery} if shelf_delivery else {}),
    }
