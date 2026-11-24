"""Bounded saved-result deliveries retain the original document request, without fitting."""

import json

import pytest

from grammosaic.app.research.user_messages import read_user_message
from grammosaic.app.storage import TaskRow
from grammosaic.assistant.tasks.session import initialize_turn, new_turn
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.research.delegations import ResearchDelegation
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("deliverable", ["analysis_result", "model_comparison"])
@pytest.mark.parametrize("original", ["user", "host", "worker"])
def test_bounded_result_report_delivery_preserves_original_scope(
    clients, monkeypatch, deliverable, original
):
    client, _, _ = clients
    research = create(client)
    runtime = client.app.state.assistant
    service = runtime.store.service
    owner = client.get("/api/auth/me").json()["id"]
    request = "Read the saved work and save a stage report. Do not calculate anything new."
    source = runtime.store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question=request,
            )
        ),
    )
    runtime.store.write(source["id"], source["generation"], "progress", {}, status="succeeded")
    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        source_row = session.get(TaskRow, source["id"])
        message = read_user_message(session, source_row)
        if original == "worker":
            source_row.payload = {**source_row.payload, "worker": {"allow_computation": False}}
        delegation = ResearchDelegation(
            id="bounded-delivery",
            request=request,
            origin="user_message",
            message_event_id=message.event_id,
            source_task_id=source["id"],
            deliverable=deliverable,
            status="delivering",
            created_at="synthetic",
            updated_at="synthetic",
        )
        row = new_turn(
            session,
            record,
            owner=owner,
            question="Saved work is ready",
            resources=source["resources"],
            parent_id=source["id"],
            origin="host_continuation",
            extra={
                "background_delivery": True,
                "delegation_id": delegation.id,
                "delegated_request": message.model_dump(mode="json")
                if original != "host"
                else None,
            },
        )
        delegation.task_id = row.id
        record.payload = {**record.payload, "delegations": [delegation.model_dump(mode="json")]}
        initialize_turn(
            session, record, row, source="host_continuation", message="Saved work is ready"
        )
        task_id = row.id
        session.commit()
    def unexpected_review(*args, **kwargs):
        pytest.fail("A main-only turn started independent review")

    monkeypatch.setattr("grammosaic.assistant.tasks.reviewers.snapshot", unexpected_review)
    monkeypatch.setattr("grammosaic.assistant.tasks.reviewers.request_report", unexpected_review)
    calls = []

    class Reply:
        client = None

        async def respond(self, **kwargs):
            calls.append(kwargs)
            frame = current_frame(kwargs["input"])
            assert "complete=false" in frame["background_delivery_scope"]
            assert "research.worker.start" not in str(frame)
            assert "independent_reviews" not in frame
            if len(calls) == 1:
                return response(
                    {
                        "step": {
                            "kind": "tools",
                            "names": [
                                "workspace.read",
                                "workspace.report.generate",
                                "workspace.report.read",
                            ],
                        }
                    }
                ), {}
            outputs = {
                item["call_id"]: json.loads(item["output"])
                for item in kwargs["input"]
                if item.get("type") == "function_call_output"
            }
            if original != "user":
                assert any("workspace.report.generate" in str(value) for value in outputs.values())
                return response(
                    {
                        "step": {
                            "kind": "finish",
                            "disposition": "deliver",
                            "text": "Original saved work is available.",
                            "report": None,
                        }
                    }
                ), {}
            if len(calls) == 2:
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "workspace__read",
                            "call_id": "saved-work",
                            "arguments": "{}",
                        }
                    ]
                }, {}
            if len(calls) == 3:
                reference = outputs["saved-work"]["result_ref"]
                return {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "workspace__report__generate",
                            "call_id": "stage-report",
                            "arguments": json.dumps(
                                {
                                    "complete": False,
                                    "report": {
                                        "title": "Saved work stage report",
                                        "answer": {
                                            "text": (
                                                "The original work is saved; "
                                                "no new calculation is claimed."
                                            ),
                                            "basis": "inference",
                                            "qualification": "Only saved research state was read.",
                                            "evidence_refs": [reference],
                                        },
                                    },
                                }
                            ),
                        }
                    ]
                }, {}
            assert outputs["stage-report"]["status"] == "ok", outputs["stage-report"]
            report_id = outputs["stage-report"]["data"]["value"]["report_id"]
            if len(calls) in (4, 5):
                reading = len(calls) == 4
                return {"output": [{
                    "type": "function_call",
                    "name": "workspace__report__read" if reading else "workspace__report__generate",
                    "call_id": "read-body" if reading else "publish",
                    "arguments": json.dumps({"report_id": report_id, "reading": "body"}
                                            if reading else {"report_id": report_id, "complete": True}),
                }]}, {}
            assert outputs["publish"]["status"] == "ok", outputs["publish"]
            return response(
                {
                    "step": {
                        "kind": "finish",
                        "disposition": "deliver",
                        "text": "Stage report saved.",
                        "report": None,
                    }
                }
            ), {}

        async def close(self):
            pass

    runtime.client_factory = Reply
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    task = runtime.store.get(owner, research["id"], task_id)
    runtime._work(owner, research["id"], task)
    saved = runtime.store.get(owner, research["id"], task_id)
    assert saved["status"] == "succeeded", runtime.store.events(owner, research["id"], task_id)
    from grammosaic.app.reports import list_reports

    assert len(list_reports(service, owner, research["id"])) == (1 if original == "user" else 0)
    events = runtime.store.events(owner, research["id"], task_id)
    invoked = {e["data"]["tool"] for e in events if e["kind"] == "tool_started"}
    assert invoked <= {
        "research.context",
        "research.actions",
        "workspace.read",
        "workspace.report.generate",
        "workspace.report.read",
    }
