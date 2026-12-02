"""Definition readers preserve actionable, versioned next-step attachments."""

from types import SimpleNamespace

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
    owner = ResearchDelivery()
    owner.ctx = SimpleNamespace(results=results, references=[])
    owner.tools = SimpleNamespace(
        result=lambda ctx, args: {"value": resolve(results, args.result_ref)}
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
    assert owner.next_step_recommendation(draft)["references"] == []
    results["result:fit"] = {
        "tool": "analysis.result",
        "status": "ok",
        "data": {
            "binding": {
                "analysis_result": "saved",
                "analysis_input_id": "input",
                "analysis_content_result_id": "content",
            }
        },
    }
    saved = owner.next_step_recommendation(draft.model_copy(update={"references": ["result:fit"]}))
    (reference,) = saved["references"]
    assert (
        reference["kind"],
        reference["result_handle"],
        reference["input_id"],
        reference["content_result_id"],
        reference["contrast_index"],
    ) == ("result", "saved", "input", "content", None)
