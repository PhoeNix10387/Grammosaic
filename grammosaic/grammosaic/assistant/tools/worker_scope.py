"""Bounded child tasks reuse domain tools without inheriting coordinator authority."""

from grammosaic.assistant.tools.types import ToolFailure, supports_read, tool_effect

PRIVATE_READS = {
    "exploration.lists",
    "knowledge.find",
    "knowledge.compare",
    "knowledge.contrast",
    "knowledge.choices",
    "knowledge.read",
    "knowledge.rows",
    "knowledge.recipe",
    "research.context",
    "research.history",
    "evidence.sources",
    "research.memory",
    "research.actions",
    "workspace.read",
    "workspace.path.read",
    "workspace.activity.read",
    "workspace.activity.source",
    "workspace.proposals.read",
    "code.list",
}

REVIEW_READS = {
    "evidence.result",
    "measurement.read",
    "variables.read",
    "variables.source",
    "data.connections",
}

# Saved scientific reads do not grant permission to run those readers again.
REVIEW_SAVED_SOURCE_READS = {
    "research.files",
    "literature.web",
    "web.fetch",
    "literature.contents",
    "literature.read",
    "literature.keyword",
    "literature.hybrid",
    "variables.keyword",
    "variables.semantic",
    "exploration.read",
    "exploration.compare",
}

# Inspecting a supplied adoption receipt does not authorize a workspace mutation.
# These receipts can include author explanations, so only the informed stage sees them.
REVIEW_INFORMED_OPERATION_RECEIPTS = {
    "materials.scope",
    "materials.categories",
    "measurement.interpret",
    "workspace.bag.add",
    "workspace.bag.remove",
}

# Author-supplied artifacts and execution stdout may contain interpretation. Their
# exact saved locations are available after independent reading. Classifying a
# code.execute receipt here never grants permission to execute code again.
REVIEW_INFORMED_SAVED_READS = {"research.record.read", "code.artifact", "code.execute"}


def review_report_ids(scope):
    """Only reports explicitly selected as review objects may reveal author prose."""
    return {
        node["report_id"]
        for key, node in scope.get("review", {}).get("facts", {}).get("nodes", {}).items()
        if key.startswith("report:") and node.get("report_id")
    }


def review_saved_source_allowed(scope, source_tool):
    """Classify saved sources separately from executable reviewer tools."""
    if source_tool == "research.record.save":
        source_tool = "research.record.read"
    return (
        source_tool in REVIEW_SAVED_SOURCE_READS
        or source_tool in REVIEW_READS
        or (
            scope.get("review_stage") == "informed"
            and (
                source_tool in REVIEW_INFORMED_OPERATION_RECEIPTS | REVIEW_INFORMED_SAVED_READS
                or source_tool == "workspace.report.read" and bool(review_report_ids(scope))
            )
        )
    )


def allowed_worker_tools(tools, allow_computation=False):
    """Host policy, separate from model discovery and research authorization."""
    allowed = {
        name
        for name, tool in tools.items()
        if supports_read(tool)
        and name not in PRIVATE_READS
        and not name.startswith("research.worker.")
        and not name.startswith("research.review.")
        and name != "research.ask"
    }
    if allow_computation:
        allowed.update({"code.execute", "chart.save"} & set(tools))
    return allowed


def stage_tools(scope, allowed):
    if scope.get("purpose") == "readability":
        return set(allowed) & {
            "workspace.report.read",
            "code.artifact",
            "workspace.visualization.read",
            "evidence.result",
        }
    if scope.get("review"):
        readers = REVIEW_READS
        if scope.get("review_stage") == "informed":
            readers = readers | {"research.record.read"}
            if review_report_ids(scope):
                readers = readers | {"workspace.report.read"}
        return set(allowed) & readers
    return set(allowed)


def check_worker_call(ctx, tools, name, arguments):
    scope = ctx.worker_scope
    if scope is None:
        return
    allowed = allowed_worker_tools(tools, scope.get("allow_computation", False))
    allowed &= set(scope["allowed_tools"])
    allowed = stage_tools(scope, allowed)
    if name not in allowed:
        raise ToolFailure("invalid_authorization", "Tool outside this bounded worker task")
    if name == "code.workspace" and tool_effect(tools[name], arguments) != "read":
        raise ToolFailure("invalid_authorization", "Worker tasks may only inspect script files")
    if (
        scope.get("review")
        and name == "workspace.report.read"
        and arguments.get("report_id") not in review_report_ids(scope)
    ):
        raise ToolFailure("invalid_authorization", "Report outside this scientific review")
    own_runs = [
        value.get("data", {}).get("value", {})
        for ref, value in ctx.results.items()
        if ref not in ctx.loaded_evidence_refs
        and value.get("tool") == "code.execute"
        and value.get("status") == "ok"
    ]
    if name == "code.execute":
        own_analyses = {(value.get("analysis") or {}).get("id") for value in own_runs}
        if (
            arguments.get("analysis_id") is not None
            and arguments["analysis_id"] not in own_analyses
        ):
            raise ToolFailure(
                "invalid_authorization", "Worker may only create or continue its own analysis"
            )
    if name == "chart.save":
        if arguments.get("run_id") not in {value.get("id") for value in own_runs}:
            raise ToolFailure("invalid_authorization", "Worker charts must use its own calculation")
        if arguments.get("replaces") is not None:
            raise ToolFailure(
                "invalid_authorization",
                "Worker may create candidate charts, not replace existing views",
            )
        if arguments.get("primary"):
            raise ToolFailure(
                "invalid_authorization", "Coordinator selects primary research artifacts"
            )
