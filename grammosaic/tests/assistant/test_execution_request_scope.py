"""A real request stays available without a whole-message keyword execution veto."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.workflows.runner import Decision
from tests.fixtures.assistant.advice import driver


@pytest.mark.parametrize(
    "text",
    [
        "不要拟合二值模型，请计算 PCA。",
        "Do not calculate PCA; fit the current model instead.",
        "Do not fit the old model. Fit the revised model.",
    ],
)
def test_scoped_request_does_not_hide_execution_capability(text):
    agent = driver()
    agent.ctx.results.clear()
    agent.start_request = SimpleNamespace(text=text, references=[])
    agent.requirements.discoverable_tools.append("code.execute")
    opened = agent.apply(Decision(step={"kind":"tools", "names":["open:code execution"]}))
    assert "code.execute" in opened["opened_tools"]
    assert "code__execute" in {f["name"] for f in agent.native_surface()[0]}
    assert not agent.ctx.results
    assert agent.start_request.text == text


def test_read_only_scope_cannot_grant_execution():
    agent = driver()
    agent.start_request = SimpleNamespace(text="Run this", references=[])
    with pytest.raises(ValueError, match="outside host task scope"):
        agent.apply(Decision(step={"kind":"tools", "names":["code.execute"]}))
    assert "code__execute" not in {f["name"] for f in agent.native_surface()[0]}
