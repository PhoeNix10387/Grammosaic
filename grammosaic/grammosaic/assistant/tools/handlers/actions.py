"""Model consumers of owned actions. User replies and grants have no model tool."""

import hashlib
import json

from grammosaic.app.research import action_contracts as host
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import AssetUnavailableError, ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.storage.workspace import ReceiptRecord

AskInput = host.AskInput


class ActionsInput(Model):
    # None reads linked context. A concrete ID reads the original operation only.
    operation_id: str | None = None


OperationValue = host.QuestionOut | host.ChoiceOut


class ActionsOutput(Model):
    value: host.ActionState | OperationValue


class QuestionOutput(Model):
    value: host.QuestionOut


ACTION_WRITES = {"research.ask"}
ACTION_TOOLS = ACTION_WRITES | {"research.actions"}

# Same commands and operation namespace as the owned host, used only to verify
# the original saved receipt. These do not replay a command or confer authority.
ACTION_COMMANDS = {
    "research.ask": (host.PublishQuestion, "publish"),
}


class ActionOutcomeUnknown(Exception):
    """Stop generation without attempting another write or a new operation identity."""

    code = "action_outcome_unknown"


def operation_receipt(service, owner, research_id, operation_id, *, command=None, action=None):
    """Same owned receipt lookup as HTTP; never replay an unknown command."""
    with service.database.session() as session:
        service.research.require_owner(session, owner, research_id)
        row = session.get(ReceiptRecord, (owner, operation_id))
        if row is None:
            raise NotFoundError
        if row.result.get("research_id") != research_id:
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
        except (ConflictError, NotFoundError):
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
