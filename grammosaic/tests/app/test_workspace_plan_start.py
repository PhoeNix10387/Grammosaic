"""Direct start uses saved intent and existing queues, without assistant messages."""

from types import SimpleNamespace

import pytest

from grammosaic.app.research.initial_analysis import resume
from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.research.objects import SaveWorkspacePlan
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import specification
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.relationships import ManualQueue
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.mark.parametrize(
    "state",
    [
        "ready",
        "new",
        "stop",
        "changed",
        "mismatch",
        "ready-stop",
        "delivery",
        "stop-restart",
        "auto-null",
        "title-change",
    ],
)
def test_direct_saved_plan_start(frozen, monkeypatch, state):
    f = frozen
    research = f.a.app.state.actions.research
    relationships = f.a.app.state.relationships
    relationships.executor = ManualQueue()
    monkeypatch.setattr(research.evidence, "measurements", lambda *a: None)
    dispatched = []
    monkeypatch.setattr(research.preparations, "dispatch", dispatched.append)
    materials = [
        {
            "id": "material-" + identity,
            "name": identity,
            "measurement": {"id": identity, "sha256": "synthetic"},
            "scope": {"kind": "language" if identity.startswith("grambank:") else "society"},
        }
        for identity in ("grambank:Y", "dplace:X")
    ]
    from grammosaic.research.objects import Material

    materials = [Material.model_validate(item).model_dump(mode="json") for item in materials]
    with research.database.session() as session:
        record = research.owned(session, f.owner, f.research["id"])
        record.payload = {**record.payload, "materials": materials}
        row = session.get(PreparationRow, f.payload["id"])
        row.payload = {
            **row.payload,
            "input": {
                **row.payload["input"],
                "measurements": [m["measurement"] for m in materials],
            },
        }
        from tests.fixtures.measurements import bind_frozen_preparation

        f.payload = bind_frozen_preparation(
            session,
            record,
            row,
            materials,
            f.reader.header.measurements,
            f.reader.header.interpretations,
        )
        session.commit()
    monkeypatch.setattr(
        research.preparations.assets,
        "ready",
        lambda: SimpleNamespace(
            variables=lambda identities: [
                v.description for v in f.source.variables if v.description.id in identities
            ]
        ),
    )
    definition = design_from_specification(specification())
    definition.pop("scope")
    plan = research.save_plan(
        f.owner,
        f.research["id"],
        SaveWorkspacePlan(
            **op(
                title="Saved direct intent",
                variables=materials,
                definition={
                    **definition,
                    **({"society_collection_id": None} if state == "auto-null" else {}),
                },
            )
        ),
    )
    with research.database.session() as session:
        record = research.owned(session, f.owner, f.research["id"])
        if state in {"ready", "mismatch", "ready-stop", "delivery"}:
            research.replace_plan(record, {**plan, "preparation_job_id": f.payload["id"]})
        if state == "mismatch":
            row = session.get(PreparationRow, f.payload["id"])
            row.payload = {**row.payload, "input": {**row.payload["input"], "variables": ["other"]}}
        session.commit()

    def create(session, owner, research_id, command):
        assert command.variables == ["grambank:Y", "dplace:X"]
        assert command.society_collection_id == (None if state == "auto-null" else "EA")
        row = session.get(PreparationRow, f.payload["id"])
        if state == "stop-restart" and dispatched:
            old = row
            row = PreparationRow(
                id="fresh-preparation",
                research_id=research_id,
                owner_id=owner,
                status="queued",
                generation=1,
                payload={**f.payload, "id": "fresh-preparation", "status": "queued"},
                binding={k: v for k, v in old.binding.items() if k in {"ordinary", "catalog"}},
            )
            session.add(row)
        else:
            row.status = "queued"
            row.payload = {
                **f.payload,
                "status": "queued",
                "input": {
                    **f.payload["input"],
                    "request_intent": {
                        "mode": "automatic" if state == "auto-null" else "explicit",
                        "society_collection_id": command.society_collection_id,
                    },
                },
            }
        return row.payload, True

    monkeypatch.setattr(research.preparations, "create_in_session", create)
    base = f"/api/researches/{f.research['id']}/plans/{plan['id']}/start"
    command = op(
        expected_version=plan["version"],
        **(
            {"operation_basis": {"reason": "Execute the selected interpretation"}}
            if state == "new"
            else {}
        ),
    )
    response = f.a.post(base, json=command)
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert receipt["preparation"]["analysis_requested"]
    if state == "auto-null":
        with research.database.session() as session:
            saved = research.plan_from_record(
                research.owned(session, f.owner, f.research["id"]), plan["id"]
            )
            row = session.get(PreparationRow, f.payload["id"])
            assert saved["definition"]["society_collection_id"] == "EA"
            assert saved["version"] == plan["version"] + 1
            assert row.binding["initial_analysis"]["definition"] == saved["definition"]
            assert row.binding["initial_analysis"]["workspace_plan_version"] == saved["version"]
            assert row.payload["input"]["request_intent"] == {
                "mode": "automatic",
                "society_collection_id": None,
            }

    assert f.a.post(base, json=command).json() == receipt
    with research.database.session() as session:
        delegation = session.get(ResearchRecord, f.research["id"]).payload["delegations"][-1]
        assert delegation["origin"] == "user_action"
        assert delegation["source_task_id"] is None and delegation["message_event_id"] is None
        assert delegation["deliverable"] == "analysis_result"
        if state == "new":
            from sqlalchemy import select

            from grammosaic.app.storage import MemoryRow

            reasons = list(
                session.scalars(select(MemoryRow).where(MemoryRow.research_id == f.research["id"]))
            )
            operation = next(
                item.payload["operation"] for item in reasons if item.payload.get("operation")
            )
            assert operation["name"] == "analysis_requested"
            assert operation["outcome"] == "submitted"
            assert operation["inputs"][0]["adoption"] == plan["variables"][0]["adoption"]
    assert f.a.post(base, json=op(expected_version=plan["version"])).status_code == 409
    if state in {"ready", "ready-stop", "delivery"}:
        assert receipt["job"]["run_requested"]
        assert len(relationships.executor.calls) == 1 and not dispatched
    else:
        assert len(dispatched) == 1 and not relationships.executor.calls
        if state in {"stop", "stop-restart"}:
            stopped = f.a.post(
                f"/api/researches/{f.research['id']}/delegations/{delegation['id']}/stop", json=op()
            )
            assert stopped.status_code == 200, stopped.text
        with research.database.session() as session:
            row = session.get(PreparationRow, f.payload["id"])
            if state not in {"stop", "stop-restart"}:
                row.status = "ready"
                row.payload = {**row.payload, "status": "ready"}
            if state in {"changed", "title-change"}:
                record = research.owned(session, f.owner, f.research["id"])
                current = research.plan_from_record(record, plan["id"])
                research.replace_plan(
                    record,
                    {
                        **current,
                        "version": current["version"] + 1,
                        **(
                            {"title": "Renamed"}
                            if state == "title-change"
                            else {
                                "definition": {
                                    **current["definition"],
                                    "intercept_prior": {"center": 0.3, "sd": 1.5},
                                }
                            }
                        ),
                    },
                )
            session.commit()
        resume(research.actions, f.payload["id"], 1)
        assert len(relationships.executor.calls) == (
            0 if state in {"stop", "stop-restart", "changed"} else 1
        )
    if state == "stop-restart":
        restarted = f.a.post(base, json=op(expected_version=plan["version"]))
        assert restarted.status_code == 200, restarted.text
        assert restarted.json()["preparation"]["id"] == "fresh-preparation"
        assert len(dispatched) == 2
        assert f.a.post(base, json=command).json() == receipt
        with research.database.session() as session:
            old = session.get(PreparationRow, f.payload["id"])
            assert old.status == "stopped" and old.payload["analysis_stopped"]
            assert (
                research.plan_from_record(
                    research.owned(session, f.owner, f.research["id"]), plan["id"]
                )["preparation_job_id"]
                == "fresh-preparation"
            )
        resume(research.actions, f.payload["id"], 1)
        assert not relationships.executor.calls
    if state == "auto-null":
        stopped = f.a.post(
            f"/api/researches/{f.research['id']}/delegations/{delegation['id']}/stop", json=op()
        )
        assert stopped.status_code == 200, stopped.text
        restarted = f.a.post(base, json=op(expected_version=plan["version"] + 1))
        assert restarted.status_code == 200, restarted.text
        assert restarted.json()["preparation"]["id"] == f.payload["id"]
        assert len(dispatched) == 1 and len(relationships.executor.calls) == 2
        assert f.a.post(base, json=command).json() == receipt
    if state == "ready-stop":
        stopped = f.a.post(
            f"/api/researches/{f.research['id']}/delegations/{delegation['id']}/stop", json=op()
        )
        assert stopped.status_code == 200, stopped.text
        assert (
            relationships.job(f.owner, f.research["id"], receipt["job"]["id"])["status"]
            == "stopped"
        )
    if state == "delivery":
        from grammosaic.app.storage import RelationshipJobRow
        from grammosaic.research.delegations import feedback, put

        submitted = []
        monkeypatch.setattr(research.actions.runtime, "submit", lambda *a: submitted.append(a[-1]))
        with research.database.session() as session:
            record = research.owned(session, f.owner, f.research["id"])
            put(
                record,
                {**delegation, "waiting": {"kind": "run", "id": "saved-run", "generation": 1}},
            )
            session.add(
                RelationshipJobRow(
                    id="saved-run",
                    research_id=f.research["id"],
                    plan_id=receipt["plan"]["id"],
                    kind="run",
                    status="succeeded",
                    generation=1,
                    binding={"delegation_id": delegation["id"]},
                    payload={
                        "result_handle": "saved-result",
                        "input_id": "saved-input",
                        "content_result_id": "content",
                    },
                )
            )
            session.commit()
        feedback(research, "run", "saved-run", 1)
        assert len(submitted) == 1 and submitted[0]["background_delivery"]
        with research.database.session() as session:
            delivered = research.owned(session, f.owner, f.research["id"]).payload["delegations"][
                -1
            ]
            assert delivered["status"] == "delivering"
            assert delivered["result"]["input_id"] == "saved-input"
            assert delivered["source_task_id"] is None and delivered["message_event_id"] is None
    resume(research.actions, f.payload["id"], 1)
    assert len(relationships.executor.calls) <= (2 if state == "auto-null" else 1)
    directory = research.get(f.owner, f.research["id"])["analyses"]
    assert len(directory) == 1 and directory[0]["workspace_plan_ids"] == [plan["id"]]
    actual = relationships.plans(f.owner, f.research["id"])
    assert set(directory[0]["relationship_plan_ids"]) == {item["id"] for item in actual}
    if actual:
        before = actual[0]
        current = research.plan(f.owner, f.research["id"], plan["id"])
        research.save_plan(
            f.owner,
            f.research["id"],
            SaveWorkspacePlan(
                **op(
                    expected_version=current["version"],
                    title="Edited after actual start",
                    variables=current["variables"],
                    definition=current["definition"],
                )
            ),
            plan["id"],
        )
        assert relationships.plan(f.owner, f.research["id"], before["id"]) == before
        assert research.get(f.owner, f.research["id"])["analyses"] == directory
