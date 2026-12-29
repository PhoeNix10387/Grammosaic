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
INLINE_CODE_CHARACTERS = 8000


def tool_effect(tool, arguments):
    if getattr(tool, "name", None) == "code.workspace" and (
        arguments.get("action") in CODE_WORKSPACE_READ_ACTIONS
    ):
        return "read"
    return tool.effect


def supports_read(tool):
    return tool.effect == "read" or getattr(tool, "name", None) == "code.workspace"


# A read may produce evidence without changing adopted objects. Some such
# operations start fresh analyses, which an automatic delivery cannot initiate.
_NEW_ANALYSES = frozenset({
    "exploration.pairing_compare", "exploration.sensitivity", "exploration.masked_prediction",
})


def background_reader(tool):
    return supports_read(tool) and tool.name not in _NEW_ANALYSES


def background_operation(tool, arguments):
    """Read the original work, including its design, without rerunning an analysis."""
    if tool.name in {"research.ask", "workspace.activity.update"}:
        return True
    if not background_reader(tool) or tool_effect(tool, arguments) != "read":
        return False
    if tool.name == "exploration.form":
        return arguments.get("mode") == "read"
    if tool.name == "exploration.imputation":
        return arguments.get("mode", "coverage") == "coverage"
    return True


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
    # Bound to the working model view, not to a label in an assistant response.
    reply_direction: tuple[BaseModel, dict] | None = None
    unknown_operations: set[str] = field(default_factory=set)
    unknown_requests: dict[str, tuple] = field(default_factory=dict)
    # Lazy evidence can support a claim without becoming a tool action of this task.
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
