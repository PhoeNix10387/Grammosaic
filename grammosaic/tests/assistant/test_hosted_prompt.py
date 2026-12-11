import asyncio
import json

from types import SimpleNamespace

from grammosaic.assistant.skills.registry import SkillRegistry

from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt, hosted_conversation
from grammosaic.platform.deepseek import DeepSeekResponseError


def render(prompt, state, question="First question"):
    return prompt.render(dict(state), "guidance", question, None)


def test_new_receipts_only_and_reopening_after_tools_and_stage_transition():
    handles = EvidenceHandles()
    prompt = HostedPrompt({}, [], None, {}, handles)
    frame = {"current_work": {"job": "pending"}, "measurement": "Original definition"}
    start = render(prompt, frame)
    assert [item["role"] for item in start] == ["system", "developer", "user"]
    calls = [{"type": "function_call", "name": "read", "call_id": f"call-{n}",
              "arguments": json.dumps({"row": n})} for n in range(2)]
    prompt.extend(calls)
    for n in (1, 0):
        prompt.append_output(f"call-{n}", {"status": "ok", "value": f"original-row-{n}"})
    frame["current_work"] = {"job": "ready"}
    step = render(prompt, frame)
    assert [msg.get("call_position") for msg in step if msg.get("call_id")] == [2, 1]
    assert all(msg.get("type") != "function_call" for msg in step)
    assert "First question" not in str(step) and "Original definition" not in str(step)
    assert "ready" in step[0]["content"]
    prompt.extend([{"type": "function_call", "name": "finish", "call_id": "done", "arguments": "{}"}])
    prompt.append_output("done", {"disposition": "continue"})
    prompt.handoff(0, [], "task1", 1)
    latest = render(prompt, {**frame, **prompt.frame})
    assert "original-row" not in str(latest) and "continue" in str(latest)
    resumed = HostedPrompt({}, [], None, prompt.state, handles)
    assert render(resumed, {**frame, **prompt.frame}, "Why?") == [{"role": "user", "content": "Why?"}]


def test_corrected_state_transmits_changed_records_removals_and_order():
    prompt = HostedPrompt({}, [], None, {}, EvidenceHandles())
    def make(*records):
        return {"research_memory": {"entries": [{"id": k, "text": v} for k, v in records]}}
    render(prompt, make(("a", "unrelated"), ("b", "former judgment"), ("c", "withdrawn")))
    changed = render(prompt, make(("b", "expert correction"), ("a", "unrelated")))
    delta, = json.loads(changed[0]["content"])["research_state_changes"]
    assert delta["upsert"] == [{"id": "b", "text": "expert correction"}]
    assert delta["order"] == [["b"], ["a"]] and delta["remove_keys"] == [["c"]]
    assert "unrelated" not in str(changed) and "former judgment" not in str(changed)
    assert "expert correction" not in str(prompt.state)
    assert render(prompt, make(("b", "expert correction"), ("a", "unrelated"))) == []


def test_evidence_addresses_retain_meaning_across_new_tasks():
    handles = EvidenceHandles()
    evidence = lambda ref: {"result_ref": ref, "status": "ok", "data": {}, "tool": "analysis.result"}
    handles.register(evidence("result:first"))
    snapshot = handles.thread_addresses()
    new_handles = EvidenceHandles()
    new_handles.restore_addresses(snapshot)
    new_handles.register(evidence("result:second"))
    assert new_handles.decode("E1#/data") == "result:first#/data"
    assert new_handles.decode("E2") == "result:second"
    assert "E2" not in snapshot["locations"]
    prompt = HostedPrompt({}, [], None, {}, new_handles)
    assert prompt.select_readings(["E1#/data", "unissued"]) == ["unissued"]


def test_scoped_expert_revision_reaches_a_followup_without_reselecting_the_object():
    handles = EvidenceHandles()
    def state(version, text):
        return {"research_state": {"requirements": [
            {"id": "rule", "version": version, "text": text, "targets": [{"id": "original chart"}]},
        ]}}
    first = HostedPrompt(state(1, "first interpretation"), [], None, {}, handles)
    render(first, state(1, "first interpretation"))
    revised = HostedPrompt(state(2, "corrected interpretation"), [], None, first.state, handles)
    receipt = render(revised, {"research_state": {"requirements": []}}, "And now?")
    update, = json.loads(receipt[0]["content"])["research_state_changes"]
    assert update["upsert"] == state(2, "corrected interpretation")["research_state"]["requirements"]
    assert receipt[-1] == {"role": "user", "content": "And now?"}


def test_missing_thread_restores_current_work_without_resubmitting_a_finished_operation():
    requests = []
    writes = []

    class Client:
        async def respond(self, **request):
            requests.append(request["input"])
            if len(requests) == 2:
                raise DeepSeekResponseError("lost thread", code="conversation_not_found")
            return {}, {}

    async def drive():
        factory = hosted_conversation({}, writes.append, EvidenceHandles(),
                                      restart_thread=lambda: True, read_branch=lambda: [])
        async with factory(Client(), SimpleNamespace(owner="alice"), frame={
            "current_request": {"text": "Revise my original script"},
            "completed_work": {"saved_work": ["run:previous"]},
        }, history=[], skills=SkillRegistry(), thinking="low", saved=None, check_active=lambda: None) as turn:
            def messages():
                return turn.surface.messages("Use the saved inputs", [], [])
            await turn.respond(messages(), [], None)
            turn.surface.extend([{"type": "function_call", "name": "code.execute",
                                  "call_id": "c1", "arguments": "{}"}])
            turn.surface.append_output("c1", {"result_ref": "run:revised", "status": "ok"})
            await turn.respond(messages(), [], None)

    asyncio.run(drive())
    assert len(requests) == 3 and len(writes) == 2
    assert len(requests[1]) == 1 and requests[1][0]["type"] == "function_call_output"
    rebuilt = requests[2]
    assert sum(m.get("role") == "user" and m["content"] == "Revise my original script" for m in rebuilt) == 1
    assert "run:previous" in str(rebuilt)
    assert not any("type" in message for message in rebuilt)
    assert json.loads(rebuilt[-1]["content"])["completed_operations"] == [
        {"operation": "code.execute", "outcome": {"result_ref": "run:revised", "status": "ok"}}]
