"""Reusable inert-queue owned action lab and deterministic production worker helpers."""

# ruff: noqa: F401,F811
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from grammosaic.app.research.action_contracts import ActionContext
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.types import Invocation
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.native import response
from tests.fixtures.workspace import clients, create, op


@pytest.fixture
def action_lab(clients, monkeypatch):
    a, b, config = clients
    research = create(a)
    o = SimpleNamespace(
        a=a,
        b=b,
        config=config,
        service=a.app.state.research,
        research=research,
        owner=a.get("/api/auth/me").json()["id"],
        root=f"/api/researches/{research['id']}",
        runtime=a.app.state.assistant,
        actions=a.app.state.actions,
    )
    o.submitted = []
    monkeypatch.setattr(o.runtime, "submit", lambda *args: o.submitted.append(args[-1]))
    o.action_root = f"/api/researches/{o.research['id']}/actions"
    yield o
    o.runtime.close()


def start(o, text="Suggest a grounded next step", **extra):
    r = o.service.get(o.owner, o.research["id"])
    return o.runtime.store.command(
        o.owner,
        r["id"],
        "start",
        StartTask(
            **op(
                expected_version=r["version"],
                question=text,
                references=extra.pop("references", []),
                **extra,
            )
        ),
    )


def tools(o, row):
    def emit(kind, data):
        return o.runtime.store.write(row["id"], row["generation"], kind, data)

    tool = DurableTools(o.runtime, row, row["generation"], emit)
    ctx = Invocation(
        o.owner,
        o.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
        references=row.get("references", []),
    )
    return tool, ctx


def call(o, row, name, **args):
    tool, ctx = tools(o, row)
    try:
        return tool.call(ctx, name, args)
    finally:
        tool.close()


def post(o, route, body):
    response = o.a.post(o.action_root + route, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def task(o, identity):
    return o.runtime.store.get(o.owner, o.research["id"], identity)


def finish(o, row):
    assert o.runtime.store.write(row["id"], row["generation"], "result", {}, status="succeeded")


def artifact(o, row, name):
    return next(
        v
        for v in o.runtime.store.artifacts(o.owner, o.research["id"], row["id"]).values()
        if v["tool"] == name and v["status"] == "ok"
    )


def run_script(o, row, decisions, *, purpose="choose_next_step", skills=None):
    """Full production worker with checkable synthetic decisions, not a real model test."""

    class Client:
        client = None

        async def respond(self, **args):
            value = response(decisions.pop(0)())
            return value, {"source": "synthetic_strict_response"}

        async def close(self):
            pass

    o.runtime.client_factory = Client
    o.runtime._execute(o.owner, o.research["id"], row)
    assert not decisions
    return task(o, row["id"])


def step(name, /, **args):
    return {"step": {"kind": "tool", "name": name, "arguments": args}}


def ask_step(action, target):
    return step(
        "research.ask",
        **op(
            question="What should we do next?",
            options=[
                {
                    "id": "next",
                    "label": action,
                    "reason": "Inspect the saved material",
                    "gaps": ["Substantive support requires review"],
                    "consequence": "Only the named action",
                    "action": action,
                    "target": target,
                }
            ],
        ),
    )


def choose(o, row, *, outcome="select", text=""):
    q = artifact(o, row, "research.ask")["data"]["value"]
    reply = post(
        o,
        "/choices",
        op(
            question_id=q["id"],
            outcome=outcome,
            option_id="next" if outcome == "select" else None,
            text=text,
        ),
    )
    return reply


def finish_review(runtime, child, *, concerns=None, status="succeeded"):
    output = dict(
        summary="Evidence checked.",
        actual_read_scope=["Original definition"],
        findings=["The measure concerns norms."],
        contrary_evidence=[],
        limitations=[],
        evidence_refs=[],
        requests=[],
        review_concerns=concerns or [],
    )
    runtime.store.write(
        child["id"],
        child["generation"],
        "result",
        {
            "worker_output": output,
            "disposition": "answer",
            "status": "answered",
        },
        status=status,
    )


def context(task):
    return ActionContext(task_id=task["id"], generation=task["generation"])


def no_runs(lab):
    with lab.service.database.session() as session:
        return (
            session.scalar(
                select(CodeRunRow.id).where(CodeRunRow.research_id == lab.research["id"])
            )
            is None
        )
