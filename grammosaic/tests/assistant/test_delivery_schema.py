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
    assert {"fit_executed", "text"}.isdisjoint(baseline["properties"])
    assert Report().fit_executed is False
    with pytest.raises(ValueError, match="fit_executed"):
        Report(fit_executed=True)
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
    driver.ctx.results["web"] = {
        "tool": "literature.web", "status": "ok",
        "input": {"action": {"type": "search", "queries": ["survey methods", "sample frame"]}},
    }
    driver.validate_delivery(Report(literature=[
        {**synthesis, "search_queries": ["population estimate", "sample frame"]},
    ]))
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



def test_conversational_finish_supports_citations_and_explicit_full_contract_discovery():
    from jsonschema import Draft202012Validator
    from grammosaic.assistant.workflows.runner import Decision
    from tests.fixtures.assistant.advice import driver

    agent = driver()
    agent.requirements = TaskRequirements(allowed_tools=[], discoverable_tools=["workspace.read"])
    def native_finish():
        functions = {item["name"]: item for item in agent.native_surface()[0]}
        return functions["finish"]["parameters"]

    full = native_finish()
    agent.brief_delivery = True
    brief = native_finish()
    report = brief["properties"]["report"]["anyOf"][0]
    assert set(report["properties"]) == {"claims", "gaps"}
    assert "finish.report" in brief["properties"]["report"]["description"]
    claim = {"analysis_fact_refs": [], "text": "This is a hypothesis.", "basis": "inference", "scope_basis": "unspecified",
             "evidence_refs": [], "qualification": ""}
    Draft202012Validator(brief).validate({
        "disposition": "answer", "text": "This is a hypothesis.",
        "report": {"claims": [claim], "gaps": []}, "next_steps": [],
    })

    def open_names(names):
        return agent.apply(Decision.model_validate({"step": {"kind": "tools", "names": names}}))

    mixed = open_names(["finish.report", "workspace.read", "analysis.start"])
    assert mixed["unavailable_tools"] == ["analysis.start"]
    assert "outside host task scope" in mixed["diagnostic"]
    assert mixed["opened_tools"] == [
        "workspace.read", "finish.report"
    ]
    assert agent.requirements.allowed_tools == ["workspace.read"]
    assert native_finish() == full
    assert open_names(["finish.report"]) == {"opened_tools": [], "already_available": ["finish.report"]}


@pytest.mark.parametrize("required", [
    {"variable_read_ids": ["m"]}, {"result_ids": ["r"]}, {"plan_ids": ["p"]},
    {"measurements": ["m"]}, {"literature": True}, {"background_delivery": True},
])
def test_machine_assessed_delivery_is_available_up_front(required):
    assert TaskRequirements(**required).structured_delivery
    assert not TaskRequirements(allowed_tools=["analysis.result"]).structured_delivery
