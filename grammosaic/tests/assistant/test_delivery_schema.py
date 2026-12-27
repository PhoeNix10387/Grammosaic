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
            "read": {"status": "ok", "tool": "code.artifact"},
            "proposal": {"status": "ok", "tool": "workspace.proposal.create"},
            "diagnostic": {"status": "ok", "tool": "code.read"},
        },
        measurements=["measurement"],
        literature=True,
        allowed_tools=[],
    )
    assert populated.report_schema() == baseline
    assert {"measurements", "literature", "claims", "proposals", "gaps"} <= baseline[
        "properties"
    ].keys()
    assert "citation_status" not in baseline["$defs"]["ReplyClaim"]["properties"]
    assert "evidence_refs" in baseline["$defs"]["ReplyClaim"]["required"]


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


def test_delivery_can_locate_a_diagnostic_without_a_fit_contract():
    driver = delivery(
        {
            "issued": {
                "tool": "code.artifact",
                "status": "ok",
                "result_ref": "issued",
                "data": {"value": {"diagnostics": {"status": "missing"}}},
            }
        }
    )
    driver.tools = EvidenceTools()
    driver.tools.service = SimpleNamespace()
    driver.published_questions = lambda: []
    outcome = driver.validate_delivery(Report(claims=[{
        "text": "Saved code reports the registered observations.",
        "basis": "program_fact",
        "evidence_refs": ["issued#/data/value/diagnostics"],
        "qualification": "This is a registration check.",
    }]))
    assert outcome["claims"][0]["citation_status"] == "resolved"
def test_diagnostic_read_does_not_block_a_substantive_local_text_answer():
    driver = delivery({"diagnostic": {"status": "ok", "tool": "code.read"}})
    driver.tools = SimpleNamespace(service=SimpleNamespace())
    driver.published_questions = lambda: []
    driver.validate_delivery(Report(text="The optional diagnostic was not performed."))
    assert driver.delivery.status == "complete"


@pytest.mark.parametrize("tool", ["workspace.proposal.create"])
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
    claim = {
        "text": "This is a hypothesis.",
        "basis": "inference",
        "scope_basis": "unspecified",
        "evidence_refs": [],
        "qualification": "",
    }
    Draft202012Validator(brief).validate({
        "disposition": "answer", "text": "This is a hypothesis.",
        "report": {"claims": [claim], "gaps": []}, "next_steps": [],
    })

    def open_names(names):
        return agent.apply(Decision.model_validate({"step": {"kind": "tools", "names": names}}))

    mixed = open_names(["finish.report", "workspace.read", "code.execute"])
    assert mixed["unavailable_tools"] == ["code.execute"]
    assert "outside host task scope" in mixed["diagnostic"]
    # Sections of the delivery contract and tools share one ordered receipt.
    assert mixed["opened_tools"] == ["finish.report", "workspace.read"]
    assert agent.requirements.allowed_tools == ["workspace.read"]
    assert "activity_update" not in native_finish()["properties"]
    assert native_finish()["properties"]["report"] == full["properties"]["report"]
    assert open_names(["finish.report"]) == {"opened_tools": [], "already_available": ["finish.report"]}
    assert open_names(["finish.activity"]) == {"opened_tools": ["finish.activity"]}
    assert native_finish() == full


@pytest.mark.parametrize(
    "required",
    [
        {"variable_read_ids": ["m"]},
        {"measurements": ["m"]},
        {"literature": True},
        {"background_delivery": True},
    ],
)
def test_machine_assessed_delivery_is_available_up_front(required):
    assert TaskRequirements(**required).structured_delivery
    assert not TaskRequirements(allowed_tools=["code.artifact"]).structured_delivery
