import asyncio
import json
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.platform.codex_cli import CodexClient, ContinuousCodexClient, _read_turn
from grammosaic.platform.model_requests import ModelResponseError


def wire(thread, text, *items):
    events = [
        {"type": "thread.started", "thread_id": thread},
        *({"type": "item.completed", "item": {"type": kind}} for kind in items),
        {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
        {"type": "turn.completed", "usage": {"input_tokens": 53}},
    ]
    return b"\n".join(json.dumps(event).encode() for event in events)


@pytest.mark.parametrize("continuous", [False, True])
def test_stable_step_schema_preserves_changed_intent_during_work(monkeypatch, continuous):
    client = ContinuousCodexClient() if continuous else CodexClient()
    client.executable = "codex"
    schemas = []
    scope = {"mode": "read", "target": "两组比例", "products": [], "forbid": ["compute"]}
    expanded = {"mode": "delegate", "target": "新分析", "products": ["report"], "forbid": []}
    thread = str(uuid4())
    if continuous:
        class Binding:
            prompt_state = {}
            tool_catalog = None

            def claim(self):
                return None

            def save(self, identifier, **kwargs):
                assert identifier == thread

        client.bind_research_thread(Binding())

    async def reply(prompt, schema, timeout):
        schemas.append(json.dumps(schema))
        return {"text": "", "calls": [{"name": "read", "arguments": "{}"}],
                "request_scope": scope if len(schemas) == 1 else expanded,
                "work_intent": "检查分母。" if len(schemas) == 2 else "给出两组的比例。"}, {
                    "codex_thread_id": thread
                }

    monkeypatch.setattr(client, "_run", reply)
    request = {"owner_id": "a", "input": [], "tools": [{"type": "function", "name": "read"}]}
    opening, _ = asyncio.run(client.respond(**request, name="research_opening", draft_title=True))
    later, _ = asyncio.run(client.respond(**request, name="research_step"))
    followup, _ = asyncio.run(client.respond(**request, name="research_opening"))
    assert len(schemas) == 3 and len(set(schemas)) == 1
    schema = json.loads(schemas[0])
    assert "work_intent" in schema["required"]
    assert "null" in schema["properties"]["work_intent"]["type"]
    assert "request_scope" in schema["required"]
    scope_schema, unused = schema["properties"]["request_scope"]["anyOf"]
    assert set(scope_schema["required"]) == set(scope)
    assert unused == {"type": "null"}
    assert opening["request_scope"] == scope
    assert "request_scope" not in later
    assert followup["request_scope"] == expanded
    assert opening["work_intent"] == "给出两组的比例。"
    assert later["work_intent"] == "检查分母。"
    assert followup["work_intent"] == opening["work_intent"]
    assert [item["type"] for item in opening["output"]] == ["function_call"]


@pytest.mark.parametrize("native", [False, True])
def test_only_the_requested_opening_drafts_a_title_with_its_action(monkeypatch, native):
    from types import SimpleNamespace

    client = ContinuousCodexClient()
    client.executable = "unused"
    client.bind_research_thread(SimpleNamespace(
        claim=lambda: "r", save=lambda *a, **kw: None, prompt_state={}, tool_catalog={},
    ))
    action = {"name": "finish" if native else "read", "arguments": '{"id": 1}'}
    scope = {"mode": "read", "target": "原表", "products": [], "forbid": ["edit"]}
    tools = [{"type": "function", "name": action["name"]}]
    sent = []

    async def reply(prompt, schema, timeout, **options):
        sent.append((prompt, schema))
        body = {"text": "", "calls": [action], "research_title": "  亲属称谓的地域分布  "}
        body["request_scope"] = scope
        if not native:
            body["work_intent"] = "我会核对原表。"
        return body, {"codex_thread_id": "r"}

    monkeypatch.setattr(client, "_run", reply)
    request = {"owner_id": "a", "input": [], "tools": tools}
    if native:
        request["native"] = SimpleNamespace(tools=tools)
    response, _ = asyncio.run(client.respond(**request, name="research_opening", draft_title=True))
    ((prompt, schema),) = sent
    assert "research_title" in prompt and "research_title" in schema["required"]
    assert schema["properties"]["research_title"]["type"] == ["string", "null"]
    assert json.loads(prompt.split("Grammosaic request:\n")[1])["tools"] == tools
    assert response["research_title"] == "亲属称谓的地域分布"
    assert response["request_scope"] == scope
    assert "request_scope" in schema["required"]
    (call,) = response["output"]
    assert call["name"] == action["name"] and call["arguments"] == action["arguments"]
    if native:
        assert schema["properties"]["calls"]["items"]["properties"]["name"]["enum"] == ["finish"]
    else:
        assert response["work_intent"] == "我会核对原表。"

    for kwargs in ({"name": "research_opening"}, {"name": "research_step", "draft_title": True}):
        later, _ = asyncio.run(client.respond(**request, **kwargs))
        prompt, schema = sent[-1]
        assert "research_title" not in prompt
        assert schema == sent[0][1]
        assert "research_title" not in later
        if kwargs["name"] == "research_opening":
            assert later["request_scope"] == scope
        else:
            assert "request_scope" not in later
    assert len(sent) == 3


@pytest.mark.parametrize(("extra", "expected"), [
    ({}, None),
    ({"research_title": None}, None),
    ({"research_title": "  "}, None),
    ({"research_title": ["bad"]}, None),
    ({"research_title": "语序比较"}, "语序比较"),
])
def test_title_preserves_the_plain_reply_without_retry(monkeypatch, extra, expected):
    client = CodexClient()
    client.executable = "unused"
    sent = []

    async def reply(prompt, schema, timeout):
        sent.append(prompt)
        return {"text": "请说明要比较的语言。", "calls": [], **extra}, {}

    monkeypatch.setattr(client, "_run", reply)
    response, _ = asyncio.run(client.respond(
        owner_id="a", input=[], name="research_opening", draft_title=True,
    ))
    assert len(sent) == 1
    if expected is None:
        assert "research_title" not in response
    else:
        assert response["research_title"] == expected
    (message,) = response["output"]
    assert message["content"] == [{"type": "output_text", "text": "请说明要比较的语言。"}]


@pytest.mark.parametrize("event_name", ["context_compaction", "contextCompaction"])
def test_cli_accepts_provider_compaction_during_a_turn(event_name):
    thread = str(uuid4())
    assert _read_turn(wire(thread, '{"value": 3}', event_name), b"", 0, thread) == (
        {"value": 3}, thread, {"input_tokens": 53},
    )


@pytest.mark.parametrize("wrong", ["thread", "reply", "tool"])
def test_cli_cannot_switch_threads_execute_other_tools_or_return_malformed_data(wrong):
    thread = str(uuid4())
    stdout = wire(thread, "bad data" if wrong == "reply" else "{}",
                  *(["command_execution"] if wrong == "tool" else []))
    with pytest.raises(ModelResponseError) as caught:
        _read_turn(stdout, b"", 0, str(uuid4()) if wrong == "thread" else thread)
    assert caught.value.code == "provider_error"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        ("thread not found", "conversation_not_found"),
        ("401 Unauthorized", "provider_authentication"),
        ("request timed out", "provider_timeout"),
        (
            "Invalid prompt: your prompt was flagged as potentially violating our usage policy.",
            "provider_content_refusal",
        ),
        ("upstream failed", "provider_error"),
    ],
)
def test_failed_cli_step_has_no_fabricated_response(error, code):
    with pytest.raises(ModelResponseError) as caught:
        _read_turn(b"", error.encode(), 1, str(uuid4()))
    assert caught.value.code == code


def test_provider_policy_rejection_is_distinct_from_invalid_input_or_authorization():
    from grammosaic.platform.codex_session import codex_failure_code

    for detail in ({"codexErrorInfo":"invalidPrompt"}, {"codex_error_info":"invalid_prompt"}):
        assert codex_failure_code(detail) == "provider_invalid_prompt"
        assert (
            codex_failure_code(
                dict(
                    detail,
                    message=(
                        "Invalid prompt: your prompt was flagged "
                        "as potentially violating our usage policy."
                    ),
                )
            )
            == "provider_content_refusal"
        )


def test_logged_transport_routes_tool_result_to_same_session_only_in_continuous_mode(tmp_path, monkeypatch):
    thread = str(uuid4())
    invocations = []
    payloads = []
    writes = []
    rpc_methods = []
    sent_bytes = []

    class Process:
        returncode = 0

        def __init__(self):
            self.stdin = self
            self.stdout = asyncio.StreamReader()

        def write(self, data):
            event = json.loads(data)
            method = event["method"]
            rpc_methods.append(method)
            params = event.get("params", {})
            later = []
            if method == "initialized":
                return
            elif method == "config/read":
                result = {"config": {"mcp_servers": {"external": {}}}}
            elif method in ("thread/start", "thread/resume"):
                assert params["model"] == "gpt-6.3-astra"
                expected_web = "live" if method == "thread/start" else "disabled"
                assert params["config"]["web_search"] == expected_web
                assert f'web_search="{expected_web}"' in invocations[-1]
                assert params["config"]["model_reasoning_effort"] == "high"
                if method == "thread/resume":
                    assert params["threadId"] == thread
                assert params["config"]["mcp_servers"]["external"] == {"enabled": False}
                result = {"thread": {"id": thread}}
            elif method == "turn/start":
                assert params["threadId"] == thread
                assert (params["model"], params["effort"]) == ("gpt-6.3-astra", "high")
                payloads.append(params["input"][0]["text"])
                body = ({"text": "", "calls": [{"name": "read", "arguments": "{}"}]}
                        if len(payloads) == 1 else {"text": "read result", "calls": []})
                result = {"turn": {"id": "turn"}}
                for kind, fields in [
                    ("item/completed", {"turnId": "turn", "item": {"type": "agentMessage", "text": json.dumps(body)}}),
                    ("thread/tokenUsage/updated", {"turnId": "turn", "tokenUsage": {"total": {
                        "inputTokens": 53, "cachedInputTokens": 13, "outputTokens": 10,
                    }}}),
                    ("turn/completed", {"turn": {"id": "turn", "status": "completed"}}),
                ]:
                    later.append({"method": kind, "params": {"threadId": thread, **fields}})
            else:
                assert method == "initialize"
                result = {}
            for row in [{"id": event["id"], "result": result}, *later]:
                self.stdout.feed_data(json.dumps(row).encode() + b"\n")

        async def drain(self):
            pass

        async def communicate(self, prompt=None):
            if prompt is not None:
                sent_bytes.append(prompt)
                return wire(thread, '{"text":"ok","calls":[]}'), b""
            return b"", b""

    async def spawn(*args, **kwargs):
        invocations.append(args)
        assert kwargs["env"]["CODEX_HOME"] == str(tmp_path / "cli-state/test")
        assert kwargs["env"].get("PARATERA_API_KEY") is None
        assert "shell_tool" in args and "plugins" in args
        assert args[args.index("sleep_tool") - 1] == "--disable"
        return Process()

    class Binding:
        cwd = tmp_path
        prompt_state = {}
        tool_catalog = None

        def claim(self):
            return None

        def save(self, tid, **state):
            writes.append((tid, state))

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "desktop"))
    monkeypatch.setenv("GRAMMOSAIC_RUNTIME_ROOT", str(tmp_path))
    monkeypatch.setenv("PARATERA_API_KEY", "must-not-pass")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    client = ContinuousCodexClient(native_web=True)
    client.executable = "codex"
    client.bind_research_thread(Binding())
    assert client.open_prompt_state() == {}
    events = []
    logged = LoggedClient(client, lambda kind, data: events.append((kind, data)) or True, asyncio.Event())
    read = {"type": "function", "name": "read"}
    old = {"type": "function", "name": "old"}
    new = {"type": "function", "name": "new"}
    first, _ = asyncio.run(logged.respond(owner_id="a", name="first", input=[], tools=[read, old]))
    client.save_prompt_state({"study": "hash"})
    call_id = first["output"][0]["call_id"]
    _, metrics = asyncio.run(logged.respond(
        owner_id="a", name="second", tools=[read, new], thinking="low",
        input=[{"type": "function_call_output", "call_id": call_id, "output": "source text"}],
    ))
    delta = {"upsert": [new], "remove": ["old"]}
    assert json.loads(payloads[0].split("Grammosaic request:\n")[1])["tools"] == [read, old]
    assert json.loads(payloads[1].split("Grammosaic request:\n")[1])["tools"] == delta
    assert [data["tools"] for kind, data in events if kind == "model_started"] == [[read, old], delta]
    assert [(data["model"], data["thinking"]) for kind, data in events if kind == "model_started"] == [
        ("gpt-6.3-astra", "high"), ("gpt-6.3-astra", "high"),
    ]
    assert metrics["model"] == "gpt-6.3-astra" and metrics["reasoning_effort"] == "high"
    assert [tid for tid, _ in writes] == [thread] * 3 and "resume" not in invocations[0]
    assert writes[1][1] == {"prompt_state": {"study": "hash"}}
    assert client.project_tools([new, read]) is None
    assert len(invocations) == 1 and invocations[0][1] == "app-server"
    assert rpc_methods.count("thread/start") == 1 and rpc_methods.count("turn/start") == 2
    assert metrics["codex_process_reused"]
    assert call_id in payloads[1] and "source text" in payloads[1]
    assert metrics["codex_resumed"] and metrics["codex_thread_id"] == thread
    assert metrics["codex_thread_usage"]["input_tokens"] == 53
    assert metrics["codex_turn_id"] == "turn"
    assert [data for kind, data in events if kind == "model_progress"] == [{"state": "accepted"}] * 2
    # A permission change reopens the connection and resumes the same thread.
    client.native_web = False
    asyncio.run(logged.respond(owner_id="a", name="resumed", input=[], tools=[], thinking="disabled"))
    assert len(invocations) == 2 and rpc_methods.count("thread/resume") == 1
    assert "built-in web search" in payloads[0] and "built-in web search" not in payloads[-1]
    asyncio.run(client.close())
    blind = CodexClient()
    blind.executable = "codex"
    _, receipt = asyncio.run(blind.respond(owner_id="a", input=[], thinking="xhigh"))
    command = invocations[-1]
    assert len(invocations) == 3 and "--ephemeral" in command and sent_bytes
    assert 'web_search="disabled"' in command
    assert command[command.index("-m") + 1] == "gpt-6.3-astra"
    assert 'model_reasoning_effort="high"' in command
    assert receipt["model"] == "gpt-6.3-astra" and receipt["reasoning_effort"] == "high"


def test_cli_preserves_a_mixed_batch_for_individual_dispatch_without_authorizing_calls():
    client = ContinuousCodexClient()
    names = ["tools", "skill", "workspace__bag__add", "data.source_schema"]
    calls = [{"name": name, "arguments": "{}"} for name in names]
    batch = client._project_response({"text": "", "calls": calls}, True)
    assert [call["name"] for call in batch] == names
    assert len({call["call_id"] for call in batch}) == len(names)
    for name in ("", None, 123):
        with pytest.raises(ModelResponseError, match="Invalid Codex tool name"):
            client._project_response({"text": "", "calls": [{"name": name, "arguments": "{}"}]}, True)


def test_resumed_catalog_uses_wire_size_and_forwards_stale_names_for_feedback(tmp_path, monkeypatch):
    thread = str(uuid4())
    read = {"type": "function", "name": "read", "description": "x" * 1000}

    class Binding:
        cwd = tmp_path
        prompt_state = {}
        tool_catalog = None

        def claim(self):
            return None

        def save(self, tid, **state):
            pass

    async def run(prompt, schema, timeout):
        return {"text": "", "calls": [{"name": "read", "arguments": "{}"}]}, {
            "codex_thread_id": thread,
        }

    client = ContinuousCodexClient()
    client.executable = "codex"
    client.bind_research_thread(Binding())
    monkeypatch.setattr(client, "_run", run)
    logged = LoggedClient(client, lambda kind, data: True, asyncio.Event())
    asyncio.run(logged.respond(owner_id="a", name="first", input=[], tools=[read]))

    _, metrics = asyncio.run(logged.respond(owner_id="a", name="second", input=[], tools=[read]))
    assert metrics["tools_characters"] == len("null")
    response, _ = asyncio.run(logged.respond(owner_id="a", name="third", input=[], tools=[]))
    assert response["output"][0]["name"] == "read"


def test_catalog_restores_names_and_reissues_changed_or_compacted_definitions(tmp_path, monkeypatch):
    from types import SimpleNamespace

    thread = str(uuid4())
    cursor = SimpleNamespace(claim=lambda: thread, prompt_state={}, tool_catalog=None, cwd=tmp_path)
    cursor.save = lambda tid, **state: vars(cursor).update(state)
    client = ContinuousCodexClient()
    client.executable = "codex"
    client.bind_research_thread(cursor)
    compacted = False
    wire_tools = []

    async def run(prompt, schema, timeout):
        wire_tools.append(json.loads(prompt.split("Grammosaic request:\n")[1])["tools"])
        return {"text": "done", "calls": []}, {"codex_thread_id": thread, "codex_context_compacted": compacted}
    monkeypatch.setattr(client, "_run", run)

    def send(tools, *, schema=None):
        asyncio.run(client.respond(owner_id="r", input=[], tools=tools, schema=schema))
        return wire_tools[-1]

    base = {"type": "function", "name": "finish"}
    read = {"type": "function", "name": "read", "parameters": {"type": "object"}}
    fit = {"type": "function", "name": "fit"}
    assert send([base, read, fit]) == [base, read, fit]
    assert send([base])["remove"] == ["fit", "read"]
    client.bind_research_thread(cursor)
    changed = {**fit, "description": "Changed operation"}
    assert send([base, read, changed]) == {"upsert": [changed], "restore": ["read"], "remove": []}
    short = {**base, "parameters": {"properties": {"text": {"type": "string"}}}}
    extended = {**base, "parameters": {"properties": {"text": {}, "details": {}}}}
    assert send([short, read, changed])["upsert"] == [short]
    assert send([extended, read, changed])["upsert"] == [extended]
    client.bind_research_thread(cursor)
    assert send([short, read, changed]) == {
        "upsert": [], "restore": [{"name": "finish", "fields": ["text"]}], "remove": []
    }
    # Same visible field names, different semantics. Both must be sent in full.
    revised = {**short, "description": "Changed meaning"}
    assert send([revised, read, changed])["upsert"] == [revised]
    assert send([short, read, changed])["upsert"] == [short]
    assert send([base])["remove"] == ["fit", "read"]
    compacted = True
    send([], schema={"type": "object"})
    compacted = False
    client.bind_research_thread(cursor)
    assert send([base]) == [base]
    assert client.project_tools([short])["upsert"] == [short]
    assert send([base, read]) == {"upsert": [read], "remove": []}
    assert send([base, read]) is None

    # A transport error after dispatch can hide compaction or a menu change.
    client.save_prompt_state({"seen_refs": ["E1"], "addresses": {"E1": "source"}})
    client.session.receipt = {"codex_thread_id": thread, "codex_not_sent": True}
    asyncio.run(client._close_failed_step())
    assert client.project_tools([base, read]) is None
    assert client.open_prompt_state()["seen_refs"] == ["E1"]
    client.session.receipt.pop("codex_not_sent")
    asyncio.run(client._close_failed_step())
    client.bind_research_thread(cursor)
    assert client.project_tools([base, read]) == [base, read]
    assert client.open_prompt_state() == {"addresses": {"E1": "source"}, "compacted": True}


@pytest.mark.parametrize("cancel", [False, True])
def test_interrupted_cli_is_reaped_without_dispatching_a_second_step(monkeypatch, cancel):
    class Process:
        pid = 1234
        returncode = None

        async def communicate(self, prompt):
            if cancel:
                raise asyncio.CancelledError
            await asyncio.sleep(60)

        async def wait(self):
            self.returncode = -9

    process = Process()
    killed = []

    async def spawn(*args, **kwargs):
        assert kwargs["start_new_session"]
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr("grammosaic.platform.codex_cli.os.killpg", lambda pid, sig: killed.append(pid))
    client = CodexClient()
    client.executable = "codex"
    with pytest.raises(asyncio.CancelledError if cancel else ModelResponseError) as caught:
        asyncio.run(client.respond(owner_id="test", input=[], timeout=0.01))
    if not cancel:
        assert caught.value.code == "provider_timeout"
    assert killed == [1234] and process.returncode == -9


@pytest.mark.parametrize("development", [False, True])
def test_continuous_cli_is_the_default_backend_and_never_falls_back(monkeypatch, development):
    from scripts.ops.serve_workspace import _cli_factory

    monkeypatch.delenv("GRAMMOSAIC_CODEX_MODE", raising=False)
    assert _cli_factory(development=development) is ContinuousCodexClient
    monkeypatch.setenv("GRAMMOSAIC_CODEX_MODE", "continuous")
    assert _cli_factory(development=development) is ContinuousCodexClient
    monkeypatch.setenv("GRAMMOSAIC_CODEX_MODE", "blind")
    if development:
        assert _cli_factory(development=True) is CodexClient
    else:
        with pytest.raises(ValueError):
            _cli_factory()
    for invalid in ("0", "1", "misspelled"):
        monkeypatch.setenv("GRAMMOSAIC_CODEX_MODE", invalid)
        with pytest.raises(ValueError):
            _cli_factory(development=development)


def test_workbenches_check_service_login_before_opening_the_store(monkeypatch, tmp_path):
    from scripts.ops import serve_workspace as entry

    settings = tmp_path / "deployment.json"
    settings.write_text("{}")
    monkeypatch.setenv("GRAMMOSAIC_DEPLOYMENT_FILE", str(settings))
    monkeypatch.delenv("GRAMMOSAIC_CODEX_MODE", raising=False)
    calls = []

    monkeypatch.setattr(entry, "PROJECT_ROOT", tmp_path)
    root = tmp_path / "runtime/development/isolated"
    monkeypatch.setenv("GRAMMOSAIC_RUNTIME_ROOT", str(root))
    monkeypatch.delenv("GRAMMOSAIC_DATABASE_URL_OVERRIDE", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "desktop"))

    def check(*, codex_home, check_login):
        assert check_login
        calls.append(codex_home)
        return {"model": "gpt-6.3-astra", "reasoning_effort": "high", "cli_version": "test", "service_user": "tester"}

    monkeypatch.setattr(entry, "cli_runtime_info", check)
    monkeypatch.setattr(entry, "create_app", lambda **kwargs: kwargs)
    for start, prewarm in [(entry.create_development_app, False), (entry.create_published_app, True)]:
        app = start()
        assert app["assistant_client_factory"] is ContinuousCodexClient
        assert app["prewarm_retrieval"] is prewarm
    assert calls == [root / "cli-state" / role for role in ("development", "production")]

    def unavailable(**kwargs):
        raise RuntimeError("CLI account logged out")

    monkeypatch.setattr(entry, "cli_runtime_info", unavailable)
    with pytest.raises(RuntimeError, match="logged out"):
        entry.create_published_app()


def test_codex_proxy_works_without_login_shell_or_pm2_proxy(tmp_path, monkeypatch):
    from grammosaic.platform.codex_cli import cli_environment

    keys = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY")
    for name in (*keys, "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    proxy = "http://127.0.0.1:17890"
    monkeypatch.setenv("GRAMMOSAIC_CODEX_PROXY_URL", proxy)
    for attempt in range(2):
        env = cli_environment(tmp_path / "production")
        assert all(env[key] == proxy for key in keys)
        assert env["NO_PROXY"] == env["no_proxy"] == "localhost,127.0.0.1,::1"
        assert "GRAMMOSAIC_CODEX_PROXY_URL" not in env
        monkeypatch.setenv("https_proxy", "http://unrelated.invalid")
    monkeypatch.delenv("GRAMMOSAIC_CODEX_PROXY_URL")
    assert cli_environment(tmp_path / "test")["https_proxy"] == "http://unrelated.invalid"


def test_cli_rejects_a_state_directory_linked_into_personal_history(tmp_path, monkeypatch):
    from grammosaic.platform.codex_cli import cli_environment

    monkeypatch.setenv("HOME", str(tmp_path))
    personal = tmp_path / ".codex"
    personal.mkdir()
    alias = tmp_path / "state"
    alias.symlink_to(personal, target_is_directory=True)
    with pytest.raises(ValueError, match="personal Codex home"):
        cli_environment(alias / "production")
    assert not (personal / "production").exists()


def test_runtime_probe_uses_cli_user_and_env_without_api_credentials(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from scripts.ops import cli_runtime as probe

    calls = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("PARATERA_API_KEY", "test-only")
    monkeypatch.setattr(probe.shutil, "which", lambda _: "/opt/test/codex")

    def invoke(args, *, env, **opts):
        assert "OPENAI_API_KEY" not in env and "PARATERA_API_KEY" not in env
        assert env["CODEX_HOME"] == str(tmp_path)
        calls.append(args)
        return SimpleNamespace(stdout="codex-cli 0.test\n")

    monkeypatch.setattr(probe.subprocess, "run", invoke)
    info = probe.cli_runtime_info(codex_home=tmp_path, check_login=True)
    assert calls == [["/opt/test/codex", "--version"], ["/opt/test/codex", "login", "status"]]
    assert (info["model"], info["reasoning_effort"]) == ("gpt-6.3-astra", "high")
    assert info["cli_version"] == "codex-cli 0.test" and info["codex_home"] == str(tmp_path)
    monkeypatch.setattr(probe.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="PATH"):
        probe.cli_runtime_info()


@pytest.mark.parametrize("native", [False, True])
def test_resident_session_uses_only_the_current_turn_and_thread(tmp_path, monkeypatch, native):
    from grammosaic.platform.codex_session import CodexSession

    session = CodexSession()
    session.process = object()
    session.thread = str(uuid4())
    current = "current"
    other = str(uuid4())

    def item(thread, turn, kind, text):
        return {"method": "item/completed", "params": {
            "threadId": thread, "turnId": turn, "item": {"type": kind, "text": text},
        }}

    async def start(method, params, *, early):
        assert method == "turn/start" and params["threadId"] == session.thread
        early.extend([
            item(other, current, "commandExecution", ""),
            item(session.thread, current, "contextCompaction", ""),
            item(session.thread, "previous", "agentMessage", "invalid"),
            {"method": "turn/completed", "params": {
                "threadId": session.thread, "turn": {"id": "previous", "status": "failed"},
            }},
            item(session.thread, current, "commandExecution" if native else "agentMessage", '{"n":2}'),
            {"method": "turn/completed", "params": {
                "threadId": session.thread, "turn": {"id": current, "status": "completed"},
            }},
        ])
        return {"turn": {"id": current}}

    monkeypatch.setattr(session, "_rpc", start)
    step = session.step("unused", tmp_path, {}, session.thread, "question", {})
    if native:
        with pytest.raises(ModelResponseError) as caught:
            asyncio.run(step)
        assert caught.value.code == "provider_error"
    else:
        result, metrics = asyncio.run(step)
        assert result == {"n": 2} and metrics["codex_process_reused"]
        assert metrics["codex_context_compacted"]


def test_resident_session_retries_only_the_current_turn_and_keeps_terminal_usage(tmp_path, monkeypatch):
    from grammosaic.platform.codex_session import CodexSession

    session = CodexSession()
    session.process = object()
    session.thread = str(uuid4())
    progress = []

    def notification(method, **params):
        return {"method": method, "params": {"threadId": session.thread, **params}}

    def error(turn, kind, retry):
        return notification("error", turnId=turn, willRetry=retry, error={
            "message": "private diagnostics", "codexErrorInfo": kind,
        })

    async def start(method, params, *, early):
        assert method == "turn/start"
        early.extend([
            error("previous", "unauthorized", True),
            error("current", "serverOverloaded", True),
            error("current", "serverOverloaded", True),
            notification("item/agentMessage/delta", turnId="current", delta="private delta"),
            notification("thread/tokenUsage/updated", turnId="current", tokenUsage={
                "total": {"inputTokens": 20, "cachedInputTokens": 4, "outputTokens": 2},
            }),
            error("current", "usageLimitExceeded", False),
            notification("turn/completed", turn={"id": "current", "status": "failed", "error": None}),
        ])
        return {"turn": {"id": "current"}}

    monkeypatch.setattr(session, "_rpc", start)
    with pytest.raises(ModelResponseError) as caught:
        asyncio.run(session.step(
            "unused", tmp_path, {}, session.thread, "question", {},
            on_progress=lambda *step: progress.append(step),
        ))
    assert progress == [("accepted",), ("retrying", "provider_overloaded"), ("resumed",)]
    assert session.receipt["codex_retry_notices"] == 2
    assert session.receipt["codex_prompt_characters"] == len("question")
    assert caught.value.code == "provider_usage_limit"
    assert session.receipt["codex_thread_usage"] == {
        "input_tokens": 20, "cached_input_tokens": 4, "output_tokens": 2,
    }
    assert "codex_usage_incomplete" not in session.receipt


@pytest.mark.parametrize("probe_state", ["active", "idle", "no_reply", "wrong_thread", "systemError", "cancel"])
def test_quiet_accepted_turn_checks_liveness_without_resubmission(monkeypatch, probe_state):
    from collections import deque
    from grammosaic.platform.codex_session import CodexSession

    session = CodexSession()
    session.thread = str(uuid4())
    probes = []
    progress = []
    notices = deque()

    async def read():
        if notices:
            return notices.popleft()
        await asyncio.sleep(60)

    async def probe(request):
        assert request["method"] == "thread/read"
        assert request["params"] == {"threadId": session.thread, "includeTurns": False}
        probes.append(request)
        if probe_state == "no_reply":
            return
        if probe_state == "cancel":
            raise asyncio.CancelledError
        notices.append({"id": request["id"], "result": {"thread": {
            "id": "wrong" if probe_state == "wrong_thread" else session.thread,
            "status": {"type": probe_state},
        }}})
        if probe_state == "active" and len(probes) == 2:
            notices.append({"method": "item/completed", "params": {
                "threadId": session.thread, "turnId": "t",
                "item": {"type": "agentMessage", "text": '{"ok":true}'},
            }})
            notices.append({"method": "turn/completed", "params": {
                "threadId": session.thread, "turn": {"id": "t", "status": "completed"},
            }})

    monkeypatch.setattr(session, "_send", probe)
    monkeypatch.setattr(session, "_read", read)
    run = session._completion("t", deque(), 0.01, on_progress=progress.append)
    if probe_state == "active":
        assert asyncio.run(run)[0] == {"ok": True} and len(probes) == 2
        assert progress == ["waiting"]
    else:
        error = {"no_reply": TimeoutError, "idle": TimeoutError, "cancel": asyncio.CancelledError}
        with pytest.raises(error.get(probe_state, ModelResponseError)):
            asyncio.run(run)
        assert len(probes) == 1
        assert not progress


@pytest.mark.parametrize(
    "late", ["missing", "after_completion", "during_output", "idle_before_completion"]
)
def test_confirmed_turn_overtakes_health_check_without_losing_the_next_reply(monkeypatch, late):
    from collections import deque

    from grammosaic.platform.codex_session import CodexSession

    session = CodexSession()
    session.thread = "here"
    incoming, calls = deque(), []

    async def read():
        if not incoming:
            raise TimeoutError
        return incoming.popleft()

    async def send(request):
        calls.append(request["method"])
        if request["method"] == "turn/start":
            incoming.append({"id": request["id"], "result": {"turn": {"id": "second"}}})
            return
        assert calls == ["thread/read"]
        state = "idle" if late == "idle_before_completion" else "active"
        thread = {"id": "here", "status": {"type": state}}
        reply = {"id": request["id"], "result": {"thread": thread}}
        if late == "idle_before_completion":
            incoming.append(reply)
        incoming.append({"method": "item/agentMessage/delta", "params": {
            "threadId": "here", "turnId": "first", "delta": "private",
        }})
        if late == "during_output":
            incoming.append(reply)
        incoming.append({"method": "item/completed", "params": {
            "threadId": "here", "turnId": "first",
            "item": {"type": "agentMessage", "text": '{"ok":true}'},
        }})
        incoming.append({"method": "turn/completed", "params": {
            "threadId": "here", "turn": {"id": "first", "status": "completed"},
        }})
        if late == "after_completion":
            incoming.append(reply)

    monkeypatch.setattr(session, "_read", read)
    monkeypatch.setattr(session, "_send", send)
    progress = []
    run = session._completion("first", deque(), 300, on_progress=progress.append)
    assert asyncio.run(run)[0] == {"ok": True}
    assert not progress
    assert calls == ["thread/read"]
    assert asyncio.run(session._rpc("turn/start", {})) == {"turn": {"id": "second"}}
    assert calls == ["thread/read", "turn/start"]


def test_waits_for_current_output_not_receipts_or_repeated_retries(monkeypatch):
    """Replay measured gaps on a virtual clock. Status reads must not start turns."""
    from collections import deque

    import grammosaic.platform.codex_session as transport

    session = transport.CodexSession()
    session.thread = "thread"
    progress, probes = [], []
    clock = 0
    monkeypatch.setattr(transport, "monotonic", lambda: clock)

    def event(method, **params):
        return {"method": method, "params": {"threadId": "thread", "turnId": "t", **params}}

    retry = event("error", willRetry=True, error={"codexErrorInfo": "responseStreamDisconnected"})
    started = event("item/started", item={"type": "reasoning", "id": "one"})
    response = event("item/agentMessage/delta", delta="private fragment")
    events = iter([
        (0, started),
        (1, retry),
        (2, started),  # duplicate boundary before the retry
        (3, event("item/agentMessage/delta", delta="")),
        (4, event("item/agentMessage/delta", turnId="past", delta="other turn")),
        (5, event("item/agentMessage/delta", threadId="sibling", delta="other study")),
        (6, event("thread/tokenUsage/updated", tokenUsage=None)),
        *((x, retry) for x in range(10, 1190, 10)),
        (1188.96, response),
        *((1190 + x, event("item/reasoning/summaryTextDelta", delta="private"))
          for x in range(605)),
        (1795, event("item/completed", item={
            "type": "agentMessage", "id": "two", "text": '{"ok": true}',
        })),
        (1796, event("turn/completed", turn={"id": "t", "status": "completed"})),
    ])

    replies = deque()

    async def read():
        nonlocal clock
        if replies:
            return replies.popleft()
        clock, item = next(events)
        return item

    async def probe(request):
        assert request["method"] == "thread/read"
        assert request["params"] == {"threadId": "thread", "includeTurns": False}
        probes.append(clock)
        replies.append({"id": request["id"], "result": {
            "thread": {"id": "thread", "status": {"type": "active"}},
        }})

    monkeypatch.setattr(session, "_read", read)
    monkeypatch.setattr(session, "_send", probe)
    result = asyncio.run(session._completion(
        "t", deque(), 300, on_progress=lambda *step: progress.append((clock, *step))
    ))
    assert result[0] == {"ok": True}
    assert probes == list(range(60, 1189, 60))
    assert progress[:3] == [
        (1, "retrying", "provider_connection"), (60, "waiting"), (1188.96, "resumed"),
    ]
    assert progress[3:] == [(n, "responding") for n in range(1219, 1795, 30)]
    assert "private" not in json.dumps(progress)


@pytest.mark.parametrize("update", [None, {}, {"total": None}, {"total": {"inputTokens": -1}}])
def test_bad_metering_does_not_reject_completed_cli_answer(tmp_path, monkeypatch, update):
    from grammosaic.platform.codex_session import CodexSession

    session = CodexSession()
    session.process = object()
    session.thread = str(uuid4())
    valid = {"inputTokens": 20, "cachedInputTokens": 4, "outputTokens": 2}

    async def start(method, params, *, early):
        assert method == "turn/start"
        early.append({"method": "thread/tokenUsage/updated", "params": {
            "threadId": session.thread, "turnId": "previous", "tokenUsage": {"total": valid},
        }})
        if update is not None:
            for snapshot in ({"total": valid}, update):
                early.append({"method": "thread/tokenUsage/updated", "params": {
                    "threadId": session.thread, "turnId": "current", "tokenUsage": snapshot,
                }})
        early.extend([
            {"method": "item/completed", "params": {
                "threadId": session.thread, "turnId": "current",
                "item": {"type": "agentMessage", "text": '{"ok":true}'},
            }},
            {"method": "turn/completed", "params": {
                "threadId": session.thread, "turn": {"id": "current", "status": "completed"},
            }},
        ])
        return {"turn": {"id": "current"}}

    monkeypatch.setattr(session, "_rpc", start)
    result, metrics = asyncio.run(session.step("unused", tmp_path, {}, session.thread, "test", {}))
    assert result == {"ok": True}
    assert metrics["codex_usage_incomplete"] is True
    assert bool(metrics["codex_thread_usage"]) == (update is not None)


def test_one_shot_requires_terminal_success_but_not_a_usage_snapshot():
    thread = str(uuid4())
    events = [json.loads(line) for line in wire(thread, '{"ok":true}').splitlines()]
    events[-1].pop("usage")
    assert _read_turn(events, b"", 0, thread) == ({"ok": True}, thread, {})
    with pytest.raises(ModelResponseError):
        _read_turn(events[:-1], b"", 0, thread)
