"""Definition readers preserve actionable, versioned next-step attachments."""

from types import SimpleNamespace

import pytest

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.workflows.delivery import NextStepDraft, ResearchDelivery


def test_definition_handle_attaches_exact_measurement_and_rejects_other_read_items():
    measurement = {"id": "wals:30A", "sha256": "a" * 64}
    result = {
        "tool": "variables.read",
        "status": "ok",
        "data": {"items": [{"measurement": measurement, "definition": {"name": "Gender"}}]},
    }
    results = {"result:definition": result}
    owner = SimpleNamespace(
        ctx=SimpleNamespace(results=results, references=[]),
        tools=SimpleNamespace(
            result=lambda ctx, args: {"value": resolve(results, args.result_ref)}
        ),
    )
    draft = NextStepDraft(
        title="Compare coding",
        reason="Check gender scope",
        message="Compare the original coding",
        references=["result:definition#/data/items/0"],
    )
    saved = ResearchDelivery.next_step_recommendation(owner, draft)
    assert saved["references"] == [
        {"kind": "variable", "measurement": measurement, "concept": None}
    ]
    result["tool"] = "unrelated.reader"
    with pytest.raises(ValueError, match="exact research object"):
        ResearchDelivery.next_step_recommendation(owner, draft)
