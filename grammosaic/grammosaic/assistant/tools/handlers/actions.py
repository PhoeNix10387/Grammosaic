"""Model consumers of owned actions. User replies and grants have no model tool."""

import hashlib
import json
from copy import deepcopy

from pydantic import create_model

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.relationships.defaults import ResearchDesignDefaults
from grammosaic.app.research import action_contracts as host
from grammosaic.app.storage import ReceiptRecord
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import AssetUnavailableError, ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.code_inputs import PreparationInput, preparation_mount
from grammosaic.research.objects import WorkspacePlan


def command_input(name, command):
    """Project the authoritative fields, excluding the trusted Invocation context."""
    return create_model(
        name,
        __base__=Model,
        **{
            key: (value.annotation, deepcopy(value))
            for key, value in command.model_fields.items()
            if key != "context"
        },
    )


AskInput = command_input("AskInput", host.PublishQuestion)
StopInput = command_input("StopInput", host.StopResearchJob)
StartInput = command_input("StartInput", host.StartRequestedAnalysis)


class ActionsInput(Model):
    # None reads linked context. A concrete ID reads the original operation only.
    operation_id: str | None = None


class JobInput(Model):
    job_id: str


OperationValue = (
    host.QuestionOut | host.ChoiceOut | host.ActionReceipt | JobOut | PreparationOut | WorkspacePlan
)


class ActionsOutput(Model):
    value: host.ActionState | OperationValue


class QuestionOutput(Model):
    value: host.QuestionOut


class ReceiptOutput(Model):
    value: host.ActionReceipt


class PreparationJobOutput(PreparationOut):
    preparation_job_id: str
    content_digest: str | None
    code_input: PreparationInput | None


class JobOutput(Model):
    value: JobOut | PreparationJobOutput


class DesignDefaultsOutput(Model):
    value: ResearchDesignDefaults


ACTION_WRITES = {
    "analysis.start",
    "research.ask",
    "analysis.stop_job",
}
ACTION_TOOLS = ACTION_WRITES | {"research.actions", "analysis.job", "analysis.binary_defaults"}

# Same commands and operation namespace as the owned host, used only to verify
# the original saved receipt. These do not replay a command or confer authority.
ACTION_COMMANDS = {
    "analysis.start": (host.StartRequestedAnalysis, "start"),
    "research.ask": (host.PublishQuestion, "publish"),
    "analysis.stop_job": (host.StopResearchJob, "stop"),
}


def handed_off(receipt):
    return bool(
        receipt.get("continuation_task_id")
        or (receipt.get("preparation") or {}).get("analysis_requested")
        or (receipt.get("action") == "start" and receipt.get("job"))
    )


class ActionHandoff(Exception):
    """A committed receipt ended this generation and queued the next work."""

    def __init__(self, receipt):
        self.receipt = receipt
        target = (
            receipt.get("continuation_task_id")
            or (receipt.get("preparation") or {}).get("id")
            or (receipt.get("job") or {}).get("id")
        )
        super().__init__("Committed research action continued in " + str(target))


class ActionOutcomeUnknown(Exception):
    """Stop generation without attempting another write or a new operation identity."""

    code = "action_outcome_unknown"


def operation_receipt(service, owner, research_id, operation_id, *, command=None, action=None):
    """Same owned receipt lookup as HTTP; never replay an unknown command."""
    with service.database.session() as session:
        service.research.owned(session, owner, research_id)
        row = session.get(ReceiptRecord, (owner, operation_id))
        if row is None:
            raise NotFoundError
        # Workspace plans carry ownership in the enclosing research record.
        if row.result.get("research_id") != research_id and (
            "definition" not in row.result
            or not any(
                plan["id"] == row.result.get("id")
                for plan in service.research.owned(session, owner, research_id).payload["plans"]
            )
        ):
            raise NotFoundError
        if command is not None:
            expected = hashlib.sha256(
                json.dumps(
                    ["research-actions-v1", research_id, action, command.model_dump(mode="json")],
                    sort_keys=True,
                    allow_nan=False,
                ).encode()
            ).hexdigest()
            if row.request_hash != expected:
                raise ConflictError("Original operation belongs to a different request")
        from pydantic import TypeAdapter

        return (
            TypeAdapter(OperationValue)
            .validate_json(json.dumps(row.result, allow_nan=False), strict=True)
            .model_dump(mode="json")
        )


class ActionTools:
    def action_service(self, ctx):
        if not ctx.task_id or not ctx.task_generation:
            raise ToolFailure("invalid_input", "Research actions require a durable task")
        service = getattr(self.service, "actions", None)
        if service is None:
            raise ToolFailure("service_unavailable", "Owned research action host unavailable")
        return service

    @staticmethod
    def action_context(ctx):
        return host.ActionContext(task_id=ctx.task_id, generation=ctx.task_generation)

    def actions(self, ctx, args):
        service = self.action_service(ctx)
        if args.operation_id is None:
            value = service.state(ctx.owner, ctx.research_id, self.action_context(ctx))
        else:
            expected = ctx.unknown_requests.get(args.operation_id)
            value = operation_receipt(
                service,
                ctx.owner,
                ctx.research_id,
                args.operation_id,
                **({"command": expected[0], "action": expected[1]} if expected else {}),
            )
            if expected:
                ctx.unknown_operations.discard(args.operation_id)
                ctx.unknown_requests.pop(args.operation_id, None)
        return {"value": value}

    def _action(self, ctx, args, request, method, *, context=None, receipt_action=None, **kwargs):
        service = self.action_service(ctx)
        if ctx.unknown_operations:
            raise ActionOutcomeUnknown("Read the original operation receipt before another write")
        command = request.model_validate(
            {
                **args.model_dump(mode="json"),
                "context": (context or self.action_context(ctx)).model_dump(),
            },
            strict=True,
        )
        try:
            value = getattr(service, method)(ctx.owner, ctx.research_id, command, **kwargs)
        except (ConflictError, NotFoundError, FrozenAccessError):
            raise  # Explicit owned rejection; no unknown outcome or automatic retry.
        except Exception as exc:
            try:
                action = receipt_action or kwargs.get("action", method)
                value = operation_receipt(
                    service,
                    ctx.owner,
                    ctx.research_id,
                    command.operation_id,
                    command=command,
                    action=action,
                )
            except Exception as receipt_error:
                if isinstance(receipt_error, NotFoundError) and isinstance(
                    exc, AssetUnavailableError
                ):
                    raise ToolFailure("service_unavailable", str(exc)) from exc
                ctx.unknown_operations.add(command.operation_id)
                ctx.unknown_requests[command.operation_id] = (command, action)
                raise ActionOutcomeUnknown(
                    "Action outcome unknown; inspect operation " + command.operation_id
                ) from exc
        return {"value": value}

    def ask(self, ctx, args):
        return self._action(ctx, args, host.PublishQuestion, "publish")

    def design_defaults(self, ctx, _):
        return {"value": self.action_service(ctx).design_defaults(ctx.owner, ctx.research_id)}

    def start_analysis(self, ctx, args):
        if not isinstance(ctx.start_context, host.HostStartContext):
            raise ToolFailure("invalid_input", "No recognized actual user start request")
        if (ctx.start_context.task_id, ctx.start_context.generation) != (
            ctx.task_id,
            ctx.task_generation,
        ):
            raise ToolFailure("stale_version", "Start context belongs to another task generation")
        return self._action(
            ctx,
            args,
            host.StartRequestedAnalysis,
            "start_requested",
            context=ctx.start_context,
            receipt_action="start",
        )

    def job(self, ctx, args):
        service = self.action_service(ctx)
        value = service.job(ctx.owner, ctx.research_id, args.job_id)
        if "ordinary_version" in value or "analysis_requested" in value:
            value = {**value, **preparation_mount(value)}
        return {"value": value}

    def stop_job(self, ctx, args):
        if ctx.user_run_request is not None and ctx.user_run_request != "stop":
            raise ToolFailure(
                "invalid_input", "The current user request asks for reading, not stopping"
            )
        return self._action(ctx, args, host.StopResearchJob, "stop")
