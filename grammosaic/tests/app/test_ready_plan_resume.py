"""Restarting a saved method reuses its input; only new numerical work is queued."""

import pytest
from sqlalchemy import select

from grammosaic.app.storage import (
    PreparationRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
)
from grammosaic.research.objects import Material, SaveWorkspacePlan
from tests.fixtures.measurements import bind_frozen_preparation
from tests.fixtures.modeling.additive_owned import additive_owned as additive_owned  # noqa: F401
from tests.fixtures.requested_analysis import design_from_specification
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.mark.parametrize(
    "state",
    [
        "ready",
        "completed",
        "extra-candidate",
        "metadata-changed-during-read",
        "science-changed-during-read",
        "generation-changed",
    ],
)
def test_resume_keeps_original_input(additive_owned, monkeypatch, state):
    o = additive_owned
    research = o.service.research
    monkeypatch.setattr(research.evidence, "measurements", lambda *a: None)
    spec = o.plan["specification"]
    definition = design_from_specification(spec)
    definition.pop("scope")
    variables = [definition["y_id"], *[t["variable_id"] for t in definition["terms"]]]
    materials = [
        Material.model_validate(
            dict(
                id="material-" + v,
                name=v,
                measurement=dict(id=v, sha256="synthetic"),
                scope=dict(kind="language" if v == definition["y_id"] else "society"),
            )
        ).model_dump(mode="json")
        for v in variables
    ]
    with research.database.session() as session:
        record = research.owned(session, o.owner, o.research["id"])
        adopted_variables = o.reader.source.variables
        bind_frozen_preparation(
            session,
            record,
            session.get(PreparationRow, "preparation-job"),
            materials,
            {v.description.id: v.description for v in adopted_variables},
            {v.description.id: v.interpretations for v in adopted_variables},
        )
        record.payload = {**record.payload, "materials": materials}
        session.commit()
    plan = research.save_plan(
        o.owner,
        o.research["id"],
        SaveWorkspacePlan(
            **op(
                title="Saved method",
                variables=materials,
                definition=definition,
            )
        ),
    )
    with research.database.session() as session:
        record = research.owned(session, o.owner, o.research["id"])
        plan = {**plan, "analysis_plan_id": o.plan["id"], "preparation_job_id": "preparation-job"}
        research.replace_plan(record, plan)
        linked = session.get(RelationshipPlanRow, o.plan["id"])
        linked.payload = {**linked.payload, "workspace_plan": plan}
        if state == "extra-candidate":
            candidate = Material(
                id="material-unused",
                name="Unused candidate",
                measurement=dict(id="dplace:unused", sha256="synthetic"),
                scope=dict(kind="society"),
            ).model_dump(mode="json")
            record.payload = {**record.payload, "materials": [*materials, candidate]}
            plan = {**plan, "variables": [*materials, candidate], "version": plan["version"] + 1}
            research.replace_plan(record, plan)
        if state != "completed":
            session.delete(session.get(RelationshipResultRow, "saved-result"))
            session.delete(session.get(RelationshipJobRow, "saved-run"))
        session.commit()

    def no_reprepare(*a, **kw):
        pytest.fail("A saved input must not be rebuilt")

    monkeypatch.setattr(research.preparations, "create_in_session", no_reprepare)
    monkeypatch.setattr(o.service, "start_in_session", no_reprepare)
    # Delivery is inspected, not sent to a model.
    monkeypatch.setattr(research.actions.runtime, "submit", lambda *a: None)
    original = o.service.read_run_input

    def read(*a):
        value = original(*a)
        if state in {"metadata-changed-during-read", "science-changed-during-read"}:
            revised = {**definition}
            if state == "science-changed-during-read":
                revised["intercept_prior"] = {"center": 0.25, "sd": 1.5}
            saved = research.save_plan(
                o.owner,
                o.research["id"],
                SaveWorkspacePlan(
                    **op(
                        title="Renamed model",
                        expected_version=plan["version"],
                        variables=list(reversed(materials)),
                        definition=revised,
                    )
                ),
                plan["id"],
            )
            assert saved["version"] == plan["version"] + 1
            assert saved["preparation_job_id"] == plan["preparation_job_id"]
            if state == "metadata-changed-during-read":
                assert saved["analysis_plan_id"] == plan["analysis_plan_id"]
            else:
                assert saved["analysis_plan_id"] is None
        if state == "generation-changed":
            with research.database.session() as session:
                row = session.get(RelationshipJobRow, "input-job")
                row.generation += 1
                session.commit()
        return value

    monkeypatch.setattr(o.service, "read_run_input", read)
    command = op(expected_version=plan["version"])
    url = f"/api/researches/{o.research['id']}/plans/{plan['id']}/start"
    response = o.a.post(url, json=command)
    if state in {"science-changed-during-read", "generation-changed"}:
        assert response.status_code == 409, response.text
        assert not o.service.executor.calls
        return
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["job"]["kind"] == "run"
    assert result["job"]["input_job_id"] == "input-job"
    assert result["job"]["input_id"] == o.input_id
    assert result["plan"]["id"] == o.plan["id"]
    monkeypatch.setattr(o.service, "read_run_input", no_reprepare)
    assert o.a.post(url, json=command).json() == result
    assert len(o.service.executor.calls) == (0 if state == "completed" else 1)
    with research.database.session() as session:
        inputs = list(
            session.scalars(select(RelationshipJobRow).where(RelationshipJobRow.kind == "input"))
        )
        assert [j.id for j in inputs] == ["input-job"]
