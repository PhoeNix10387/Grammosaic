"""A real request stays available without a whole-message keyword execution veto."""

from types import SimpleNamespace

import pytest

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
    names = {function["name"] for function in agent.native_surface()[0]}
    assert "start" in names
    assert agent.start_request.text == text


def test_execution_still_requires_actual_start_request():
    agent = driver()
    agent.ctx.results.clear()
    agent.start_request = None
    assert "start" not in {function["name"] for function in agent.native_surface()[0]}
