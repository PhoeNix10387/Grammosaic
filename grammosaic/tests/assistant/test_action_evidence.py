"""Published questions retain exact host evidence checks."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.config import ResourceConfig
from tests.fixtures.assistant.native import native_parameters


def test_stable_reference_schema_retains_host_evidence_validation():
    from jsonschema import Draft202012Validator

    ctx = Invocation("owner", "study", {"view": {}})
    for i in range(3):
        ref = f"read-{i}"
        ctx.results[ref] = {
            "result_ref": ref,
            "tool": "research.context",
            "status": "ok",
            "data": {"value": {}},
        }
    tools = ResearchTools(
        SimpleNamespace(evidence=None, get=lambda *a: ctx.research, proposals=lambda *a: []),
        ResourceConfig(),
    )
    driver = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["research.ask"]))
    schema = native_parameters(driver, "research.ask")
    validator = Draft202012Validator(schema)
    arguments = {
        "question": "Which next step?",
        "researcher_action": None,
        "rationale": "The expert must choose the intended research direction.",
        "affected_work": [],
        "visual": None,
        "evidence_refs": ["unknown"],
        "gaps": [],
        "options": [],
        "blocking": True,
        "targets": [],
    }
    assert schema["properties"]["evidence_refs"]["items"]
    validator.validate(arguments)
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.errors import NotFoundError

    def missing(*args):
        raise NotFoundError()

    tools.saved_result = missing
    with pytest.raises(ToolFailure, match="issued valid evidence"):
        tools.references(ctx, ["unknown"])
    arguments["evidence_refs"] = ["E1"]
    validator.validate(arguments)
    finish = native_parameters(driver, "finish")
    Draft202012Validator(finish).validate(
        {
            "disposition": "answer",
            "text": "Read context.",
            "report": None,
            "activity_update": None,
            "next_steps": [],
        }
    )
