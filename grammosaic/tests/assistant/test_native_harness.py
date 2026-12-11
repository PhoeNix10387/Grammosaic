"""Regression checks for provider schema and failed-service decision feedback."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from grammosaic.assistant.schema import strict_schema
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.runner import Decision, Report, TaskRequirements
from tests.fixtures.assistant.advice import driver
from tests.fixtures.assistant.native import current_frame, native_parameters, tool_receipts, user_text
from tests.fixtures.assistant.native import response as native_response


def test_strict_fields_preserve_null_and_domain_values():
    source = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "limit": {"type": "integer", "default": 20},
            "target": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None},
        },
    }
    original = deepcopy(source)
    schema = strict_schema(source)
    assert source == original
    check = Draft202012Validator(schema)
    assert check.is_valid({"limit": 20, "target": None})
    assert not check.is_valid({"limit": None, "target": None})
    assert not check.is_valid({"target": None})
    with pytest.raises(ValueError, match="domain-bound"):
        strict_schema({"type": "object", "additionalProperties": {"type": "string"}})


def test_native_functions_are_strict_and_ordinary_reply_is_plain_text():
    functions, final_schema, dispatch = driver().native_surface()
    assert final_schema is None

    def walk(value):
        if isinstance(value, dict):
            assert not {"oneOf", "discriminator", "default"} & value.keys()
            if value.get("type") == "object":
                assert set(value["required"]) == set(value.get("properties", {}))
                assert value["additionalProperties"] is False
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for function in functions:
        assert function["strict"] is True
        walk(function["parameters"])
    assert "finish" in dispatch and "clarify" not in dispatch
    assert "answer" not in dispatch
    # DeepSeek reserves `search` when native web tools are enabled.
    assert "search" not in dispatch
    assert dispatch["search_variables"] == {"kind": "search"}
    assert any(function["name"] == "search_variables" for function in functions)
    reply = native_response({"step": {"kind": "answer", "text": "Saved variables confirmed."}})
    assert reply["output"][0]["content"] == [
        {"type": "output_text", "text": "Saved variables confirmed."}
    ]


@pytest.mark.parametrize("preloaded", [True, False])
def test_skill_materials_keep_identity_and_full_knowledge_without_replacing_system(preloaded):
    d = driver()
    d.ctx.results.clear()
    d.requirements.allowed_tools = ["research.context"]
    if preloaded:
        d.activate("analysis", "binary-results")
    requests = []

    async def respond(**kwargs):
        requests.append(kwargs)
        if not preloaded and len(requests) == 1:
            assert json.loads(kwargs["input"][1]["content"])["active_skills"] == []
            return native_response(
                {"step": {"kind": "skill", "name": "analysis", "part": "binary-results"}}
            ), {}
        return native_response({"step": {"kind": "answer", "text": "Requested explanation."}}), {}

    result = asyncio.run(
        d.run(
            SimpleNamespace(respond=respond),
            {"current_request": {"source": "actual_user_message", "text": "Explain this choice"}},
        )
    )
    assert result["text"] == "Requested explanation."
    messages = requests[-1]["input"]
    material = d.active_skills[0]
    assert messages[0] == requests[0]["input"][0]
    assert material["content"] not in messages[0]["content"]
    assert material["method_references"]
    assert all(ref["url"] and ref["citation"] for ref in material["method_references"])
    assert current_frame(messages)["active_skills"] == [
        {key: material[key] for key in ("id", "part", "content", "method_references")}
    ]
    assert user_text(messages) == "Explain this choice"
    assert d.requirements.allowed_tools == ["research.context"]
    assert "workspace.plan.save" not in d.requirements.allowed_tools
    if not preloaded:
        [feedback] = tool_receipts(messages)
        assert feedback["part"] == "binary-results"


@pytest.mark.parametrize("code", ["internal_error", "cancelled", "stale_version"])
@pytest.mark.parametrize("during_search", [True, False])
def test_service_errors_do_not_request_model_parameter_repair(monkeypatch, code, during_search):
    d = driver()
    d.ctx.results.clear()
    calls = []

    def fail(*args, **kwargs):
        raise ToolFailure(code, "Saved service failure")

    def search(*args, **kwargs):
        fail()

    monkeypatch.setattr("grammosaic.assistant.variables.batch.recall_candidates", search)
    if not during_search:
        monkeypatch.setattr(d, "apply", fail)

    async def respond(**kwargs):
        calls.append(kwargs)
        step = (
            {
                "kind": "search",
                "question": "Rewritten question",
                "queries": [
                    {
                        "concept": "plural",
                        "natural_language": "plural marking",
                        "keywords": "plural",
                    }
                ],
            }
            if during_search
            else {"kind": "answer", "text": "Unused"}
        )
        return native_response({"step": step}), {}

    with pytest.raises(ToolFailure) as error:
        asyncio.run(
            d.run(
                SimpleNamespace(respond=respond),
                {
                    "current_request": {
                        "text": "Original question",
                        "source": "actual_user_message",
                    },
                    "research_state": {"question": "Saved research question"},
                },
            )
        )
    assert error.value.code == code
    assert len(calls) == 1
    assert not any("feedback" in record for record in d.records)


def test_screening_keeps_original_question_and_clarification_separate(monkeypatch):
    d = driver()
    d.ctx.results.clear()
    frame = {
        "current_request": {"text": "Only nouns.", "source": "actual_user_message"},
        "research_state": {"question": "Plural expression and subsistence?"},
    }
    history = [
        {
            "kind": "message",
            "event_id": 1,
            "source": "initial_question",
            "text": "Plural expression?",
        },
        {
            "kind": "result",
            "event_id": 2,
            "source": "assistant",
            "status": "needs_clarification",
            "text": "Which word class?",
            "candidates": ["Do not copy full card history"],
        },
        {"kind": "tool_completed", "data": "Large tool result"},
    ]
    before = deepcopy((frame, history))
    received = {}

    def recall(*args, **kwargs):
        received["retrieval_question"] = args[2]
        return {"batch": "discovery-1", "candidates": []}

    monkeypatch.setattr("grammosaic.assistant.variables.batch.recall_candidates", recall)
    calls = []

    class Client:
        async def respond(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return native_response(
                    {
                        "step": {
                            "kind": "search",
                            "question": "Nominal number categories",
                            "queries": [
                                {
                                    "concept": "Number",
                                    "natural_language": "noun number",
                                    "keywords": "plural",
                                }
                            ],
                        }
                    }
                ), {}
            return native_response({"step": {"kind": "answer", "text": "Read complete"}}), {}

    asyncio.run(d.run(Client(), frame, history=history))
    second = calls[1]["input"]
    assert {"role": "user", "content": "Only nouns."} in second
    host = json.loads(second[1]["content"])
    assert host["recent_conversation"] == history
    assert not any(message.get("role") == "assistant" for message in second)
    assert received["retrieval_question"] == "Nominal number categories"
    assert json.loads(second[-1]["output"])["batch"] == "discovery-1"
    assert {key: frame[key] for key in before[0]} == before[0]
    assert history == before[1]


def test_tool_service_failure_returns_original_feedback(monkeypatch):
    d = driver()
    feedback = {
        "status": "error",
        "tool": "research.context",
        "result_ref": None,
        "data": None,
        "error": {
            "code": "service_unavailable",
            "message": "Source unavailable",
            "user_message": "Source unavailable",
        },
    }
    result = SimpleNamespace(
        error=SimpleNamespace(code="service_unavailable", user_message="Source unavailable"),
        model_dump=lambda: feedback,
    )
    monkeypatch.setattr(d.tools, "call", lambda *args: result)
    decision = Decision.model_validate(
        {"step": {"kind": "tool", "name": "research.context", "arguments": {}}}
    )
    assert d.apply(decision)["error"] == feedback["error"]


def test_unknown_native_tool_feedback_skips_later_calls_and_can_correct():
    d = driver()
    d.ctx.results.clear()
    calls = []

    async def respond(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return {
                "output": [
                    {
                        "type": "function_call",
                        "name": "skill__invented-name",
                        "arguments": "{}",
                        "call_id": "unknown",
                    },
                    {
                        "type": "function_call",
                        "name": "research__context",
                        "arguments": "{}",
                        "call_id": "later",
                    },
                ]
            }, {}
        outputs = [
            json.loads(v["output"])
            for v in kwargs["input"]
            if v.get("type") == "function_call_output"
        ]
        assert outputs[-2]["status"] == "unknown_tool"
        assert "skill__invented-name" in outputs[-2]["diagnostic"]
        assert outputs[-1]["status"] == "not_executed"
        return native_response(
            {"step": {"kind": "answer", "text": "Unavailable call corrected."}}
        ), {}

    result = asyncio.run(d.run(SimpleNamespace(respond=respond), {}))
    assert result["text"] == "Unavailable call corrected."
    assert len(calls) == 2


def test_distinct_parameter_failures_each_reach_model_before_correction(monkeypatch):
    d = driver()
    d.ctx.results.clear()
    tries = []

    def apply(decision):
        if decision.step.kind == "answer":
            return {"status": "answered", "text": decision.step.text}
        tries.append(decision.step.name)
        raise ValueError("Different missing choice: " + decision.step.name)

    monkeypatch.setattr(d, "apply", apply)
    saved = [
        native_response({"step": {"kind": "tool", "name": "research.context", "arguments": {}}}),
        native_response({"step": {"kind": "tool", "name": "analysis.result", "arguments": {}}}),
        native_response({"step": {"kind": "answer", "text": "Both missing choices reported."}}),
    ]
    result = asyncio.run(d.run(SimpleNamespace(), {}, saved=saved))
    assert result["text"] == "Both missing choices reported."
    assert len([r for r in d.records if "feedback" in r]) == 2


def test_composite_tool_service_failure_is_original_error_feedback(monkeypatch):
    d = driver()
    d.ctx.results.clear()
    original_apply = d.apply

    def apply(decision):
        if decision.step.kind == "tool":
            raise ToolFailure("service_unavailable", "Original card store unavailable")
        return original_apply(decision)

    monkeypatch.setattr(d, "apply", apply)
    calls = []

    async def respond(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return native_response(
                {"step": {"kind": "tool", "name": "research.context", "arguments": {}}}
            ), {}
        output = json.loads(kwargs["input"][-1]["output"])
        assert output["status"] == "error"
        assert output["error"] == {
            "code": "service_unavailable",
            "message": "Original card store unavailable",
        }
        return native_response(
            {"step": {"kind": "answer", "text": "Source unavailable; no result invented."}}
        ), {}

    result = asyncio.run(d.run(SimpleNamespace(respond=respond), {}))
    assert result["text"] == "Source unavailable; no result invented."


@pytest.mark.parametrize("identities", [[None], ["same", "same"]])
def test_unpairable_native_calls_remain_fatal(identities):
    from grammosaic.platform.deepseek import DeepSeekResponseError

    d = driver()
    d.ctx.results.clear()
    response = {
        "output": [
            {
                "type": "function_call",
                "name": "research__context",
                "arguments": "{}",
                "call_id": identity,
            }
            for identity in identities
        ]
    }
    with pytest.raises(DeepSeekResponseError) as error:
        asyncio.run(d.run(SimpleNamespace(), {}, saved=[response]))
    assert error.value.code == "provider_schema_violation"


@pytest.mark.parametrize("tool", ["analysis.result", "analysis.plan"])
def test_local_analysis_read_keeps_plain_answer_and_optional_formal_delivery(tool):
    d = driver()
    d.ctx.results.clear()
    identity = "read-object"
    value = {"plan": {"id": identity}} if tool == "analysis.plan" else {"facts": []}
    d.ctx.results["result:read"] = {
        "status": "ok",
        "result_ref": "result:read",
        "tool": tool,
        "input": {"plan_id" if tool == "analysis.plan" else "result_id": identity},
        "data": {"value": value},
    }
    before = d.requirements.model_dump()
    d.observed()
    assert d.requirements.model_dump() == before
    schema = native_parameters(d, "finish")["properties"]["report"]["anyOf"][0]["properties"]
    field = "plan_reviews" if tool == "analysis.plan" else "result_interpretations"
    assert field in schema
    assert schema[field].get("minItems", 0) == 0
    if tool == "analysis.plan":
        d.complete(
            Report(
                plan_reviews=[
                    {
                        "plan_ref": "result:read",
                        "claims": [
                            {
                                "text": "The saved plan is the read object",
                                "basis": "program_fact",
                                "evidence_refs": ["result:read"],
                                "qualification": "Saved synthetic plan",
                            }
                        ],
                        "unresolved": [],
                    }
                ]
            )
        )
        assert d.delivery.status == "complete"
    result = asyncio.run(
        d.run(
            SimpleNamespace(),
            {"current_request": {"source": "actual_user_message", "text": "Explain this point"}},
            saved=[native_response({"step": {"kind": "answer", "text": "The requested point."}})],
        )
    )
    assert result["text"] == "The requested point."
    assert d.requirements.model_dump() == before


@pytest.mark.parametrize(
    "requirements",
    [
        {"result_ids": ["required-result"]},
        {"plan_ids": ["required-plan"]},
        {"input_bindings": [{"input_job_id": "original-job", "input_id": "original-input"}]},
        {"variable_read_ids": ["variable"]},
        {"proposals": True},
        {"measurements": ["variable"]},
        {"literature": True},
    ],
)
def test_plain_answer_cannot_bypass_explicit_delivery_requirements(requirements):
    d = driver()
    d.requirements = TaskRequirements(**requirements)
    result = d.apply(Decision.model_validate({"step": {"kind": "answer", "text": "Done"}}))
    assert result["delivery"]["status"] == "partial"
    assert result["disposition"] == "answer"


def test_background_marker_alone_does_not_require_a_formal_report():
    d = driver()
    d.ctx.results.clear()
    d.requirements = TaskRequirements(background_delivery=True)
    result = d.apply(
        Decision.model_validate({"step": {"kind": "answer", "text": "Prepared overview"}})
    )
    assert result["text"] == "Prepared overview"


def test_reloading_skill_reuses_content_and_permissions():
    d = driver()
    d.activate("analysis", "binary-results")
    materials = list(d.active_skills)
    allowed = list(d.requirements.allowed_tools)
    receipt = d.activate("analysis", "binary-results")
    assert receipt["already_loaded"] is True
    assert d.active_skills == materials
    assert d.requirements.allowed_tools == allowed


def test_write_index_keeps_readback_and_failed_arguments():
    from grammosaic.app.evidence.references import resolve

    d = driver()
    d.ctx.results.clear()
    value = {
        "tool": "workspace.plan.save",
        "status": "ok",
        "result_ref": "result:write",
        "input": {"title": "A", "definition": {"actual": "settings"}},
        "data": {},
    }
    d.ctx.results[value["result_ref"]] = value
    entry = d.evidence_index()[0]
    assert "input" not in entry
    assert resolve(d.ctx.results, entry["input_read"]) == value["input"]
    value["status"] = "error"
    assert d.evidence_index()[0]["input"] == value["input"]


def test_reasoning_with_blank_public_message_is_retryable():
    from grammosaic.platform.deepseek import DeepSeekResponseError

    response = {"output": [
        {"type": "reasoning", "content": [{"type": "output_text", "text": "internal"}]},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": " "}]},
    ]}
    with pytest.raises(DeepSeekResponseError) as error:
        asyncio.run(driver().run(SimpleNamespace(), {}, saved=[response]))
    assert error.value.code == "provider_empty_response"


def test_native_schema_preserves_domain_names_and_labels():
    source = {"type": "object", "additionalProperties": False, "properties": {
        "title": {"type": "string", "title": "Title"},
        "default": {"type": "string", "title": "Reference population"},
        "oneOf": {"type": "integer"},
        "metadata": {"const": {"default": True, "title": "A"}},
    }}
    schema = strict_schema(source)
    assert schema["required"] == list(source["properties"])
    assert schema["properties"]["title"] == {"type": "string"}
    assert schema["properties"]["default"]["title"] == "Reference population"
    assert schema["properties"]["metadata"] == source["properties"]["metadata"]
