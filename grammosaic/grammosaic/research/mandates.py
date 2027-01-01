"""Bound a task to its actual request and apply subsequent restrictions monotonically."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import get_args

from grammosaic.errors import InvalidAuthorizationError
from grammosaic.platform.request_scope import RequestScope, Restriction
from grammosaic.storage.workspace import EventRow, ResearchRecord, TaskRow

_REPORTS = frozenset({"report", "report_suggestion"})
REPORT_ONLY = frozenset({"compute", "edit", "adopt", "delegate"})
READ_ONLY = REPORT_ONLY | _REPORTS
_TRIAL = READ_ONLY - {"compute"}
_ALL = frozenset(get_args(Restriction)) | _REPORTS
_in_flight = ContextVar("research_operation", default=None)


def interpret(session, task, value):
    """Keep one interpretation per real message. Retries and notifications cannot expand it."""
    from grammosaic.research.user_messages import bound_user_message

    message = bound_user_message(session, task)
    if (not message or message.task_id != task.id or task.payload.get("operation_scope")
            or task.payload.get("background_delivery") and message.generation != task.generation):
        return
    scope = RequestScope.model_validate(value, strict=True)
    task.payload = {
        **task.payload,
        "operation_scope": {**scope.model_dump(), "message_event_id": message.event_id},
    }


def scope_of(session, task):
    """Host continuations may use the original interpretation, never a new model grant."""
    source = task.payload.get("delegated_request")
    if source and not task.payload.get("user_message_event_id"):
        from grammosaic.research.user_messages import bound_user_message

        message = bound_user_message(session, task)
        task = session.get(TaskRow, message.task_id)
        scope = task.payload.get("operation_scope")
        if scope and scope["message_event_id"] != message.event_id:
            raise InvalidAuthorizationError("接续范围与原请求不符。")
        return scope
    return task.payload.get("operation_scope")


def current_changes(session, task):
    from grammosaic.research.user_messages import user_message_from_event

    for change in task.payload.get("mandate_changes", ()):
        source = session.get(TaskRow, change["task_id"])
        if not source or source.research_id != task.research_id or source.payload.get("withdrawn"):
            continue
        event = session.get(EventRow, change["message_event_id"])
        withdrawn_from = source.payload.get("withdrawn_from_generation")
        if (
            event and event.task_id == source.id and event.payload.get("kind") == "message"
            and (not withdrawn_from or event.generation < withdrawn_from)
            and change["excerpt"] in user_message_from_event(event).text
        ):
            yield change


def limits_for(scope):
    if not scope:
        return frozenset()
    mode = scope["mode"]
    limits = {
        "read": READ_ONLY, "trial": _TRIAL, "report": REPORT_ONLY,
        "research": frozenset({"delegate"}), "delegate": frozenset(),
    }[mode] | frozenset(scope["forbid"])
    products = scope["products"]
    if "report" in limits:
        limits |= _REPORTS
    elif "report" not in products:
        if "report_suggestion" in products:
            limits |= {"report"}
        elif mode != "report":
            limits |= _REPORTS
    return limits


def operating_scope(session, task):
    """Intersect the interpreted request with the host action and all live amendments."""
    from grammosaic.research.autoresearch import active_for_task

    payload = task.payload
    if payload.get("withdrawn") or (payload.get("work_resolution") or {}).get(
        "disposition"
    ) in {"superseded", "stopped"}:
        return {"unavailable": sorted(_ALL)}
    scope = scope_of(session, task)
    limits = limits_for(scope)
    products = scope["products"] if scope else []
    if (payload.get("request") or {}).get("requested_output") == "report":
        limits |= REPORT_ONLY
        products = (
            ["report", "report_suggestion"] if "report_suggestion" in products else ["report"]
        )
    elif (
        not scope and payload.get("background_from") and not payload.get("delegation_id")
        and not payload.get("user_message_event_id")
    ):
        limits |= READ_ONLY
    if payload.get("delegation_id"):
        mandate = active_for_task(session.get(ResearchRecord, task.research_id), task)
        products = mandate["requested_outputs"]
        if mandate.get("change_source") and "report" not in products:
            limits |= _REPORTS
    elif payload.get("background_delivery"):
        # A completion notice authorizes reading its output. A document must have
        # been requested by the researcher before this automatic handoff.
        limits |= REPORT_ONLY
        if "report" in limits or (
            not scope and (payload.get("request") or {}).get("requested_output") != "report"
        ):
            limits |= _REPORTS
    changes = list(current_changes(session, task))
    for change in changes:
        limits |= frozenset(change["forbid"])
        if "report" in change["forbid"] or "report" not in change["requested_outputs"]:
            limits |= _REPORTS
    if changes:
        products = changes[-1]["requested_outputs"]
    return {
        **({"mode": scope["mode"], "target": scope["target"]} if scope else {}),
        **({"products": [p for p in products if p not in limits]}
           if scope or changes or products else {}),
        **({"unavailable": sorted(limits)} if limits else {}),
        **({"latest_change": changes[-1]["excerpt"]} if changes else {}),
    }


def effective_limits(session, task):
    return frozenset(operating_scope(session, task).get("unavailable", ()))


def review_limits(session, principal):
    """An independent check inherits all restrictions and cannot adopt or commission work."""
    limits = effective_limits(session, principal)
    return limits | (_TRIAL if scope_of(session, principal) else READ_ONLY)


@contextmanager
def performing(task_id, generation, effects):
    """Carry host-derived effects through nested writes without model-supplied flags."""
    token = _in_flight.set((task_id, generation, effects))
    try:
        yield
    finally:
        _in_flight.reset(token)


def check_operation(session, task, effects=None, *, review=False):
    if effects is None:
        current = _in_flight.get()
        if not current or current[:2] != (task.id, task.generation):
            return
        effects = current[2]
    if not effects:
        return
    limits = review_limits(session, task) if review else effective_limits(session, task)
    if denied := effects & limits:
        raise InvalidAuthorizationError(
            "Outside the current research request (" + ", ".join(sorted(denied))
            + "). Use existing evidence or explain what remains unavailable."
        )
