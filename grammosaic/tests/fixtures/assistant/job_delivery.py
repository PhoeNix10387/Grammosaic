"""Isolated assistant turns with controllable completion and delivery order."""

from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.code_continuation import install
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.code import CodeRun
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.storage.workspace import CodeRunRow, ResearchRecord, TaskRow
from tests.fixtures.workspace import ManualExecutor, create


@pytest.fixture
def continuation(clients, monkeypatch, request):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    pool = ManualExecutor()
    monkeypatch.setattr(runtime.turns, "pool", pool)
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=research["version"],
            origin=getattr(request, "param", "user"),
            question="Inspect the existing synthetic table and explain the requested chart.",
        ),
    )
    context = {"task_id": source["id"], "generation": source["generation"]}
    install(runtime)

    runs = []

    def status(value):
        with service.database.session() as session:
            row = session.get(TaskRow, source["id"])
            row.status = value
            if value == "succeeded":
                row.payload = {
                    **row.payload,
                    "result": {
                        "disposition": "wait_background",
                        "delivery": {
                            "status": "partial",
                            "items": [{"id": "pending:" + i, "state": "blocked"} for i in runs],
                        },
                    },
                }
            session.commit()

    def run(value="succeeded"):
        identity = uuid4().hex
        item = CodeRun(
            id=identity,
            research_id=research["id"],
            operation_id=identity,
            title="Synthetic saved calculation",
            language="python",
            code="pass",
            background=True,
            status=value,
            created_at=utc_now_iso(),
            error="large saved failure" * 100 if value == "failed" else None,
        )
        with service.database.session() as session:
            session.add(
                CodeRunRow(
                    id=identity,
                    research_id=research["id"],
                    operation_id=identity,
                    payload={**item.model_dump(mode="json"), "task_context": context},
                )
            )
            session.commit()
        runs.append(identity)
        return identity

    return runtime, service, owner, research, source, context, pool, submitted, status, run


def research_scope(continuation):
    runtime, service, owner, research, source, context, *_ = continuation
    with service.database.session() as session:
        value = ResearchDelegation(
            id=uuid4().hex,
            request=source["question"],
            origin="user_message",
            status="active",
            task_id=source["id"],
            source_task_id=source["id"],
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        ).model_dump(mode="json")
        row = session.get(TaskRow, source["id"])
        row.payload = {**row.payload, "delegation_id": value["id"]}
        record = session.get(ResearchRecord, research["id"])
        record.payload = {**record.payload, "delegations": [value]}
        session.commit()
    return value
