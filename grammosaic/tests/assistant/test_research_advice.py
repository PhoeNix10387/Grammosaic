"""General task discovery and questions reuse authoritative host contracts."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tools.handlers.actions import AskInput
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.capabilities import (
    discoverable_tools,
)
from grammosaic.assistant.workflows.runner import (
    Decision,
    Report,
)
from grammosaic.research.claims import Claim
from tests.fixtures.assistant.advice import context, driver, tools
from tests.fixtures.assistant.native import native_parameters


def question():
    return AskInput(
        operation_id="next-measurement",
        question="What should we investigate next?",
        evidence_refs=["result:original#/data/value/input/sample"],
        options=[
            dict(
                id="compare",
                label="Compare another measurement",
                reason="Construct equivalence remains unresolved",
                gaps=["Other definition unread"],
                consequence="Read definitions; original result remains bound",
                action="read",
            )
        ],
    )


def test_skill_definitions_stay_stable_after_available_parts_are_loaded():
    d = driver()
    before = d.native_surface()[0]
    for skill in d.skills.catalogue():
        for part in d.skills.parts(skill["id"]):
            d.skills.load(skill["id"], part)
    functions, _, _ = d.native_surface()
    assert functions == before


def test_question_schema_exposes_publisher_evidence_and_options():
    d = driver()
    d.requirements.allowed_tools.append("research.ask")
    schema = native_parameters(d, "research.ask")
    assert {"options", "evidence_refs", "gaps", "blocking", "targets"} <= set(schema["required"])


def test_reading_choice_uses_shared_empty_target_default():
    from grammosaic.assistant.tools.handlers.actions import AskInput

    args = AskInput.model_validate(
        {
            "operation_id": "ask-read",
            "question": "Read the original definition?",
            "options": [
                {
                    "id": "read",
                    "label": "Read",
                    "action": "read",
                    "reason": "The coding has not been read.",
                    "gaps": ["Original coding unread"],
                    "consequence": "Read only; no fitting.",
                }
            ],
        },
        strict=True,
    )
    assert all(value is None for value in args.options[0].target.model_dump().values())
    assert args.options[0].action == "read"


def test_discovery_exposes_owned_readers_without_selecting_a_global_target():
    t = tools()
    available = discoverable_tools(t.tools, actions=True)
    permitted = available
    assert {"research.actions", "analysis.job", "analysis.input", "analysis.result"} <= permitted
    assert set(t.tools["analysis.input"].input.model_fields) == {"input_job_id"}
    assert set(t.tools["analysis.result"].input.model_fields) == {"result_id", "reading", "variable_id"}


def test_advice_requires_basis_and_unique_identities():
    q = question()
    value = q.model_dump()
    value["options"][0]["gaps"] = []
    with pytest.raises(ValidationError, match="evidence"):
        AskInput.model_validate(value)
    from grammosaic.app.research.action_contracts import ActionContext, PublishQuestion

    with pytest.raises(ValidationError, match="Duplicate"):
        PublishQuestion(
            **{**q.model_dump(), "options": [q.options[0], q.options[0]]},
            context=ActionContext(task_id="task", generation=1),
        )


def test_new_skill_hash_loads_all_parts():
    registry = SkillRegistry()
    entry = registry.load("analysis")
    assert entry["version"] == next(
        skill["version"] for skill in registry.manifest["skills"] if skill["id"] == "analysis"
    )
    registry.load("analysis", "binary-results")
    assert "tools" not in registry.load("analysis", "binary-design")
    for part in registry.parts("analysis"):
        assert registry.load("analysis", part)["part"] == part


def test_memory_refresh_remains_offered_and_earlier_snapshot_stays_addressable():
    d = driver()
    d.requirements.allowed_tools.append("research.memory")

    def offered():
        return {function["name"] for function in d.native_surface()[0]}

    assert "research__memory" in offered()
    d.ctx.results["result:memory"] = {
        "tool": "research.memory",
        "status": "ok",
        "result_ref": "result:memory",
        "data": {"value": {"entries": [{"text": "Complete original definition"}]}},
    }
    d.handles.register(d.ctx.results["result:memory"])
    assert "research__memory" in offered()
    assert "evidence.result" in d.requirements.discoverable_tools
    assert "result:memory" in d.handles.references


def test_owned_specification_proposal_completes_delivery_without_adoption():
    d = driver()
    d.requirements.proposals = True
    d.ctx.results["result:proposal"] = {
        "status": "ok",
        "tool": "workspace.plan.save",
        "result_ref": "result:proposal",
        "data": {"value": {"id": "actual-saved-candidate"}},
    }
    report = Report(text="Candidate saved; no analysis started", proposals=["result:proposal"])
    d.complete(report)
    assert d.delivery.status == "complete" and report.fit_executed is False
    d.ctx.results["result:proposal"]["tool"] = "analysis.plan"
    with pytest.raises(ValueError, match="committed proposal"):
        d.complete(report)


def test_card_read_cited_only_in_an_option_fulfills_delivery():
    d = driver()
    d.requirements.allowed_tools.append("research.ask")
    d.requirements.variable_read_ids = ["grambank:GB059"]
    d.ctx.results["result:card"] = {
        "status": "ok",
        "tool": "variables.read",
        "result_ref": "result:card",
        "data": {"items": [{"measurement": {"id": "grambank:GB059"}, "card": {}}]},
    }
    q = question()
    q.evidence_refs = []
    q.options[0].evidence_refs = ["result:card"]
    q.options[0].gaps = []
    d.ctx.results["result:question"] = {
        "status": "ok",
        "tool": "research.ask",
        "data": {"value": {**q.model_dump(), "origin": {"task_id": "task", "generation": 1}}},
    }
    d.tools.service.actions = SimpleNamespace(
        pending_questions=lambda *args, **kwargs: [
            SimpleNamespace(
                model_dump=lambda **_: d.ctx.results["result:question"]["data"]["value"]
            )
        ]
    )
    d.complete(Report(text="Original coding remains an open research choice."))
    assert d.delivery.status == "complete"
    assert any(
        item.id == "variable-read:grambank:GB059" and item.state == "fulfilled"
        for item in d.delivery.items
    )


def test_direct_definition_delivery_requires_read_and_citation_without_assessment():
    d = driver()
    d.requirements.variable_read_ids = ["grambank:GB059"]
    d.ctx.results["result:card"] = {
        "status": "ok",
        "tool": "variables.read",
        "result_ref": "result:card",
        "data": {"items": [{"measurement": {"id": "grambank:GB059"}, "card": {}}]},
    }
    report = Report(
        text="Original definition read",
        claims=[
            Claim(
                text="The source definition is available",
                basis="source",
                evidence_refs=["result:card"],
                qualification="Definition location, not construct validation",
            )
        ],
    )
    d.complete(report)
    assert d.delivery.status == "complete" and report.measurements == []
    d.complete(Report(text="Original definition read"))
    assert d.delivery.status == "partial"
    d.ctx.results.clear()
    d.complete(report)
    assert d.delivery.status == "partial"


def test_research_schema_excludes_conversation_answer_and_unnecessary_confirmation():
    d = driver()
    schema = native_parameters(d, "finish")
    assert "answer" in schema["properties"]["disposition"]["enum"]
    assert "clarify" not in {function["name"] for function in d.native_surface()[0]}
    with pytest.raises(ValidationError):
        d.apply(
            Decision(step={"kind": "clarify", "question": "May I read?", "reason": "Confirmation"})
        )


def test_loaded_skill_parts_remain_stable_and_repeated_reload_is_idempotent():
    d = driver()
    step = Decision(step={"kind": "skill", "name": "analysis", "part": "entry"})
    d.apply(step)
    schema = native_parameters(d, "skill__analysis")
    assert "entry" in schema["properties"]["part"]["enum"]
    assert d.apply(step)["already_loaded"] is True


def test_native_skill_discovery_exposes_each_part_purpose_without_loading_it():
    d = driver()
    schema = native_parameters(d, "skill__materials")
    assert schema["required"] == ["part"]
    assert d.native_surface()[2]["skill__materials"]["name"] == "materials"
    offered = schema["properties"]["part"]
    catalogue = next(item for item in d.skills.catalogue() if item["id"] == "materials")
    assert "discovery" in offered["enum"]
    assert catalogue["part_summaries"]["discovery"] in offered["description"]
    functions, _, _ = d.native_surface()
    native = next(item for item in functions if item["name"] == "skill__materials")
    assert native["description"] == catalogue["summary"]
    assert d.active_skills == []
    loaded = d.activate("materials", "discovery")
    assert loaded["part"] == "discovery"
    assert d.active_skills[0]["content"] == d.skills.load("materials", "discovery")["content"]


def test_only_issued_locations_are_candidates_without_resolving_sources():
    from grammosaic.assistant.tools.handlers.analysis import issued_locations

    location = {"input_id": "fixed", "result_id": None, "artifact": "codebooks", "pointer": "/X"}
    results = {
        "result:source": {
            "tool": "analysis.measurement",
            "status": "ok",
            "data": {"value": {"source": location}},
        }
    }
    assert issued_locations(results) == [location]
    results["result:source"]["status"] = "error"
    assert issued_locations(results) == []


def test_invented_locator_does_not_reach_the_owned_reader_or_become_stale():
    from grammosaic.assistant.tools.handlers.analysis import AnalysisTools, LocationInput

    calls = []

    class Tools(AnalysisTools):
        service = SimpleNamespace(
            relationships=SimpleNamespace(
                location=lambda *args, **kwargs: calls.append(args) or {"read_only": True},
                owned_input_reference=lambda *args: {"input_id": "fixed"},
            )
        )

    ctx = context()
    location = {"input_id": "fixed", "result_id": None, "artifact": "codebooks", "pointer": "/X"}
    ctx.results["result:source"] = {
        "tool": "analysis.measurement",
        "status": "ok",
        "data": {"value": {"source": location}},
    }
    tool = Tools()
    with pytest.raises(ToolFailure, match="invalid_reference"):
        tool.analysis_location(
            ctx,
            LocationInput(input_job_id="job", location={**location, "pointer": "/"}),
        )
    assert not calls
    assert tool.analysis_location(ctx, LocationInput(input_job_id="job", location=location))[
        "value"
    ]["read_only"]
    assert len(calls) == 1


def test_saved_empty_support_ids_remain_invalid_native_arguments():
    from grammosaic.assistant.tools.handlers.frozen_reviews import SupportInput

    fixture = json.loads(
        (
            Path(__file__).parents[1] / "fixtures/assistant/live_invalid_support_arguments.json"
        ).read_text()
    )
    arguments = json.loads(fixture["raw"])["step"]["arguments"]
    with pytest.raises(ValidationError):
        SupportInput.model_validate(arguments, strict=True)


def test_execution_choice_requires_explicit_workspace_object_and_version():
    from grammosaic.app.research.action_contracts import ActionTarget
    from grammosaic.assistant.workflows.advice import native_choice_schema

    definition = AskInput.model_json_schema()["$defs"]["ResearchChoiceOption"]
    schema = native_choice_schema(definition, ActionTarget.model_json_schema())
    actions = {v["properties"]["action"]["const"] for v in schema["anyOf"]}
    assert actions == {"read", "defer", "execute", "adopt_proposal"}
    valid = {
        "operation_id": "next-choice",
        "question": "Next?",
        "options": [
            {
                "id": "run",
                "label": "Run A",
                "reason": "Design saved",
                "consequence": "Start the chosen plan",
                "action": "execute",
                "target": {"workspace_plan_id": "A", "workspace_plan_version": 2},
                "gaps": ["Read actual support"],
            }
        ],
    }
    question = AskInput.model_validate(valid)
    assert question.options[0].target.workspace_plan_id == "A"
    for target in ({}, {"workspace_plan_id": "A"}, {"plan_id": "old-global-target", "revision": 1}):
        invalid = deepcopy(valid)
        invalid["options"][0]["target"] = target
        with pytest.raises(ValidationError):
            AskInput.model_validate(invalid)


@pytest.mark.parametrize("blocking", [True, False])
def test_current_questions_control_waiting_not_historical_receipts(blocking):
    d = driver()
    stale = {
        "question": "Old question",
        "blocking": True,
        "origin": {"task_id": "task", "generation": 1},
    }
    d.ctx.results["result:question"] = {
        "tool": "research.ask",
        "status": "ok",
        "data": {"value": stale},
    }
    current = [
        {
            "question": "Which construct?",
            "blocking": blocking,
            "options": [],
            "evidence_refs": [],
            "gaps": ["Expert concept needed"],
            "origin": {"task_id": "task", "generation": 1},
        }
    ]
    d.tools.service.actions = SimpleNamespace(
        pending_questions=lambda *args, **kwargs: [
            SimpleNamespace(model_dump=lambda item=item, **_: item) for item in current
        ]
    )
    result = d.apply(Decision(step={"kind": "answer", "text": "Independent work completed."}))
    assert result["text"] == "Independent work completed."
    assert result["status"] == "answered"
    step = Decision(
        step={"kind": "finish", "disposition": "wait_researcher", "text": "Need expert judgment."}
    )
    if blocking:
        waiting = d.apply(step)
        assert waiting["status"] == "needs_clarification"
        assert waiting["question"] == "Which construct?"
    else:
        with pytest.raises(ValueError, match="blocking question"):
            d.apply(step)
    current.clear()
    result = d.apply(Decision(step={"kind": "answer", "text": "Answered after the actual reply."}))
    assert result["status"] == "answered"
