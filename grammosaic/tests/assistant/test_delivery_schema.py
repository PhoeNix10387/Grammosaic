"""Finish has a stable contract while delivery enforces observed evidence."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.workflows.delivery import Report, ResearchDelivery, TaskRequirements


def delivery(results=None, **requirements):
    driver = ResearchDelivery()
    driver.ctx = Invocation("owner", "research", {}, results=results or {})
    driver.requirements = TaskRequirements(**requirements)
    return driver


def test_report_schema_is_independent_of_issued_evidence_and_task_requirements():
    baseline = delivery().report_schema()
    populated = delivery(
        {
            "read": {"status": "ok", "tool": "analysis.result"},
            "proposal": {"status": "ok", "tool": "workspace.proposal.create"},
            "diagnostic": {"status": "ok", "tool": "analysis.predictive"},
        },
        measurements=["measurement"],
        literature=True,
        result_ids=["result"],
        plan_ids=["plan"],
        controlled_analysis_facts=True,
        allowed_tools=[],
    )
    assert populated.report_schema() == baseline
    assert {
        "measurements",
        "literature",
        "result_interpretations",
        "plan_reviews",
        "proposals",
    } <= baseline["properties"].keys()
    assert "citation_status" not in baseline["$defs"]["Claim"]["properties"]
    interpretation = baseline["$defs"]["ResultInterpretation"]
    assert "fact_refs" in interpretation["required"]
    assert interpretation["properties"]["fact_refs"]["minItems"] == 1
    assert "minItems" not in interpretation["properties"]["contrast_names"]


def test_resumed_delivery_reuses_saved_literature_search_receipts():
    driver = delivery({
        "saved-search": {
            "tool": "literature.keyword",
            "status": "ok",
            "input": {"query": "population estimate"},
        }
    })
    driver.published_questions = lambda: []
    synthesis = {
        "question": "Which population estimate can we use?",
        "claims": [],
        "disagreements": [],
        "gaps": [],
        "search_queries": ["population estimate"],
        "suggested_queries": [],
    }
    assert not driver.ctx.trace
    driver.validate_delivery(Report(literature=[synthesis]))
    with pytest.raises(ValueError, match="searches that were not executed"):
        driver.validate_delivery(
            Report(literature=[{**synthesis, "search_queries": ["unissued search"]}])
        )


def result_delivery():
    observed = {
        "status": "ok",
        "tool": "analysis.result",
        "input": {"result_id": "original"},
        "data": {
            "value": {
                "version": "relationship-result-view-v3",
                "contrasts": [],
                "diagnostics": {"status": "synthetic_only"},
                "facts": [{"pointer": "/diagnostics"}],
            }
        },
    }
    driver = delivery({"issued": observed}, result_ids=["original"], controlled_analysis_facts=True)
    driver.tools = EvidenceTools()
    driver.tools.service = SimpleNamespace()
    driver.published_questions = lambda: []
    fact = "issued#/data/value/diagnostics"
    interpretation = {
        "result_ref": "issued",
        "fact_refs": [fact],
        "contrast_names": [],
        "claims": [
            {
                "text": "The saved diagnostic status is synthetic only.",
                "basis": "program_fact",
                "evidence_refs": [fact],
                "qualification": "No scientific calculation was evaluated.",
            }
        ],
        "limitations": ["Synthetic transport check only."],
    }
    return driver, interpretation


@pytest.mark.parametrize("fact_refs", [None, []])
def test_result_delivery_rejects_missing_or_empty_fact_bindings(fact_refs):
    driver, interpretation = result_delivery()
    if fact_refs is None:
        interpretation.pop("fact_refs")
    else:
        interpretation["fact_refs"] = fact_refs
    with pytest.raises(ValueError, match="must bind issued analysis facts"):
        driver.validate_delivery(Report(result_interpretations=[interpretation]))


def test_result_without_ordinary_contrasts_delivers_a_located_interpretation():
    driver, interpretation = result_delivery()
    driver.validate_delivery(Report(result_interpretations=[interpretation]))
    assert driver.delivery.status == "complete"


def test_upload_delivery_rejects_code_receipt_as_fitted_result_and_reuses_it_as_claim():
    driver, interpretation = result_delivery()
    driver.requirements.result_ids = []
    driver.ctx.results["issued"]["tool"] = "code.read"
    with pytest.raises(
        ValueError, match=r"finish.report.result_interpretations\[0\].result_ref.*code.read"
    ):
        driver.validate_delivery(Report(result_interpretations=[interpretation]))
    outcome = driver.validate_delivery(Report(claims=[{
        "text": "Saved code reports the registered observations.",
        "basis": "program_fact",
        "evidence_refs": ["issued#/data/value/diagnostics"],
        "qualification": "This is a registration check.",
    }]))
    assert outcome["claims"][0]["citation_status"] == "resolved"


@pytest.mark.parametrize(
    "field,value,error",
    [
        ("fact_refs", ["issued#/data/value/invented"], "Unknown analysis fact"),
        ("contrast_names", ["/contrasts/0"], "Invented numerical contrast"),
    ],
)
def test_result_delivery_preserves_actual_fact_and_contrast_membership(field, value, error):
    driver, interpretation = result_delivery()
    interpretation[field] = value
    with pytest.raises(ValueError, match=error):
        driver.validate_delivery(Report(result_interpretations=[interpretation]))


def test_generic_ready_status_does_not_fulfill_original_result_explanation():
    driver, _ = result_delivery()
    driver.validate_delivery(Report(text="The original synthetic analysis is ready."))
    assert driver.delivery.status == "partial"
    assert any(
        item.description == "result_interpretations" and item.state == "missing"
        for item in driver.delivery.items
    )


def test_diagnostic_read_does_not_block_a_substantive_local_text_answer():
    driver = delivery({"diagnostic": {"status": "ok", "tool": "analysis.predictive"}})
    driver.tools = SimpleNamespace(service=SimpleNamespace())
    driver.published_questions = lambda: []
    driver.validate_delivery(Report(text="The optional diagnostic was not performed."))
    assert driver.delivery.status == "complete"


@pytest.mark.parametrize("tool", ["workspace.proposal.create", "workspace.plan.save"])
def test_read_only_delivery_can_cite_an_already_committed_proposal(tool):
    driver = delivery({"issued": {"status": "ok", "tool": tool}}, allowed_tools=[])
    driver.tools = EvidenceTools()
    driver.tools.service = SimpleNamespace()
    driver.published_questions = lambda: []
    driver.validate_delivery(Report(proposals=["issued"]))
    assert driver.delivery.status == "complete"


@pytest.mark.parametrize("reference", ["invented", "foreign:proposal", "issued#/missing"])
def test_proposal_delivery_rejects_unissued_or_missing_references(reference):
    driver = delivery({"issued": {"status": "ok", "tool": "workspace.proposal.create"}})
    driver.tools = EvidenceTools()
    driver.tools.service = SimpleNamespace()
    driver.published_questions = lambda: []
    with pytest.raises(ToolFailure, match="issued valid|JSON pointer"):
        driver.validate_delivery(Report(proposals=[reference]))


def test_proposal_delivery_rejects_actual_evidence_of_the_wrong_kind():
    driver = delivery({"issued": {"status": "ok", "tool": "variables.read"}})
    driver.tools = EvidenceTools()
    driver.tools.service = SimpleNamespace()
    driver.published_questions = lambda: []
    with pytest.raises(ValueError, match="committed proposal"):
        driver.validate_delivery(Report(proposals=["issued"]))
