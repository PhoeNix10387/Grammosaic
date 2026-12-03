"""Recover receipts and re-read graphical discussions within the current frozen task."""

from pydantic import ValidationError
from sqlalchemy import select

from grammosaic.app.storage import EventRow
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.handlers.actions import (
    ACTION_COMMANDS,
    ACTION_WRITES,
    ActionHandoff,
    handed_off,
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


def recognized_start_context(message, target, plans=(), saved_plans=()):
    """Bind an attached object or an explicitly named frozen plan; never guess a target."""
    if message is None:
        return None
    from grammosaic.app.research.action_contracts import HostStartContext

    inputs = [ref.request for ref in message.references if ref.kind == "input"]
    attached = [ref.value for ref in message.references if ref.kind == "plan"]
    if target is None:
        if len(inputs) + len(attached) != 1:
            return None
    else:
        inputs = [ref for ref in inputs if ref.input_job_id == target]
    if len(inputs) == 1:
        return HostStartContext(
            task_id=message.task_id,
            generation=message.generation,
            user_message_event_id=message.event_id,
            input_job_id=inputs[0].input_job_id,
            input_id=inputs[0].input_id,
        )

    candidates = (
        attached
        if target is None
        else [
            plan
            for plan in [*attached, *plans]
            if (plan.id if hasattr(plan, "id") else plan["id"]) == target
        ]
    )
    if not candidates:
        return None
    plan = candidates[0]
    from grammosaic.research.objects import WorkspacePlan

    if isinstance(plan, dict):
        plan = WorkspacePlan.model_validate(plan)
    saved = next((p for p in reversed(saved_plans) if p["id"] == plan.id), None)
    if saved is not None:
        plan = WorkspacePlan.model_validate(saved)
    return HostStartContext(
        task_id=message.task_id,
        generation=message.generation,
        user_message_event_id=message.event_id,
        workspace_plan_id=plan.id,
        workspace_plan_version=plan.version,
    )


def saved_plan_results(ctx, service=None):
    """Actual plan revisions and exact proposal adoption targets from this invocation."""
    plans = []
    for result in ctx.results.values():
        if result.get("status") != "ok":
            continue
        if result.get("tool") == "workspace.plan.save":
            plans.append(result["data"]["value"])
        elif service is not None and result.get("tool") == "workspace.plan.update_dependence":
            receipt = result["data"]["value"]
            plan = service.plan(ctx.owner, ctx.research_id, receipt["id"])
            if plan["version"] == receipt["version"]:
                plans.append(plan)
        elif (
            service is not None
            and result.get("tool") == "workspace.proposal.resolve"
            and result.get("input", {}).get("outcome") == "adopt"
        ):
            proposal = service.proposal(ctx.owner, ctx.research_id, result["input"]["proposal_id"])
            if proposal["kind"] == "plan" and proposal["status"] == "adopted":
                plans.extend(
                    plan
                    for plan in result["data"]["value"]["plans"]
                    if (plan["id"], plan["version"])
                    == (proposal["plan_id"], proposal["adopted_plan_version"])
                )
    return plans


def check_start_binding(ctx, start, service=None, *, plans=None):
    if start.input_job_id is not None:
        if any(
            ref["kind"] == "input"
            and (ref["request"]["input_job_id"], ref["request"]["input_id"])
            == (start.input_job_id, start.input_id)
            for ref in ctx.references
        ):
            return
        raise ToolFailure("invalid_reference", "Start must target the attached frozen input")
    frozen_plans = [
        *(ref["value"] for ref in ctx.references if ref["kind"] == "plan"),
        *(ctx.research.get("plans", []) if plans is None else plans),
        *saved_plan_results(ctx, service),
    ]
    if not any(
        (plan["id"], plan["version"]) == (start.workspace_plan_id, start.workspace_plan_version)
        for plan in frozen_plans
    ):
        raise ToolFailure(
            "invalid_reference", "Start must target the original frozen workspace plan"
        )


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
                    "context": start.get("host_context")
                    if name == "analysis.start"
                    else {"task_id": row["id"], "generation": generation},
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
        if handed_off(value):
            raise ActionHandoff(value)
        data = {"value": value}
        result = c.ToolResult(
            input=args,
            tool=name,
            research_id=ctx.research_id,
            evidence=ctx.research["evidence"],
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


def read_discussion(tools, ctx):
    """Deliver every captured attachment without changing its original meaning."""
    from grammosaic.assistant.tools.contracts import ToolResult

    def result_seed(owned, result_id):
        from grammosaic.modeling.methods.method_reading import method_reading

        plan = owned["plan"]
        return (
            "analysis.result",
            {"result_id": result_id},
            {
                "value": owned["value"],
                "method": method_reading(plan["specification"]),
                "binding": {
                    "analysis_contract": plan["specification"]["version"],
                    "analysis_plan": plan["id"],
                    "analysis_revision": plan["revision"],
                    "analysis_input_job": owned["input_job_id"],
                    "analysis_input_id": owned["value"]["input"]["input_id"],
                    "analysis_result": owned["id"],
                    "analysis_content_result_id": owned["value"]["result_id"],
                },
            },
        )

    results = []
    for reference in ctx.references:
        if (
            ctx.worker_scope
            and ctx.worker_scope.get("purpose") == "readability"
            and reference["kind"] == "report"
        ):
            from grammosaic.assistant.tasks.context import reader_report

            reference = {**reference, "value": reader_report(reference["value"])}
        data = {"value": reference}
        selected_result = reference["kind"] == "result" and reference["value"].get("scope") == "selection"
        if selected_result:
            data["binding"] = reference["value"]["binding"]
        result = ToolResult(
            input={"reference": reference["request"]},
            tool="workspace.reference",
            research_id=ctx.research_id,
            evidence=ctx.research["evidence"],
            status="ok",
            result_ref="result:" + digest([ctx.research_id, data]),
            data=data,
        ).model_dump(mode="json")
        ctx.results[result["result_ref"]] = result
        results.append(result)
        if selected_result or reference["kind"] not in {"report", "comparison", "reduction", "result"}:
            continue
        # Reader-shaped artifacts expose the captured original through existing evidence
        # and schema consumers. No live read or calculation replaces the attachment.
        seeds = []
        if reference["kind"] == "report":
            seeds.append(
                (
                    "workspace.report.read",
                    {"report_id": reference["request"]["report_id"]},
                    {"value": reference["value"]},
                )
            )
        elif reference["kind"] == "result":
            seeds.append(result_seed(reference["value"], reference["request"]["result_handle"]))
        elif reference["kind"] == "reduction":
            seeds.append(
                (
                    "workspace.reduction.read",
                    {"calculation_id": reference["request"]["calculation_id"]},
                    {"value": reference["value"]},
                )
            )
        else:
            seeds.append(
                (
                    "analysis.model_comparison",
                    {
                        key: {"result_id": reference["request"][key]["result_id"]}
                        for key in ("left", "right")
                    },
                    {
                        "value": {
                            **{key: reference["request"][key] for key in ("left", "right")},
                            "value": reference["value"],
                        }
                    },
                )
            )
            for side in ("left", "right"):
                seeds.append(result_seed(reference[side], reference["request"][side]["result_id"]))
        for name, arguments, data in seeds:
            observed = ToolResult(
                input=arguments,
                tool=name,
                research_id=ctx.research_id,
                evidence=ctx.research["evidence"],
                status="ok",
                result_ref="result:" + digest([ctx.research_id, name, arguments, data]),
                data=data,
            ).model_dump(mode="json")
            ctx.results[observed["result_ref"]] = observed
            results.append(observed)
    return results
