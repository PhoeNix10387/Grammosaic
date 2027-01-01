"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

import hashlib
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


class ToolFailure(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


class IssuedObservation(dict):
    """Detached tool observation whose contents the host treats as fixed after issue."""


CODE_WORKSPACE_READ_ACTIONS = ("list", "read", "search", "diff")
CODE_WRITES = frozenset({"code.workspace", "code.edit", "code.execute"})
REPORT_SUGGESTION_FIELDS = frozenset({
    "report_id", "suggestion", "text_edits", "citation_edits", "complete",
})
INLINE_CODE_CHARACTERS = 8000


def tool_effect(tool, arguments):
    if getattr(tool, "name", None) == "code.workspace" and (
        arguments.get("action") in CODE_WORKSPACE_READ_ACTIONS
    ):
        return "read"
    return tool.effect


def supports_read(tool):
    return tool.effect == "read" or getattr(tool, "name", None) == "code.workspace"


# Evidence identity and authority are different. A reproducible estimate can
# have a read receipt while still starting a new scientific comparison.
_NEW_ANALYSES = frozenset({
    "exploration.pairing_compare", "exploration.sensitivity", "exploration.masked_prediction",
    "exploration.compare", "code.execute",
})
_ADOPTIONS = frozenset({
    "knowledge.adopt", "knowledge.review", "measurement.interpret",
    "workspace.proposal.resolve", "workspace.judgment.save", "code.save_measurement",
    "materials.reduction.select", "materials.scope", "materials.categories",
    "code.artifact.replace", "workspace.delegation.materials",
})
_MIXED_READS = {
    "code.workspace": {"action": "read"},
    "exploration.form": {"mode": "read"},
    "exploration.imputation": {"mode": "coverage"},
}


def _selection(query):
    # Only paging can vary. Do not accept a model's claim that its own
    # input_materials or filters are the same as the submitted selection.
    return {k: v for k, v in query.items() if k not in {"offset", "limit"}}


def captured_selections(references, screen, previous):
    """Exact observation requests issued by the workbench at message time."""
    queries = [ref.get("read_query") for ref in references]
    if screen:
        queries.append(screen.get("read_query"))
    queries.extend(
        item["arguments"].get("query") for item in (previous or {}).get("readers", [])
        if item["tool"] == "exploration.read"
    )
    return tuple(_selection(q) for q in queries if q and q.get("input_materials"))


def operation_effects(tool, arguments, ctx=None):
    """Authority needed for the actual sub-operation, independent of receipt storage."""
    name = tool.name
    if name == "research.review":
        return {"compute"} if arguments.get("allow_calculation") else set()
    if name == "exploration.read":
        query = arguments.get("query")
        pinned = getattr(ctx, "captured_selections", ())
        if isinstance(query, dict) and _selection(query) in pinned:
            return set()
        return {"compute"}
    if name in _NEW_ANALYSES or (
        name == "exploration.form" and arguments.get("mode") != "read"
        or name == "exploration.imputation" and arguments.get("mode", "coverage") != "coverage"
        or name == "exploration.sample" and (
            arguments.get("estimate") is not None or arguments.get("view") == "table"
            or arguments.get("weighting") is not None
        )
    ):
        return {"compute"}
    if name == "materials.transform":
        return {"edit", "compute"}
    if name == "workspace.delegation.start":
        reports = "report" in (arguments.get("requested_outputs") or [])
        return {"delegate", "report"} if reports else {"delegate"}
    if (
        name == "workspace.report.generate"
        and arguments.get("complete", False) is False
        and all(isinstance(arguments.get(k), str) and arguments[k].strip()
                for k in ("report_id", "suggestion"))
        and (arguments.get("text_edits") or arguments.get("citation_edits"))
        and all(k in REPORT_SUGGESTION_FIELDS or v is None for k, v in arguments.items())
    ):
        return {"report_suggestion"}
    if name in {"workspace.report.generate", "workspace.report.progress"}:
        return {"report"}
    if name == "web.import_data":
        return {"external", "edit"}
    if name == "web.fetch":
        return {"external"}
    if name == "code.workspace" and arguments.get("action") in {"create", "fork"}:
        return {"edit"}
    if name in _ADOPTIONS:
        return {"adopt", "edit"}
    if name == "research.ask" or tool_effect(tool, arguments) == "read":
        return set()
    return {"edit"}


def available_under(tool, limits, ctx=None):
    """The catalog includes a mixed tool only if at least one reading remains."""
    if tool.name == "exploration.read" and getattr(ctx, "captured_selections", ()):
        return True
    if tool.name == "workspace.report.generate" and "report_suggestion" not in limits:
        return True
    return not limits.intersection(operation_effects(tool, _MIXED_READS.get(tool.name, {})))


def background_reader(tool):
    from grammosaic.research.mandates import READ_ONLY

    return (
        tool.name != "research.review" and supports_read(tool) and available_under(tool, READ_ONLY)
    )


def background_operation(tool, arguments, ctx=None):
    from grammosaic.research.mandates import READ_ONLY

    return tool.name != "research.review" and not READ_ONLY.intersection(
        operation_effects(tool, arguments, ctx)
    )


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[BaseModel]
    output: type[BaseModel]
    handler: Callable
    effect: str = "read"

    # Discovery identifies capabilities; description retains the full native call contract.
    discovery_summary: str = ""
    # An action on a returned object is useful only if this task can expose it.
    next_actions: tuple[tuple[str, str], ...] = ()

    def instructions(self, permitted=None):
        if not self.next_actions:
            return self.description
        return " ".join([
            self.description,
            *(text for name, text in self.next_actions if permitted is None or name in permitted),
        ])

    def descriptor(self):
        return {
            "name": self.name,
            "description": self.instructions(),
            "effect": self.effect,
            "input": self.input.model_json_schema(),
            "output": self.output.model_json_schema(),
        }


@dataclass
class Invocation:
    """Constructed by trusted host, never deserialized from model arguments."""

    owner: str
    research_id: str
    research: dict
    cancelled: threading.Event = field(default_factory=threading.Event)
    results: dict = field(default_factory=dict)
    trace: list = field(default_factory=list)
    progress: int = 0
    lock: threading.RLock = field(default_factory=threading.RLock)
    task_id: str | None = None
    task_generation: int | None = None
    references: list[dict] = field(default_factory=list)
    captured_selections: tuple[dict, ...] = ()
    # Bound to the working model view, not to a label in an assistant response.
    reply_direction: tuple[BaseModel, dict] | None = None
    unknown_operations: set[str] = field(default_factory=set)
    unknown_requests: dict[str, tuple] = field(default_factory=dict)
    # Inherited or lazily loaded evidence can support a claim without counting as our action.
    loaded_evidence_refs: set[str] = field(default_factory=set)
    unavailable_tools: dict[str, str] = field(default_factory=dict)
    # Exact source revisions delivered by this invocation, excluding loaded evidence.
    observed_script_revisions: dict[str, str] = field(default_factory=dict)
    notify_question: Callable[[], bool] | None = None
    # Audit links only. Neither the CLI nor a tool argument chooses a run ID.
    native_origin: tuple[str, str] | None = None
    code_operation_id: str | None = None

    def cancel(self):
        with self.lock:
            self.cancelled.set()
