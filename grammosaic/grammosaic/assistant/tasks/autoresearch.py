"""Native task boundaries for an explicitly authorized persistent research delegation."""

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import StaleVersionError

RESEARCH_ONLY = frozenset({"workspace.plan.start", "workspace.delegation.materials"})


def permitted(tools, delegation):
    names = set(tools) - {"analysis.start", "variables.keyword", "variables.semantic"}
    if delegation and delegation.get("deliverable") == "research":
        return names
    return names - RESEARCH_ONLY


def background_report_request(service, ctx):
    """Retain ordinary document authority from a real bounded background request.

    A host notice alone grants no write authority. Bounded workers retain their
    separate tool scope; this permits only an interim document, never calculation.
    """
    from grammosaic.app.research.user_messages import bound_user_message
    from grammosaic.app.storage import TaskRow

    if ctx.task_id is None:
        return None
    with service.database.session() as session:
        service.owned(session, ctx.owner, ctx.research_id)
        task = session.get(TaskRow, ctx.task_id)
        if (
            task is None
            or task.research_id != ctx.research_id
            or task.generation != ctx.task_generation
            or not (
                task.payload.get("background_delivery") or task.payload.get("preparation_overview")
            )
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


def frame(delegation, research=None, *, service=None, owner=None, research_id=None):
    """Describe saved results using their immutable run/input plans, never mandate state."""
    analyses = []
    if service is not None:
        from sqlalchemy import select

        from grammosaic.app.relationships.service import published_result_matches
        from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow

        with service.database.session() as session:
            service.owned(session, owner, research_id)
            rows = session.execute(
                select(RelationshipResultRow, RelationshipJobRow)
                .join(RelationshipJobRow, RelationshipResultRow.run_id == RelationshipJobRow.id)
                .where(RelationshipJobRow.research_id == research_id)
                .order_by(RelationshipJobRow.id, RelationshipResultRow.id)
            )
            for result, run in rows:
                if not published_result_matches(run, result):
                    continue
                source = session.get(RelationshipJobRow, result.payload["input_job_id"])
                if (
                    source is None
                    or source.research_id != research_id
                    or source.kind != "input"
                    or source.plan_id != run.plan_id
                    or source.payload.get("input_id") != result.payload["input_id"]
                    or source.binding.get("plan") != run.binding.get("plan")
                ):
                    continue
                plan = (run.binding.get("plan") or {}).get("workspace_plan")
                if plan is None:
                    continue
                analyses.append({
                    "plan_id": plan["id"],
                    "objective": plan.get("objective"),
                    "result_binding": {
                        "kind": "result",
                        "result_handle": result.id,
                        "input_id": result.payload["input_id"],
                        "content_result_id": result.payload["content_result_id"],
                    },
                    "read": {
                        "tool": "analysis.result",
                        "arguments": {"result_id": result.id},
                    },
                })
    shelf_delivery = delegation.get("shelf_delivery")
    return {
        "delegation_id": delegation["id"],
        "existing_analyses": analyses,
        **({"shelf_delivery": shelf_delivery} if shelf_delivery else {}),
    }
