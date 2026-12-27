"""Recover receipts and re-read graphical discussions within the current frozen task."""

from pydantic import ValidationError
from sqlalchemy import select

from grammosaic.app.storage import EventRow
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.handlers.actions import (
    ACTION_COMMANDS,
    ACTION_WRITES,
    operation_receipt,
)
from grammosaic.assistant.tools.types import ToolFailure, digest
from grammosaic.errors import ConflictError, NotFoundError


def selection_request(state, task_id, research_question):
    """Project a real direction choice, rather than the host's receipt instructions."""
    for choice in state.get("choices", []):
        selected = choice.get("selected") or {}
        if (
            choice.get("continuation_task_id") == task_id
            and choice.get("outcome") == "select"
            and selected.get("action") in {"read", "adopt_proposal"}
        ):
            return (
                f"The researcher selected: {selected['label']}.\n"
                f"Continue this research question: {research_question}\n"
                "Address the next necessary research choice or read. The saved receipt is "
                "background, not a request to narrate IDs or execution bookkeeping."
            )
    return None


def read_user_request(tools, ctx):
    """Absence is ordinary for host continuations; malformed identity remains an error."""
    if ctx.task_id is None:
        return None
    from grammosaic.app.research.user_messages import read_user_message
    from grammosaic.app.storage import TaskRow

    tools.check(ctx)
    with tools.service.database.session() as session:
        tools.service.owned(session, ctx.owner, ctx.research_id)
        task = session.get(TaskRow, ctx.task_id)
        if (
            task is None
            or task.research_id != ctx.research_id
            or task.generation != ctx.task_generation
        ):
            raise ToolFailure("cancelled", "Original request no longer belongs to this turn")
        if task.payload.get("user_message_event_id") is None:
            return None
        return read_user_message(session, task)


def recover_actions(tools, ctx, row):
    service = getattr(tools.service, "actions", None)
    if service is None:
        return
    with tools.runtime.store.database.session() as session:
        events = list(
            session.scalars(
                select(EventRow).where(EventRow.task_id == row["id"]).order_by(EventRow.id)
            )
        )
        starts, pending = [], {}
        for event in events:
            kind, data = event.payload["kind"], event.payload["data"]
            name = data.get("tool")
            if name not in ACTION_WRITES:
                continue
            key = (event.generation, name)
            if kind == "tool_started":
                if not isinstance(data["arguments"].get("operation_id"), str):
                    continue  # No operation identity could have reached the owned command.
                start = [data, event.generation, False]
                starts.append(start)
                pending[key] = start
            elif kind == "tool_completed":
                start = pending.pop(key, None)
                if start and data.get("status") == "error":
                    start[2] = True
    for start, generation, rejected in starts:
        args, name = start["arguments"], start["tool"]
        if rejected:
            continue  # Error results have no artifact ref; their explicit event is enough.
        command = None
        try:
            request, action = ACTION_COMMANDS[name]
            command = request.model_validate(
                {
                    **args,
                    "context": {"task_id": row["id"], "generation": generation},
                },
                strict=True,
            )
            value = operation_receipt(
                service,
                ctx.owner,
                ctx.research_id,
                args["operation_id"],
                command=command,
                action=action,
            )
        except (NotFoundError, ConflictError, ValidationError):
            # A start with no durable receipt is unknown, not evidence of failure. Do not
            # automatically replay it under this or a newly generated operation ID.
            ctx.unknown_operations.add(args["operation_id"])
            if command is not None:
                ctx.unknown_requests[args["operation_id"]] = (command, action)
            continue
        data = {"value": value}
        result = c.ToolResult(
            input=args,
            tool=name,
            research_id=ctx.research_id,
            resource_versions=tools.resource_versions(),
            status="ok",
            result_ref="result:" + digest([ctx.research_id, ctx.research, name, data]),
            data=data,
        ).model_dump(mode="json")
        ctx.results[result["result_ref"]] = result
        tools.runtime.store.write(
            row["id"],
            row["generation"],
            "receipt_recovered",
            {"operation_id": args["operation_id"], "result_ref": result["result_ref"]},
            artifact=result,
        )


def register_reference(ctx, reference):
    """Address a captured attachment or a passive selection without changing its role."""
    from grammosaic.assistant.tools.contracts import ToolResult
    from grammosaic.research.evidence_readings import snapshot_location

    data = {"value": reference}
    ref = "result:" + digest([ctx.research_id, data])
    result = ToolResult(
        input={} if reference["kind"] == "screen" else {"reference": reference["request"]},
        tool="workspace.reference",
        research_id=ctx.research_id,
        status="ok",
        result_ref=ref,
        object_ref=snapshot_location(ref, data),
        data=data,
    ).model_dump(mode="json")
    ctx.results[ref] = result
    return result


def read_discussion(tools, ctx):
    """Deliver every captured attachment without changing its original meaning."""
    results = []
    for reference in ctx.references:
        if (
            ctx.worker_scope
            and ctx.worker_scope.get("purpose") == "readability"
            and reference["kind"] == "report"
        ):
            from grammosaic.assistant.tasks.context import reader_report

            reference = {**reference, "value": reader_report(reference["value"])}
        results.append(register_reference(ctx, reference))
    return results
