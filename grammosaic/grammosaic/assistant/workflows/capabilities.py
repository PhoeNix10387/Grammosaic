"""Task relevance is separate from trusted host execution permissions."""

from typing import Literal

SkillID = Literal["research", "materials", "analysis", "workbench", "reporting", "literature"]


COMMON_READS = {"research.context", "research.memory", "evidence.result"}


def discoverable_reads(tools):
    """Discovery exposes registered reads; it never enlarges write authorization."""
    return {name for name, tool in tools.items() if tool.effect == "read"}


def discoverable_tools(tools, *, actions=False):
    """Owned actions remain protected by actual user requests and host state."""
    from grammosaic.assistant.tools.handlers.actions import ACTION_TOOLS

    return (
        discoverable_reads(tools)
        | {name for name, tool in tools.items() if tool.effect == "workspace_write"}
        | (set(tools) & ACTION_TOOLS if actions else set())
    ) - {"analysis.start"}  # Recognized host route only; discovery cannot confer start intent.


def catalogue(registry, tools, permitted):
    """Knowledge catalogue; tool discovery uses the registered tool contracts separately."""
    return registry.catalogue()
