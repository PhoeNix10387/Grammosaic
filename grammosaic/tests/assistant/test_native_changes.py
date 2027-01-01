"""Native transport never owns the workspace, calculation or publication transaction."""

# ruff: noqa: F401,F811
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.platform.codex_cli import ContinuousCodexClient
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.research.code_workspace import list_files, read_file, save_file
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.actions import action_lab, clients, start, task


@pytest.fixture
def bench(action_lab, monkeypatch):
    lab = action_lab
    lab.scope = lab.service, lab.owner, lab.research["id"]
    lab.runtime.config = lab.config.model_copy(update={"cli_tool_exchange": "native"})
    events, turns, feedbacks = [], [], []
    lab.events, lab.turns, lab.feedbacks = events, turns, feedbacks
    write = lab.runtime.store.write
    thread = str(uuid4())

    def log(task_id, generation, kind, data, **kwargs):
        saved = write(task_id, generation, kind, data, **kwargs)
        if saved:
            events.append((task_id, kind, data))
            if getattr(lab, "on_event", None):
                lab.on_event(kind, data)
        return saved

    monkeypatch.setattr(lab.runtime.store, "write", log)

    async def run(client, prompt, schema, timeout, *, native):
        owner = client.binding.task_id
        turns.append(owner)
        receipt = {"codex_thread_id": thread, "codex_turn_id": str(uuid4())}

        async def batch(calls, *, request_scope=None):
            arguments = {"calls": calls}
            if request_scope is not None:
                arguments["request_scope"] = request_scope
            result = await native.invoke(
                {
                    "callId": str(uuid4()),
                    "threadId": thread,
                    "turnId": receipt["codex_turn_id"],
                    "arguments": arguments,
                },
                receipt,
                [],
            )
            if result is None:
                return None
            feedbacks.extend(result["results"])
            return result["results"]

        async def call(name, /, *, request_scope=None, **arguments):
            results = await batch(
                [{"name": name, "arguments": arguments}], request_scope=request_scope
            )
            return results[0] if results else None

        lab.batch = batch
        answer = await lab.drive(owner, call)
        if answer is None:
            return {}, {**receipt, "codex_interrupted": True}
        return {"text": answer, "calls": []}, receipt

    monkeypatch.setattr(ContinuousCodexClient, "_run", run)

    def client():
        cli = ContinuousCodexClient()
        cli.executable = "isolated"
        return cli

    def execute(question):
        row = start(lab, question)
        lab.runtime._execute(lab.owner, lab.research["id"], row)
        return task(lab, row["id"])

    lab.execute = execute
    lab.runtime.client_factory = client
    return lab


async def open_tools(call, names, *, mode, target, forbid=()):
    """The assistant interprets this request once, on the first native callback."""
    return await call(
        "tools", names=names,
        request_scope=dict(mode=mode, target=target, products=[], forbid=list(forbid)),
    )


def test_callback_sources_are_retrievable_by_their_live_ref_without_exposing_arguments(action_lab):
    from grammosaic.assistant.tasks.web_sources import web_artifacts

    lab = action_lab
    row = start(lab)
    store = lab.runtime.store
    key = row["id"], row["generation"]
    scope = lab.owner, lab.research["id"], row["id"]
    source = {"url": "https://example.org/article", "title": "Article"}
    search = {"id": "web-first", "action": "search", "query": "PRIVATE", "sources": [source]}
    opened = {"id": "web-next", "action": "open_page", "sources": [source]}
    assert store.write(*key, "progress", {}, status="running")
    request = {
        "call_id": "cli", "codex_thread_id": "PRIVATE", "callback_id": "batch",
        "input": {"arguments": "PRIVATE"}, "response": {"web_calls": [search]},
    }
    assert store.write(*key, "native_request", request)
    assert store.write(*key, "native_feedback", {"callback_id": "batch", "input": ["PRIVATE"]})
    assert store.write(*key, "model_completed", {"response": {"web_calls": [opened]}})
    events = lab.a.get(f"{lab.root}/tasks/{row['id']}/events").json()
    assert "PRIVATE" not in str(events)
    [callback] = [e for e in events if e["kind"] == "native_request"]
    assert callback["data"] == {"web_sources": [{**source, "scope": "citation_only"}]}
    assert [e["data"] for e in events if e["kind"] == "native_feedback"] == [{}]
    assert store.model_request(*scope, callback["id"])["input"] == request["input"]
    # The dispatcher sees an envelope containing other tools as well as the web call.
    response = {"web_calls": [search, opened], "output": [{"type": "function_call"}]}
    live = web_artifacts(response, research_id=scope[1])
    assert len({item["result_ref"] for item in live}) == 2
    for item in live:
        assert store.artifact(*scope, item["result_ref"]) == item


def test_new_question_during_script_preparation_precedes_the_first_write(bench):
    new_question = []

    def on_event(kind, data):
        if kind == "tool_started" and data["tool"] == "code.workspace":
            new_question.append(start(bench, "Stop the edit. What source did we have?"))

    async def drive(owner, call):
        if new_question:
            return "No script was changed."
        await open_tools(
            call, ["code.workspace"], mode="research", target="Create calc.py", forbid=["compute"]
        )
        return await call("code__workspace", action="create", name="calc.py", text="print(11)")

    bench.drive, bench.on_event = drive, on_event
    result = bench.execute("Create calc.py to print 11. Do not run it.")
    assert len(new_question) == 1, (result.get("error"), bench.feedbacks)
    assert task(bench, new_question[0]["id"])["status"] == "succeeded"
    assert not list_files(*bench.scope)
    assert not any(
        e[1] == "tool_completed" and e[2]["tool"] == "code.workspace" for e in bench.events
    )


@pytest.mark.parametrize("feature,error", [("GB059", False), ("gb059", True)])
def test_source_failure_preserves_independent_measurement_and_frozen_calculation(
    bench, feature, error
):
    async def drive(owner, call):
        await open_tools(
            call, ["variables.source", "variables.read", "code.execute"],
            mode="trial", target="Read both codebooks and separately count the supplied rows",
        )
        await bench.batch(
            [
                {"name": "variables__source", "arguments": {"ids": ["Grambank:" + feature]}},
                {"name": "variables__read", "arguments": {"ids": ["WALS:87A"]}},
                {
                    "name": "code__execute",
                    "arguments": {
                        "language": "python",
                        "title": "Count rows",
                        "code": "print(len([12, 15, 20]))",
                        "return_stdout": True,
                    },
                },
            ]
        )
        return "Three rows."

    bench.drive = drive
    result = bench.execute(
        "Read Grambank GB059 and WALS 87A. Separately run a test count of my rows [12, 15, 20]."
    )
    assert result["status"] == "succeeded", result.get("error")
    assert len(bench.turns) == 1
    outcomes = bench.feedbacks[1:]
    assert [r["status"] for r in outcomes] == ["error" if error else "ok", "ok", "ok"], outcomes
    if error:
        assert outcomes[0]["error"]["code"] == "invalid_reference"
    # Host preparation precedes the first CLI callback.
    started = [
        d for _, k, d in bench.events if k == "tool_started" and d["tool"] != "research.context"
    ]
    assert [e["arguments"]["ids"] for e in started if e["tool"] == "variables.source"] == [
        ["grambank:" + feature]
    ]
    assert len({e["callback_id"] for e in started}) == 1
    assert len({e["invocation_id"] for e in started}) == 3
    batch = [
        d
        for _, k, d in bench.events
        if k == "decision" and d.get("callback_id") == started[0]["callback_id"]
    ]
    assert len(batch) == 3
    assert {d["model_call_id"] for d in batch} == {started[0]["model_call_id"]}
    with bench.service.database.session() as session:
        (run,) = session.scalars(
            select(CodeRunRow).where(CodeRunRow.research_id == bench.research["id"])
        )
        assert run.payload["stdout"].strip() == "3"


def test_edit_conflict_returns_the_new_source_before_any_further_change(bench):
    original = save_file(*bench.scope, "calc.py", text="x = 1\nprint(x)\n")

    async def drive(owner, call):
        await open_tools(
            call, ["code.workspace", "code.edit"], mode="research",
            target="Change x from 1 to 2 in calc.py", forbid=["compute"],
        )
        await call("code__workspace", action="read", name="calc.py")
        save_file(
            *bench.scope,
            "calc.py",
            base_revision=original["revision"],
            old_text="x = 1",
            new_text="x = 90",
        )
        await call("code__edit", name="calc.py", edits=[{"old_text": "x = 1", "new_text": "x = 2"}])
        await call("code__workspace", action="read", name="calc.py")
        return "A concurrent change was preserved."

    bench.drive = drive
    result = bench.execute("In calc.py change x from 1 to 2 without running it.")
    assert result["status"] == "succeeded", (result.get("error"), bench.feedbacks)
    assert len(bench.turns) == 1
    assert "stale_version" in str(bench.feedbacks[2])
    assert "x = 90" in str(bench.feedbacks[3])
    assert read_file(*bench.scope, "calc.py")["generation"] == 2
    assert read_file(*bench.scope, "calc.py")["text"] == "x = 90\nprint(x)\n"


def test_disconnect_after_calculation_does_not_resubmit_or_hide_the_run(bench):
    async def drive(owner, call):
        if len(bench.turns) > 1:
            await open_tools(call, ["code.list"], mode="read", target="Read the last result")
            await call("code__list")
            return "Recovered the previous run."
        await open_tools(call, ["code.execute"], mode="trial", target="Calculate 4 + 7 once")
        await call("code__execute", language="python", title="Original", code="print(4 + 7)")
        # Even an apparent lost thread cannot replay an already accepted call.
        raise ModelResponseError(
            "lost after commit",
            code="conversation_not_found",
            metrics={"codex_usage_incomplete": True},
        )

    bench.drive = drive
    result = bench.execute("Run a single test calculation of 4 + 7.")
    assert result["status"] == "failed" and len(bench.turns) == 1, result.get("error")
    with bench.service.database.session() as session:
        (row,) = session.scalars(
            select(CodeRunRow).where(CodeRunRow.research_id == bench.research["id"])
        )
        assert row.payload["status"] == "succeeded", row.payload["error"]
        assert row.payload["stdout"].strip() == "11"
        saved_id = row.id
        started, completed = [
            d
            for _, k, d in bench.events
            if k in {"tool_started", "tool_completed"} and d["tool"] == "code.execute"
        ]
        assert started["operation_id"] == completed["operation_id"] == row.operation_id
        assert started["model_call_id"] == completed["model_call_id"]
        assert any(
            k == "native_request" and d["callback_id"] == started["callback_id"]
            for _, k, d in bench.events
        )
    recovered = bench.execute("Only read the last result")
    assert recovered["status"] == "succeeded", recovered.get("error")
    assert "Original" in str(bench.feedbacks[-1])
    with bench.service.database.session() as session:
        assert session.scalars(
            select(CodeRunRow.id).where(CodeRunRow.research_id == bench.research["id"])
        ).all() == [saved_id]


def test_empty_padding_during_delivery_leaves_user_in_control(bench):
    async def drive(owner, call):
        raise ModelResponseError(
            "structural whitespace", code="provider_stalled_output",
            metrics={"codex_usage_incomplete": True},
        )

    bench.drive = drive
    result = bench.execute("Just summarize the results, please")
    assert result["status"] == "failed" and len(bench.turns) == 1
    assert "持续返回空白" in result["error"] and "继续" in result["error"]
    assert not bench.feedbacks


@pytest.mark.parametrize("ready,reason", [
    (False, "provider_error"), (True, "provider_connection"),
    (False, "provider_stalled_output"), (True, "provider_stalled_output"),
])
def test_connection_loss_during_background_handoff_keeps_exact_run_and_one_delivery(
    bench, ready, reason,
):
    from grammosaic.assistant.tasks import code_continuation
    from tests.fixtures.workspace import ManualExecutor

    worker = ManualExecutor()
    bench.service.numerical_executor = worker
    finished = []

    async def drive(owner, call):
        await open_tools(
            call, ["code.execute"], mode="trial", target="Run print(42) in the background"
        )
        await call(
            "code__execute",
            language="python",
            title="Background",
            code="print(42)",
            background=True,
        )
        if ready:
            finished.append(worker.run())
        raise ModelResponseError(
            "connection lost",
            code=reason,
            metrics={"codex_usage_incomplete": True},
        )

    bench.drive = drive
    result = bench.execute("Run print(42) as a background test and tell me the result.")
    assert result["status"] == "succeeded", (result.get("error"), bench.feedbacks)
    assert result["result"]["disposition"] == "wait_background"
    assert result["result"]["delivery"]["status"] == "partial"
    assert len(bench.turns) == 1
    if not ready:
        finished.append(worker.run())
    (run,) = finished
    assert run.stdout.strip() == "42" and not worker.jobs
    assert [
        item["id"] for item in result["result"]["delivery"]["items"] if item["state"] == "blocked"
    ] == ["pending:" + run.id]
    context = {"task_id": result["id"], "generation": result["generation"]}
    for _ in range(2):
        code_continuation._deliver(bench.runtime, bench.owner, bench.research["id"], context)
    with bench.service.database.session() as session:
        from grammosaic.storage.workspace import TaskRow

        (delivery,) = session.scalars(
            select(TaskRow).where(
                TaskRow.research_id == bench.research["id"], TaskRow.id != result["id"]
            )
        )
        assert delivery.payload["origin"] == "host_continuation"
        assert session.get(CodeRunRow, run.id).payload["continuation_task_id"] == delivery.id
