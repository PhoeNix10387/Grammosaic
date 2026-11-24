"""Explicit ESS orchestration around saved fits, without numerical work."""

import pytest

from grammosaic.app.relationships.contracts import StopJob
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationship_start import saved_workers
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def test_new_fit_does_not_schedule_ess(owned, monkeypatch):
    o = owned
    saved_workers(o, monkeypatch)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *args: None
    )
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "grammosaic.modeling.methods.local_ess_service.calculate_local_ess",
        lambda *args, **kwargs: pytest.fail("Fitting must not schedule an optional ESS"),
    )
    started = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
    ).json()
    o.service.work(started["job"]["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], started["job"]["id"])
    o.service.work(ready["run_job_id"], 1)
    run = o.service.job(o.owner, o.research["id"], ready["run_job_id"])
    assert run["status"] == "succeeded"
    assert run["result_handle"]
    assert run["ess_status"] == "not_computed"


@pytest.mark.parametrize("outcome", ["available", "failed", "stopped"])
def test_explicit_ess_uses_original_result_and_honors_stop(owned, monkeypatch, outcome):
    o = owned
    run_id = "saved-run"
    command = op(expected_generation=1)
    path = o.root + f"/jobs/{run_id}/ess"
    assert o.a.post(path, json=op(expected_generation=2)).status_code == 409
    queued = o.a.post(path, json=command)
    assert queued.status_code == 200
    job = queued.json()
    assert job["status"] == "succeeded" and job["ess_status"] == "running"
    assert o.a.post(path, json=command).json() == job
    assert len(o.service.executor.calls) == 1

    def calculate(input_directory, result_directory, **kwargs):
        assert input_directory == o.input_dir
        assert result_directory == o.run_dir
        assert kwargs["expected_input_id"] == o.input_id
        assert kwargs["expected_result_id"] == o.result_id
        assert not kwargs["stop_requested"]()
        if outcome == "failed":
            raise ValueError("Synthetic diagnostic failure")
        if outcome == "stopped":
            o.service.stop(o.owner, o.research["id"], run_id, StopJob(**op(expected_generation=1)))
            assert kwargs["stop_requested"]()
            raise InterruptedError("Stopped")

    monkeypatch.setattr(
        "grammosaic.modeling.methods.local_ess_service.calculate_local_ess", calculate
    )
    work, args = o.service.executor.calls[0]
    work(*args)
    job = o.service.job(o.owner, o.research["id"], run_id)
    assert job["status"] == "succeeded" and job["ess_status"] == outcome
    assert job["result_handle"] == "saved-result"
    assert bool(job["ess_error"]) == (outcome != "available")
    value = o.service.result(o.owner, o.research["id"], "saved-result", o.input_id, o.result_id)
    assert value["value"]["result_id"] == o.result_id
