"""Ready continuation with an existing miniature wide table, never preparation or fitting."""

# ruff: noqa: F811
import json

import pytest
from sqlalchemy import select

from grammosaic.app.storage import EventRow, PreparationRow, ResearchRecord
from grammosaic.assistant.tools.handlers.variables import VariablesTools
from grammosaic.research.delegations import (
    StartResearchDelegation,
    begin,
    control,
    feedback,
    start_research,
)
from grammosaic.research.materials import derive_scope, material_for
from grammosaic.research.objects import Operation, WorkspacePlan
from tests.fixtures.assistant.frozen_reviews import frozen  # noqa: F401
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.assistant.relationships import install_synthetic_measurements
from tests.fixtures.workspace import clients, op  # noqa: F401


@pytest.mark.parametrize(
    "scope", ["original", "host_only", "worker", "changed_text", "no_delivery"]
)
def test_background_report_scope_requires_real_original_request(clients, scope):
    from types import SimpleNamespace

    from grammosaic.app.research.user_messages import read_user_message
    from grammosaic.app.storage import TaskRow
    from grammosaic.assistant.tasks.autoresearch import background_report_request
    from grammosaic.assistant.tasks.execution import DurableTools
    from grammosaic.assistant.tasks.session import new_turn
    from grammosaic.assistant.tasks.store import StartTask
    from grammosaic.assistant.tools.types import ToolFailure
    from grammosaic.errors import ConflictError
    from tests.fixtures.workspace import create

    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="Prepare materials and save a stage report; no fit.",
            )
        ),
    )
    with service.database.session() as session:
        source_row = session.get(TaskRow, source["id"])
        original = read_user_message(session, source_row)
        request = original.model_dump(mode="json")
        if scope == "changed_text":
            request["text"] = "Host-authored replacement request"
        if scope == "worker":
            source_row.payload = {**source_row.payload, "worker": {"allow_computation": False}}
        record = service.owned(session, owner, research["id"])
        continuation = new_turn(
            session,
            record,
            owner=owner,
            question="Prepared data ready",
            resources={},
            parent_id=source["id"],
            origin="host_continuation",
            extra={
                "background_delivery": scope != "no_delivery",
                "preparation_overview": None
                if scope == "no_delivery"
                else {"preparation_job_id": "saved"},
                "delegated_request": None if scope == "host_only" else request,
            },
        )
        session.commit()
        ctx = SimpleNamespace(
            owner=owner,
            research_id=research["id"],
            task_id=continuation.id,
            task_generation=continuation.generation,
        )
    if scope == "changed_text":
        with pytest.raises(ConflictError, match="原始用户消息"):
            background_report_request(service, ctx)
    else:
        result = background_report_request(service, ctx)
        assert (result == original) if scope == "original" else result is None

    if scope == "no_delivery":
        return  # Ordinary local work retains its original tool scope.

    # The inherited document permission never opens other writes or final
    # research completion, including for a genuine originating user request.
    tools = object.__new__(DurableTools)
    tools.service = service
    tools.row = {
        "background_delivery": True,
        "preparation_overview": {"preparation_job_id": "saved"},
    }
    tools.check = lambda ctx: None
    tools.comparison_delivery = None
    tools.tools = {
        name: SimpleNamespace(effect="workspace_write")
        for name in (
            "code.execute",
            "materials.transform",
            "workspace.report.generate",
        )
    }
    for name, arguments in [
        ("code.execute", {}),
        ("materials.transform", {}),
        ("workspace.report.generate", {"complete": True}),
    ]:
        with pytest.raises(ToolFailure, match="Background delivery"):
            tools.call(ctx, name, arguments)
    if scope in {"host_only", "worker", "no_delivery"}:
        with pytest.raises(ToolFailure, match="Background delivery"):
            tools.call(ctx, "workspace.report.generate", {"complete": False})


@pytest.mark.parametrize("change", ["observed", "during_call", "generation", "status", "failed"])
def test_mandate_receives_only_the_background_notice_in_its_model_request(
    frozen, monkeypatch, change
):
    f = frozen
    runtime = f.a.app.state.assistant
    service = runtime.store.service
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args[-1]))
    research_id = f.research["id"]
    delegation = start_research(
        service,
        f.owner,
        research_id,
        StartResearchDelegation(**op(request="Explain the prepared sample without fitting.")),
    )["delegations"][0]
    source = submitted.pop()
    preparation_id = f.payload["id"]

    def update(status, generation):
        with runtime.store.database.session() as session:
            row = session.get(PreparationRow, preparation_id)
            row.status, row.generation = status, generation
            row.payload = {**row.payload, "status": status, "generation": generation}
            row.binding = {**row.binding, "delegation_id": delegation["id"]}
            session.commit()
        if status != "running":
            feedback(service, "preparation", preparation_id, generation)

    def notice():
        with runtime.store.database.session() as session:
            return session.get(PreparationRow, preparation_id).binding["background_notice"]

    update("running" if change == "during_call" else "ready", 1)
    assert submitted == []
    seen = []
    finished = {
        "step": {
            "kind": "finish",
            "disposition": "answer",
            "report": {"text": "Prepared sample discussion."},
        }
    }

    class Reply:
        client = None

        async def respond(self, **kwargs):
            (work,) = current_frame(kwargs["input"])["current_work"]["background_status"]
            seen.append((work["id"], work["status"], work["generation"]))
            if change == "failed":
                if len(seen) == 1:
                    return response({"step": {"kind": "tools", "names": ["analysis.job"]}}), {}
                assert notice()["delivered_task_id"] == source["id"]
                raise RuntimeError("Synthetic model failure after receiving the notice")
            if change == "during_call":
                update("ready", 1)
            if change == "generation":
                update("ready", 2)
            if change == "status":
                update("failed", 1)
            return response(finished), {}

        async def close(self):
            pass

    runtime.client_factory = Reply
    runtime._work(f.owner, research_id, source)
    saved = runtime.store.get(f.owner, research_id, source["id"])
    errors = [
        event["data"]
        for event in runtime.store.events(f.owner, research_id, source["id"])
        if event["kind"] == "error"
    ]
    assert saved["status"] == ("failed" if change == "failed" else "succeeded"), errors
    assert seen == [(preparation_id, "running" if change == "during_call" else "ready", 1)] * (
        2 if change == "failed" else 1
    )
    if change in {"observed", "failed"}:
        assert submitted == []
        assert notice() == {
            "delegation_id": delegation["id"],
            "generation": 1,
            "pending": False,
            "delivered_task_id": source["id"],
        }
    else:
        (child,) = submitted
        assert child["parent_id"] == source["id"]
        state = json.loads(child["question"].splitlines()[-1])
        assert state["id"] == preparation_id
        assert state["generation"] == (2 if change == "generation" else 1)
        assert state["status"] == ("failed" if change == "status" else "ready")
        assert notice()["delivered_task_id"] == child["id"]

    if change == "failed":
        assert errors[-1]["diagnostic"] == "Synthetic model failure after receiving the notice"
        control(service, f.owner, research_id, delegation["id"], Operation(**op()), resume=True)
        recovery = submitted.pop()

        class Recovery(Reply):
            async def respond(self, **kwargs):
                (work,) = current_frame(kwargs["input"])["current_work"]["background_status"]
                assert (work["id"], work["status"], work["generation"]) == (
                    preparation_id,
                    "ready",
                    1,
                )
                return response(finished), {}

        runtime.client_factory = Recovery
        runtime._work(f.owner, research_id, recovery)
        assert runtime.store.get(f.owner, research_id, recovery["id"])["status"] == "succeeded"
        assert notice()["delivered_task_id"] == recovery["id"]
        assert submitted == []


@pytest.mark.parametrize("failed,report_requested", [(False, False), (True, False), (False, True)])
def test_ready_runs_only_description_and_retains_facts(
    frozen, monkeypatch, failed, report_requested
):
    f = frozen
    runtime = f.a.app.state.assistant
    calls = []
    measurements = install_synthetic_measurements(
        runtime.store.service.evidence, f.reader, monkeypatch
    )
    materials = [
        material_for(
            {
                "measurement": measurements[identity],
                "name": identity,
                "scope": {"kind": "language" if identity.startswith("grambank:") else "society"},
            }
        )
        for identity in f.payload["input"]["variables"]
    ]

    def read_definitions(self, ctx, arguments):
        pytest.fail("Prepared overview must not reread current source definitions")

    monkeypatch.setattr(VariablesTools, "read_variables", read_definitions)

    class Reply:
        client = None

        async def respond(self, **kwargs):
            calls.append(kwargs)
            assert kwargs["name"] == "research_step"
            body = next(
                json.loads(m["content"])
                for m in kwargs["input"]
                if m.get("role") == "developer" and "preparation_overview" in m.get("content", "")
            )
            overview = body["preparation_overview"]
            assert overview["response_variable_id"] == "grambank:Y"
            assert overview["predictor_variable_ids"] == ["dplace:X"]
            assert "variable_definitions" not in overview
            assert overview["wide_schema"]["status"] == "ok"
            if len(calls) == 1:
                available = {tool["name"] for tool in kwargs["tools"]}
                assert {"analysis__job", "data__wide_page"} <= available
                assert not {"code__read", "analysis__result", "workspace__report__read"} & available
                names = ["data.wide_page"]
                if report_requested:
                    names += [
                        "workspace.report.generate",
                        "workspace.report.read",
                        "data.wide_measurement",
                    ]
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "tools",
                            "call_id": "overview-tools",
                            "arguments": json.dumps({"names": names}),
                        }
                    ]
                }, {}
            if len(calls) == 2:
                reads = [
                    {
                        "type": "function_call",
                        "name": "data__wide_page",
                        "call_id": "overview-page",
                        "arguments": json.dumps(
                            {"preparation_job_id": f.payload["id"], "limit": 1}
                        ),
                    },
                ]
                if report_requested:
                    summary_ref = overview["wide_summary"]["result_ref"]
                    reads.append(
                        {
                            "type": "function_call",
                            "name": "data__wide_measurement",
                            "call_id": "prepared-measurement",
                            "arguments": json.dumps(
                                {
                                    "preparation_job_id": f.payload["id"],
                                    "variable_id": "grambank:Y",
                                }
                            ),
                        }
                    )
                    reads.append(
                        {
                            "type": "function_call",
                            "name": "workspace__report__generate",
                            "call_id": "stage-report",
                            "arguments": json.dumps(
                                {
                                    "complete": False,
                                    "report": {
                                        "title": "Prepared materials and sample",
                                        "answer": {
                                            "text": (
                                                "Prepared sample only; no fit or association claim."
                                            ),
                                            "basis": "inference",
                                            "qualification": (
                                                "Prepared data only; no model was fitted."
                                            ),
                                            "evidence_refs": [summary_ref],
                                        },
                                    },
                                }
                            ),
                        }
                    )
                return {"output": reads}, {}
            outputs = {
                item["call_id"]: json.loads(item["output"])
                for item in kwargs["input"]
                if item.get("type") == "function_call_output"
            }
            assert outputs["overview-page"]["status"] == "ok"
            if report_requested and len(calls) == 3:
                assert outputs["prepared-measurement"]["status"] == "ok"
                assert outputs["stage-report"]["status"] == "ok", outputs["stage-report"]
                report_id = outputs["stage-report"]["data"]["value"]["report_id"]
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "workspace__report__read",
                            "call_id": "saved-stage-report",
                            "arguments": json.dumps({"report_id": report_id}),
                        }
                    ]
                }, {}
            if report_requested:
                assert outputs["saved-stage-report"]["status"] == "ok"
                if len(calls) == 4:
                    return {"output": [{
                        "type": "function_call", "name": "workspace__report__generate",
                        "call_id": "published", "arguments": json.dumps({
                            "complete": True,
                            "report_id": outputs["stage-report"]["data"]["value"]["report_id"],
                        }),
                    }]}, {}
                assert outputs["published"]["status"] == "ok", outputs["published"]
            if failed:
                raise RuntimeError("Synthetic description failure")
            return {
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "替身回复：原资料可读取，入模状态尚未核定。",
                            }
                        ],
                    }
                ]
            }, {}

        async def close(self):
            pass

    runtime.client_factory = Reply
    source_id = None
    if report_requested:
        from grammosaic.assistant.tasks.store import StartTask

        source = runtime.store.command(
            f.owner,
            f.research["id"],
            "start",
            StartTask(
                **op(
                    expected_version=f.research["version"],
                    question="Prepare the materials, then save a sample-stage report. Do not fit.",
                )
            ),
        )
        source_id = source["id"]
        runtime.store.write(source_id, source["generation"], "progress", {}, status="succeeded")
    # The fixture is already saved. Install its confirmed selection, not new source data.
    with runtime.store.database.session() as session:
        from grammosaic.app.research.user_messages import read_user_message
        from grammosaic.app.storage import TaskRow

        research = session.get(ResearchRecord, f.research["id"])
        source = session.get(TaskRow, source_id) if source_id else None
        plan = WorkspacePlan(
            id="overview-plan",
            version=1,
            variables=materials,
            scope=derive_scope(materials),
            definition={"y_id": "grambank:Y", "society_collection_id": "EA"},
            preparation_job_id=f.payload["id"],
        ).model_dump(mode="json")
        research.payload = {
            **research.payload,
            "plans": [plan],
            "materials": materials,
            "bag": [item["id"] for item in materials],
        }
        from tests.fixtures.measurements import adopt_frozen_materials

        adopt_frozen_materials(
            session,
            research,
            materials,
            f.reader.header.measurements,
            f.reader.header.interpretations,
        )
        # The editable plan refers to those same adopted materials.
        plan["variables"] = materials
        research.payload = {**research.payload, "plans": [plan]}
        delegation = begin(
            session,
            research,
            plan,
            session.get(PreparationRow, f.payload["id"]),
            "preparation",
            source=source,
            message=read_user_message(session, source) if source is not None else None,
            deliverable="preparation_overview",
        )
        session.commit()
    submitted = []
    monkeypatch.setattr(runtime, "submit", lambda *args: submitted.append(args))
    feedback(runtime.store.service, "preparation", f.payload["id"], 1)
    assert len(submitted) == 1
    assert not calls
    owner, research_id, task = submitted[0]
    assert task["delegation_id"] == delegation["id"]
    assert task["background_delivery"] is True
    runtime._work(owner, research_id, task)
    saved = runtime.store.get(owner, research_id, task["id"])
    assert saved["status"] == ("failed" if failed else "succeeded"), json.dumps(
        [
            event
            for event in runtime.store.events(owner, research_id, task["id"])
            if event["kind"] in {"error", "model_failed"}
        ],
        ensure_ascii=False,
    )
    assert len(calls) == (5 if report_requested else 3)
    assert saved["partial_data_overview"]["wide_summary"]["status"] == "ok"
    with runtime.store.database.session() as session:
        events = list(session.scalars(select(EventRow).where(EventRow.task_id == task["id"])))
        shared = session.get(ResearchRecord, research_id).payload["delegations"][0]
        expected_status = "failed" if failed else "completed"
        assert shared["status"] == expected_status
    reads = [e.payload["data"]["tool"] for e in events if e.payload["kind"] == "tool_started"]
    assert reads[:3] == ["data.wide_schema", "data.wide_summary", "data.availability"]
    assert set(reads[3:]) <= {
        "research.context",
        "research.actions",
        "data.wide_page",
        *(
            {"workspace.report.generate", "workspace.report.read", "data.wide_measurement"}
            if report_requested
            else set()
        ),
    }
    if report_requested:
        from grammosaic.app.reports import list_reports, read_report

        (report,) = list_reports(runtime.store.service, owner, research_id)
        assert report.publication == "published"
        assert not saved["result"].get("report_review_wait")
        assert [r.id for r in list_reports(runtime.store.service, owner, research_id, include_drafts=False)] == [report.id]
        document = read_report(runtime.store.service, owner, research_id, report.id)
        assert document.materials.evidence[0].tool == "data.wide_summary"
        assert "no fit or association claim" in document.html
    overview = saved["partial_data_overview"]
    assert "variable_definitions" not in overview
    assert "variables.read" not in reads
    assert f.service.preparations.get(owner, research_id, f.payload["id"])["status"] == "ready"
    if not failed and not report_requested:
        assert saved["result"]["delivery"]["status"] == "complete"
        assert saved["result"]["text"] == "替身回复：原资料可读取，入模状态尚未核定。"
