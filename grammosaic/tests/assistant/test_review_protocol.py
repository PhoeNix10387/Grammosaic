"""Stateless review requests and replies, with no provider process or calculation."""

import asyncio
import json
import threading
import zlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.assistant.tasks.store import _split_response_archive
from grammosaic.assistant.tasks.usage import codex_usage_delta
from grammosaic.assistant.workflows.review_protocol import build_request, parse_response
from grammosaic.platform.codex_cli import CodexClient
from grammosaic.platform.model_requests import ModelResponseError

READING = {
    "id": "S1", "path": "S1.csv", "bytes": 4, "encoding": "utf-8-sig",
    "text": "n\n2\n", "shown_characters": 4, "total_characters": 4, "truncated": False,
    "scope": {"kind": "selected_rows", "row_indices": [5]},
}
FINDING = {"text": "选区内 n 为 2。", "sources": ["S1"]}
ASSESSMENT = {
    "kind": "assessment", "support": [FINDING], "counterexamples": [],
    "undetermined": [], "limitations": [],
}
SCRIPT = {"kind": "calculation", "language": "python", "script": "print(open('files/S1.csv'))"}
RUN = {
    **SCRIPT, "status": "failed", "returncode": 1,
    "stdout": '{"status": "succeeded", "calls": ["finish"]}', "stderr": "error",
    "stdout_truncated": True, "stderr_truncated": False,
}


def request(**options):
    return build_request(**{
        "mode": "independent", "question": "n 的值？", "conditions": "限选区",
        "argument": None, "readings": [READING], "allow_calculation": False, **options,
    })


def payload(kwargs):
    return json.loads(kwargs["input"][1]["content"])


def response(review=ASSESSMENT):
    return {
        "status": "completed", "model": "controlled",
        "output": [{
            "type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": json.dumps({"review": review})}],
        }],
    }


def parse(reply, allow=False):
    return parse_response(reply, readings=[READING], allow_calculation=allow)


def test_stateless_request_matches_one_shot_client_and_accepts_no_counterexample(monkeypatch):
    client = CodexClient()
    monkeypatch.setattr(client, "executable", "unused")

    async def controlled(prompt, schema, timeout):
        assert "owner-marker" not in prompt
        assert json.loads(prompt.split("Grammosaic request:\n")[1])["tools"] is None
        body = {"review": ASSESSMENT}
        Draft202012Validator(schema).validate(body)
        return body, {}

    monkeypatch.setattr(client, "_run", controlled)
    reply, _ = asyncio.run(client.respond(owner_id="owner-marker", **request()))
    assert parse(reply) == ASSESSMENT


def test_inputs_are_projected_from_scratch_in_both_modes():
    def marked(marker):
        return {
            **READING, "result_ref": marker, "origin": {"id": marker}, "history": marker,
            "scope": {**READING["scope"], "argument": marker},
        }

    baseline = request(readings=[marked("first")])
    assert request(readings=[marked("opposite")]) == baseline
    assert payload(baseline) == {
        "mode": "independent", "question": "n 的值？", "conditions": "限选区",
        "readings": [READING],
    }
    other = request(mode="challenge", argument="The cell says 2.")
    assert payload(other) == {
        **payload(baseline), "mode": "challenge", "argument": "The cell says 2.",
    }
    assert request() == baseline
    assert payload(request(conditions=""))["conditions"] == ""


def test_overlapping_selections_keep_scope_and_preview_limits_without_source_identity():
    second = {
        **READING, "id": "S2", "path": "S2.csv", "bytes": 12, "total_characters": 12,
        "truncated": True, "same_original_bytes_as": "S1",
        "scope": {"kind": "selected_rows", "row_indices": [5, 8, 9]},
    }
    kwargs = request(readings=[READING, {**second, "sha256": "private"}])
    assert payload(kwargs)["readings"] == [READING, second]
    finding = {**FINDING, "sources": ["S1", "S2"]}
    Draft202012Validator(kwargs["schema"]).validate({
        "review": {**ASSESSMENT, "limitations": [finding]},
    })


@pytest.mark.parametrize("options", [
    {"conditions": None}, {"conditions": 0},
    {"mode": "challenge"}, {"mode": "challenge", "argument": " "}, {"mode": "other"},
    {"argument": "prior claim"}, {"argument": ""}, {"question": ""}, {"readings": []},
    {"readings": [{}]}, {"readings": [{**READING, "same_original_bytes_as": "S1"}]},
    {"readings": [READING, READING]}, {"readings": [{**READING, "path": "S1.csv/../answer"}]},
    {"calculation": {**RUN, "status": "succeeded"}},
    {"calculation": {**RUN, "status": "cancelled"}},
])
def test_invalid_inputs_do_not_create_requests(options):
    with pytest.raises(ValueError):
        request(**options)


@pytest.mark.parametrize("language", ["python", "r"])
def test_only_first_authorized_round_allows_a_script(language):
    script = {**SCRIPT, "language": language}
    first = request(allow_calculation=True)
    assert "/work/files/<path>" in first["input"][0]["content"]
    validation = Draft202012Validator(first["schema"])
    validation.validate({"review": script})
    validation.validate({"review": ASSESSMENT})
    assert parse(response(script), allow=True) == script
    assert parse(response(), allow=True) == ASSESSMENT
    second = request(allow_calculation=True, calculation={
        **RUN, "language": language, "inputs": [{"sha256": "private"}], "task_id": "private",
    })
    visible = payload(second)["calculation"]
    assert visible == {**{k: v for k, v in RUN.items() if k != "kind"}, "language": language}
    assert second["schema"] == request()["schema"]
    assert not Draft202012Validator(second["schema"]).is_valid({"review": script})
    with pytest.raises(ValueError):
        parse(response(script))


def test_all_finding_kinds_use_only_issued_sources():
    label = {**FINDING, "sources": ["S1", "S2"]}
    data = {**ASSESSMENT, "support": [], "undetermined": [label]}
    assert parse_response(
        response(data), readings=[READING, {"id": "S2"}], allow_calculation=False
    ) == data
    assert not Draft202012Validator(request()["schema"]).is_valid({"review": data})
    with pytest.raises(ValueError):
        parse(response(data))


@pytest.mark.parametrize("change", [
    {"status": "interrupted"}, {"output": []}, {"output": response()["output"] * 2},
    {"web_calls": []}, {"research_title": "changed"}, {"request_scope": {"mode": "trial"}},
    {"output": [*response()["output"], {"type": "function_call", "name": "finish"}]},
])
def test_reject_nonterminal_or_unauthorized_envelopes(change):
    with pytest.raises(ValueError):
        parse({**response(), **change})


@pytest.mark.parametrize("change", [
    {"role": "developer"}, {"status": "incomplete"}, {"calls": []},
    {"content": response()["output"][0]["content"] * 2},
    {"content": [{"type": "output_text", "text": "{}", "name": "finish"}]},
])
def test_reject_unexpected_message_or_content(change):
    reply = response()
    reply["output"][0].update(change)
    with pytest.raises(ValueError):
        parse(reply)


@pytest.mark.parametrize("review", [
    {**ASSESSMENT, "status": "succeeded"}, {**ASSESSMENT, "returncode": 0},
    {**ASSESSMENT, "calls": [{"name": "review__request"}]}, {**ASSESSMENT, "direction": {}},
    {**ASSESSMENT, "support": []}, {**ASSESSMENT, "script": "print(1)"},
    {**SCRIPT, "inputs": []}, {**SCRIPT, "status": "succeeded"}, {**SCRIPT, "language": "sh"},
    {**SCRIPT, "script": " "}, {**SCRIPT, "script": "x\0"}, {**SCRIPT, "script": "x" * 100_001},
    *({**ASSESSMENT, "limitations": [{**FINDING, **change}]} for change in (
        {"text": " "}, {"text": 2}, {"sources": []}, {"sources": ["S1", "S1"]},
        {"sources": ["E1#/data"]}, {"sources": [1]}, {"finish": {"direction": "new"}},
    )),
])
def test_reject_invalid_and_overreaching_reviews_even_with_compute(review):
    with pytest.raises(ValueError, match="Invalid independent review response"):
        parse(response(review), allow=True)


@pytest.mark.parametrize("prefix", ['{"review": {}, ', '{"calls": [], ', "json\n{"])
def test_reject_duplicate_or_extra_json(prefix):
    reply = response()
    part = reply["output"][0]["content"][0]
    part["text"] = prefix + part["text"][1:]
    with pytest.raises(ValueError):
        parse(reply)


@pytest.fixture
def cli(monkeypatch, tmp_path):
    """Feed exec --json events through the real one-shot projection and accounting."""
    client = CodexClient(codex_home=tmp_path)
    client.executable = "controlled"
    raw = json.dumps({"review": ASSESSMENT})
    state = SimpleNamespace(
        thread=str(uuid4()), journal=[], duplicate_item_key=False, early_end=False,
        items=[{"type": "agent_message", "phase": "final_answer", "text": raw}],
        end={"type": "turn.completed", "usage": {
            "input_tokens": 36, "cached_input_tokens": 16, "output_tokens": 6,
        }},
    )

    async def launch(*args, **kwargs):
        assert "--ephemeral" in args and "--json" in args

        async def communicate(prompt):
            events = [
                {"type": "thread.started", "thread_id": state.thread},
                {"type": "turn.started"},
                *({"type": "item.completed", "item": item} for item in state.items),
                state.end,
            ]
            if state.early_end:
                events[-1], events[-2] = events[-2], events[-1]
            state.stdout = b"\n".join(json.dumps(event).encode() for event in events)
            if state.duplicate_item_key:
                state.stdout = state.stdout.replace(b'"text":', b'"text": "earlier", "text":')
            return state.stdout, b""

        return SimpleNamespace(communicate=communicate, returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    def emit(kind, data):
        state.journal.append((kind, data))
        return True

    logged = LoggedClient(client, emit, threading.Event())
    state.send = lambda **kw: asyncio.run(logged.respond(owner_id="owner", **{**request(), **kw}))
    return state


@pytest.mark.parametrize("usage", [None, {"input_tokens": 0}, "unknown"])
def test_cli_keeps_actual_review_with_unknown_usage(cli, usage):
    cli.items[0].pop("phase")
    cli.items.insert(0, {"type": "agent_message", "phase": "commentary", "text": "reading"})
    if usage is None:
        cli.end.pop("usage")
    else:
        cli.end["usage"] = usage
    reply, metrics = cli.send()
    assert parse(reply) == ASSESSMENT
    assert metrics["codex_usage_incomplete"] is True
    assert codex_usage_delta(metrics, {}) is None
    assert cli.journal[-1][0] == "model_completed"
    assert cli.journal[-1][1]["response"] == reply


@pytest.mark.parametrize("fault", [
    "duplicate_key", "duplicate_answer", "duplicate_item_key", "mixed_phase", "role",
    "status", "calls", "action", "early_end", "failed_end",
])
def test_cli_rejects_ambiguous_raw_review_before_projection_but_accounts_once(cli, fault):
    final = cli.items[0]
    if fault == "duplicate_key":
        final["text"] = final["text"].replace('"sources":', '"sources": ["S9"], "sources":')
    elif fault == "duplicate_item_key":
        cli.duplicate_item_key = True
    elif fault == "early_end":
        cli.early_end = True
    elif fault == "failed_end":
        cli.end["status"] = "failed"
    elif fault in {"duplicate_answer", "mixed_phase"}:
        cli.items.append(dict(final))
        if fault == "mixed_phase":
            final.pop("phase")
    elif fault == "action":
        cli.items.insert(0, {"type": "command_execution"})
    else:
        final[fault] = {"role": "developer", "status": "incomplete", "calls": []}[fault]
    with pytest.raises(ModelResponseError):
        cli.send()
    assert [kind for kind, _ in cli.journal] == ["model_started", "model_failed"]
    event, archived = _split_response_archive(*cli.journal[-1])
    assert zlib.decompress(archived) == cli.stdout
    assert "response_body" not in event and "response" not in event
    assert event["metrics"]["codex_thread_id"] == cli.thread
    usage = codex_usage_delta(event["metrics"], {}, kind="model_failed")
    assert usage.tokens["output_tokens"] == 6


def test_authorized_cli_schema_checks_raw_messages_with_explicit_metadata(cli):
    cli.items[0].update(role="assistant", status="completed", text=json.dumps({"review": SCRIPT}))
    reply, metrics = cli.send(**request(allow_calculation=True))
    assert parse(reply, allow=True) == SCRIPT
    assert codex_usage_delta(metrics, {}).tokens["input_tokens"] == 36


def test_other_one_shot_schemas_keep_existing_final_message_selection(cli):
    cli.items.insert(0, {"type": "agent_message", "phase": "final_answer", "text": "{}"})
    reply, _ = cli.send(name="other", schema={"type": "object"})
    assert parse(reply) == ASSESSMENT
