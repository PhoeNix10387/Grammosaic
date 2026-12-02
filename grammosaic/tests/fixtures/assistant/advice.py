"""Shared in-memory agent setup for advice and native harness checks."""

from types import SimpleNamespace

from grammosaic.assistant.tools.registry import register_tools
from grammosaic.assistant.tools.types import Invocation, ToolFailure


def tools():
    class Tools:
        report_review_resume = False

        def __init__(self):
            self.tools = {}
            self.runtime = None
            self.service = SimpleNamespace(proposals=lambda *args: [], get=lambda *args: {})
            register_tools(self)

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

        def check(self, ctx):
            if ctx.cancelled.is_set():
                raise ToolFailure("cancelled", "Stopped")

        def read_current(self, ctx):
            self.check(ctx)
            return self.service.get(ctx.owner, ctx.research_id)

        def descriptors(self):
            return [tool.descriptor() for tool in self.tools.values()]

    return Tools()


def context():
    ctx = Invocation(
        "owner",
        "research",
        {
            "view": {
                "analysis_plan": "plan",
                "analysis_revision": 3,
                "analysis_result": "result-original",
            },
        },
        task_id="task",
        task_generation=1,
    )
    ctx.results["result:original"] = {
        "status": "ok",
        "result_ref": "result:original",
        "tool": "analysis.result",
        "data": {"value": {"input": {"sample": {"languages": 12}}}},
    }
    return ctx


def driver():
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements

    t = tools()
    agent = ResearchAgent(
        t,
        context(),
        TaskRequirements(
            allowed_tools=["research.context", "analysis.result"],
            discoverable_tools=[name for name, tool in t.tools.items() if tool.effect == "read"],
        ),
    )
    # This dispatch-only fixture has no store or execution workers. Real owned
    # pending work is covered by the isolated database integration checks.
    agent.pending_background = lambda: []
    return agent
