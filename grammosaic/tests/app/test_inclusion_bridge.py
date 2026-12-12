"""Shared queue, ownership and saved inclusion reads without numerical execution."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import RelationshipJobRow, RelationshipPlanRow
from grammosaic.modeling.methods import inclusion_predictive, inclusion_service
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import ready_input
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def setup(f, saved, monkeypatch):
    _, parent = ready_input(f, saved)
    service = f.a.app.state.inclusions

    def open_context(path):
        assert path == f.catalog.directory
        return f.catalog

    monkeypatch.setattr("grammosaic.app.relationships.inclusion.open_analysis_context", open_context)
    # Hold the normal executor; tests invoke the queued job deterministically.
    monkeypatch.setattr(service.relationships, "dispatch", lambda job: None)
    command = op(
        relationship_input_job_id=parent["id"],
        relationship_input_id=parent["input_id"],
        predictive=False,
    )
    base = f"/api/researches/{f.research['id']}/inclusions"
    return service, command, base


def test_start_receipt_stop_and_no_late_result(frozen, saved, monkeypatch):
    f = frozen
    service, command, base = setup(f, saved, monkeypatch)
    assert f.b.post(base + "/start", json=command).status_code == 404
    response = f.a.post(base + "/start", json=command)
    assert response.status_code == 200, response.text
    job = response.json()
    assert job["kind"] == "inclusion" and job["status"] == "queued"
    assert f.a.post(base + "/start", json=command).json() == job
    assert (
        f.a.post(
            base + "/start", json=op(**{k: v for k, v in command.items() if k != "operation_id"})
        ).status_code
        == 409
    )

    def stop_while_prepare(*args, **kwargs):
        stopped = f.a.post(
            f"/api/researches/{f.research['id']}/relationships/jobs/{job['id']}/stop",
            json=op(expected_generation=1),
        )
        assert stopped.status_code == 200
        return SimpleNamespace(input_id="late-input")

    monkeypatch.setattr(inclusion_service, "prepare_inclusion_saved", stop_while_prepare)
    monkeypatch.setattr(
        inclusion_service,
        "fit_inclusion_saved",
        lambda *a, **k: pytest.fail("Stopped job must not fit"),
    )
    service.work(job["id"], 1)
    status = service.relationships.job(f.owner, f.research["id"], job["id"])
    assert status["status"] == "stopped" and status["inclusion_input_id"] is None
    assert status["content_result_id"] is None


def test_read_checks_owner_identity_and_stop_before_return(frozen, saved, monkeypatch):
    f = frozen
    service, command, base = setup(f, saved, monkeypatch)
    job = f.a.post(base + "/start", json=command).json()
    with service.database.session() as session:
        row = session.get(RelationshipJobRow, job["id"])
        row.status = "succeeded"
        row.payload = {
            **row.payload,
            "status": "succeeded",
            "inclusion_input_id": "i",
            "content_result_id": "r",
        }
        row.binding = {
            **row.binding,
            "inclusion_input_directory": "synthetic",
            "inclusion_result_directory": "synthetic",
        }
        session.commit()
    body = dict(
        inclusion_input_id="i",
        content_result_id="r",
        location=dict(input_id="i", result_id="r", artifact="result", pointer="/"),
    )
    monkeypatch.setattr(
        inclusion_service, "open_inclusion", lambda *a, **k: pytest.fail("Permission first")
    )
    assert f.b.post(base + f"/{job['id']}/source", json=body).status_code == 404
    assert (
        f.a.post(
            base + f"/{job['id']}/source", json={**body, "inclusion_input_id": "other"}
        ).status_code
        == 409
    )

    expected = {"original": 0, "unknown": None}
    reader = SimpleNamespace(read_location=lambda loc: deepcopy(expected))
    monkeypatch.setattr(inclusion_service, "open_inclusion", lambda *a, **k: reader)
    response = f.a.post(base + f"/{job['id']}/source", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["value"] == expected

    def changed(loc):
        with service.database.session() as session:
            row = session.get(RelationshipJobRow, job["id"])
            row.status = "stopped"
            row.generation += 1
            session.commit()
        return expected

    reader.read_location = changed
    assert f.a.post(base + f"/{job['id']}/source", json=body).status_code == 409


def test_predictive_only_job_never_prepares_or_fits(frozen, saved, monkeypatch):
    f = frozen
    service, command, base = setup(f, saved, monkeypatch)
    job = f.a.post(base + "/start", json=command).json()
    with service.database.session() as session:
        row = session.get(RelationshipJobRow, job["id"])
        row.status = "succeeded"
        row.payload = {
            **row.payload,
            "status": "succeeded",
            "inclusion_input_id": "i",
            "content_result_id": "r",
        }
        row.binding = {
            **row.binding,
            "inclusion_input_directory": "synthetic",
            "inclusion_result_directory": "synthetic",
        }
        session.commit()
    body = op(inclusion_input_id="i", content_result_id="r", kind="posterior")
    response = f.a.post(base + f"/{job['id']}/predictive/start", json=body)
    assert response.status_code == 200, response.text
    check_job = response.json()
    assert f.a.post(base + f"/{job['id']}/predictive/start", json=body).json() == check_job
    monkeypatch.setattr(
        inclusion_service, "prepare_inclusion_saved", lambda *a, **k: pytest.fail("No preparation")
    )
    monkeypatch.setattr(
        inclusion_service, "fit_inclusion_saved", lambda *a, **k: pytest.fail("No fit")
    )
    calls = []
    monkeypatch.setattr(
        inclusion_predictive, "calculate_inclusion_predictive", lambda *a, **k: calls.append(k)
    )
    service.work(check_job["id"], 1)
    assert [x["kind"] for x in calls] == ["posterior"]
    assert calls[0]["expected_input_id"] == "i" and calls[0]["expected_result_id"] == "r"
    assert calls[0]["catalog"] is f.catalog
    completed = service.relationships.job(f.owner, f.research["id"], check_job["id"])
    assert completed["status"] == "succeeded"
    assert completed["predictive"]["posterior"] == "available"


def test_inclusion_keeps_original_input_after_plan_edit_and_distinguishes_priors(
    frozen, saved, monkeypatch
):
    f = frozen
    service, command, base = setup(f, saved, monkeypatch)
    first = f.a.post(base + "/start", json=command)
    assert first.status_code == 200, first.text
    job = first.json()
    with service.database.session() as session:
        plan = session.get(RelationshipPlanRow, job["plan_id"])
        plan.revision = 2
        plan.payload = {**plan.payload, "revision": 2}
        row = session.get(RelationshipJobRow, job["id"])
        row.status = "running"
        session.commit()
    service._progress(job["id"], 1, inclusion_input_id="original-inclusion")
    altered = {**command, **op(), "y_prior": {"center": 0.5, "sd": 2}}
    alternative = f.a.post(base + "/start", json=altered)
    assert alternative.status_code == 200, alternative.text
    with service.database.session() as session:
        for identity in (job["id"], alternative.json()["id"]):
            row = session.get(RelationshipJobRow, identity)
            assert row.binding["plan"]["revision"] == 1
            assert row.payload["input_id"] == command["relationship_input_id"]
