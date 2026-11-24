"""New-run checks use original targets and survive one failed diagnostic; no R work."""

import json

import pytest

from grammosaic.app.relationships.contracts import StopJob
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationship_start import saved_workers
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


@pytest.fixture(autouse=True)
def synthetic_probability_output(monkeypatch):
    # These checks exercise predictive scheduling, not conditional-probability sampling.
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *args, **kwargs: None,
    )


@pytest.mark.parametrize("outcome", ["available", "failed", "stopped"])
def test_run_predictive_checks_keep_targets_and_stop(owned, monkeypatch, outcome):
    o = owned
    saved_workers(o, monkeypatch)
    monkeypatch.setattr(o.service, "calculate_ess", lambda *args: None)
    started = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
    ).json()
    o.service.work(started["job"]["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], started["job"]["id"])
    run_id = ready["run_job_id"]
    request = o.service.job(o.owner, o.research["id"], run_id)["predictive"]
    assert request["draws"] == 300 and request["seed"] == 20261013
    calls = []

    def calculate(source, output, **kwargs):
        kind = kwargs["kind"]
        calls.append(kind)
        assert kwargs["expected_input_id"] == o.input_id
        assert (kwargs["draws"], kwargs["seed"]) == (300 if kind == "prior" else None, 20261013)
        assert kwargs["stop_requested"]() is False
        assert o.service.job(o.owner, o.research["id"], run_id)["predictive"][kind] == "running"
        output.mkdir(parents=True)
        (output / "request.json").write_text(
            json.dumps(
                {
                    "kind": kind,
                    "expected_input_id": o.input_id,
                    "expected_result_id": kwargs["expected_result_id"],
                    "result_directory": str(kwargs["result_directory"].resolve())
                    if kwargs["result_directory"] is not None
                    else None,
                }
            )
        )
        (output / "state.json").write_text(
            json.dumps(
                {
                    "status": outcome if outcome != "available" else "complete",
                    "input_id": o.input_id,
                    "result_id": kwargs["expected_result_id"],
                }
            )
        )
        assert kind == "posterior" and kwargs["expected_result_id"] == o.result_id
        assert output == kwargs["result_directory"] / "predictive" / "posterior"
        if outcome == "failed":
            raise ValueError("Synthetic failed check")
        if outcome == "stopped":
            o.service.stop(o.owner, o.research["id"], run_id, StopJob(**op(expected_generation=1)))
            assert kwargs["stop_requested"]()
            raise InterruptedError("Stopped check")

    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_predictive_review", calculate
    )
    o.service.work(run_id, 1)
    job = o.service.job(o.owner, o.research["id"], run_id)
    assert job["predictive"]["prior"] == "not_computed"
    assert job["predictive"]["posterior"] == outcome
    assert job["status"] == ("stopped" if outcome == "stopped" else "succeeded")
    assert bool(job["predictive"]["errors"]) == (outcome == "failed")
    result = o.service.result(
        o.owner, o.research["id"], job["result_handle"], o.input_id, o.result_id
    )
    assert result["value"]["result_id"] == o.result_id
    assert result["value"]["diagnostics"]["prior_predictive"] == "not_performed"
    o.service.work(run_id, 1)
    assert calls == ["posterior"]


@pytest.fixture
def failed_check(owned, monkeypatch, request):
    o = owned
    saved_workers(o, monkeypatch)
    monkeypatch.setattr(o.service, "calculate_ess", lambda *args: None)
    failed_kind = getattr(request, "param", "prior")

    def initial_check(*args, **kwargs):
        if kwargs["kind"] == failed_kind:
            raise ValueError("Synthetic failed check, retained successful fit")

    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_predictive_review", initial_check
    )
    started = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
    ).json()
    o.service.work(started["job"]["id"], 1)
    input_job = o.service.job(o.owner, o.research["id"], started["job"]["id"])
    o.service.work(input_job["run_job_id"], 1)
    run = o.service.job(o.owner, o.research["id"], input_job["run_job_id"])
    if failed_kind == "prior":
        assert run["predictive"]["prior"] == "not_computed"
        o.service.futures[run["id"]].set_result(None)
        response = o.a.post(
            o.root + "/jobs/" + run["id"] + "/predictive/prior/retry",
            json=op(expected_generation=1),
        )
        assert response.status_code == 200, response.text
        function, args = o.service.executor.calls[-1]
        function(*args)
        run = o.service.job(o.owner, o.research["id"], run["id"])
    assert run["status"] == "succeeded" and run["predictive"][failed_kind] == "failed"
    assert run["predictive"]["posterior" if failed_kind == "prior" else "prior"] == (
        "available" if failed_kind == "prior" else "not_computed"
    )
    o.service.futures[run["id"]].set_result(None)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.additive_service.fit_saved",
        lambda *args, **kwargs: pytest.fail("Never refit for a predictive retry"),
    )
    monkeypatch.setattr(
        "grammosaic.modeling.methods.additive_service.prepare_saved",
        lambda *args, **kwargs: pytest.fail("Never rebuild inputs for a predictive retry"),
    )
    return o, run


@pytest.mark.parametrize("outcome", ["available", "failed", "stopped", "recover"])
def test_predictive_retry_keeps_original_result_and_only_runs_failed_target(
    failed_check, monkeypatch, outcome
):
    o, original = failed_check
    run_id = original["id"]
    path = o.root + "/jobs/" + run_id + "/predictive/prior/retry"
    body = op(expected_generation=original["generation"])
    before_calls = len(o.service.executor.calls)
    assert o.b.post(path, json=body).status_code == 404
    response = o.a.post(path, json=body)
    assert response.status_code == 200, response.text
    assert (
        response.json()["status"] == "succeeded"
        and response.json()["predictive"]["prior"] == "running"
    )
    assert o.a.post(path, json=body).json() == response.json()
    assert len(o.service.executor.calls) == before_calls + 1
    assert o.a.post(path, json=op(expected_generation=1)).status_code == 409
    calls = []

    def retry(source, output, **kwargs):
        calls.append(kwargs["kind"])
        assert kwargs["kind"] == "prior"
        assert (kwargs["draws"], kwargs["seed"]) == (
            original["predictive"]["draws"],
            original["predictive"]["seed"],
        )
        assert kwargs["expected_input_id"] == original["input_id"]
        assert kwargs["result_directory"] is kwargs["expected_result_id"] is None
        assert output == source / "predictive" / "prior"
        assert not kwargs["stop_requested"]()
        if outcome == "failed":
            raise ValueError("Synthetic retry failure")
        if outcome in {"stopped", "recover"}:
            if outcome == "stopped":
                stopped = o.a.post(
                    o.root + "/jobs/" + run_id + "/stop", json=op(expected_generation=1)
                )
                assert stopped.status_code == 200
                assert stopped.json()["generation"] == original["generation"]
            else:
                o.service.recover()
            assert kwargs["stop_requested"]()
            assert o.a.post(path, json=op(expected_generation=1)).status_code == 409
            # Simulate a child finishing late despite cancellation. Its result
            # must not change the stopped check or the successful fitted run.

    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_predictive_review", retry
    )
    function, args = o.service.executor.calls[-1]
    function(*args)
    o.service.futures[run_id].set_result(None)
    current = o.service.job(o.owner, o.research["id"], run_id)
    assert calls == ["prior"]
    for key in ("status", "generation", "input_id", "result_handle", "content_result_id"):
        assert current[key] == original[key]
    assert current["predictive"]["prior"] == (
        "stopped" if outcome in {"stopped", "recover"} else outcome
    )
    assert current["predictive"]["posterior"] == "available"
    if outcome == "available":
        assert "prior" not in current["predictive"]["errors"]
        assert o.a.post(path, json=op(expected_generation=1)).json() == current
        assert len(o.service.executor.calls) == before_calls + 1
    value = o.service.result(
        o.owner,
        o.research["id"],
        original["result_handle"],
        original["input_id"],
        original["content_result_id"],
    )
    assert value["value"]["result_id"] == original["content_result_id"]
    successful = o.a.post(path.replace("/prior/", "/posterior/"), json=op(expected_generation=1))
    assert successful.status_code == 200
    assert len(o.service.executor.calls) == before_calls + 1


def test_predictive_retry_rejects_wrong_generation_and_unfailed_checks(failed_check):
    from grammosaic.app.storage import RelationshipJobRow

    o, run = failed_check
    path = o.root + "/jobs/" + run["id"] + "/predictive/prior/retry"
    count = len(o.service.executor.calls)
    assert o.a.post(path, json=op(expected_generation=2)).status_code == 409
    for state in ("running",):
        with o.service.database.session() as session:
            row = session.get(RelationshipJobRow, run["id"])
            row.payload = {
                **row.payload,
                "predictive": {**row.payload["predictive"], "prior": state},
            }
            session.commit()
        assert o.a.post(path, json=op(expected_generation=1)).status_code == 409
    assert len(o.service.executor.calls) == count


@pytest.mark.parametrize(
    "sidecar_status", ["starting", "running", "foreign", "foreign_request", None]
)
def test_recovery_handles_interrupted_predictive_sidecar(failed_check, monkeypatch, sidecar_status):
    from grammosaic.app.storage import RelationshipJobRow
    from grammosaic.modeling.methods import predictive_service

    o, original = failed_check
    run_id = original["id"]
    retry_path = o.root + "/jobs/" + run_id + "/predictive/prior/retry"
    assert o.a.post(retry_path, json=op(expected_generation=1)).status_code == 200
    with o.service.database.session() as session:
        run = session.get(RelationshipJobRow, run_id)
        directory = o.service._path(run.binding["input_directory"]) / "predictive" / "prior"
    directory.mkdir(parents=True)
    predictive_service.storage.save(
        directory / "request.json",
        dict(
            kind="prior",
            expected_input_id="unrelated-input"
            if sidecar_status == "foreign_request"
            else original["input_id"],
            result_directory=None,
            expected_result_id=None,
            draws=original["predictive"]["draws"],
            seed=original["predictive"]["seed"],
            replication_law=predictive_service.LANGUAGE_BERNOULLI_REPLICATION_LAW,
            replication_version="v1",
        ),
    )
    if sidecar_status not in {None, "foreign_request"}:
        predictive_service.storage.save(
            directory / "state.json",
            dict(
                status="running" if sidecar_status == "foreign" else sidecar_status,
                input_id="unrelated-input" if sidecar_status == "foreign" else original["input_id"],
                result_id=None,
            ),
        )
    o.service.recover()
    o.service.futures[run_id].set_result(None)
    if sidecar_status in {"foreign", "foreign_request"}:
        from grammosaic.errors import AssetChangedError

        recovered = o.service.job(o.owner, o.research["id"], run_id)
        assert recovered["predictive"]["prior"] == "failed"
        assert "binding differs" in recovered["predictive"]["errors"]["prior"]
        if sidecar_status == "foreign":
            saved = json.loads((directory / "state.json").read_text())
            assert saved["status"] == "running" and saved["input_id"] == "unrelated-input"
        else:
            saved = json.loads((directory / "request.json").read_text())
            assert saved["expected_input_id"] == "unrelated-input"
            assert not (directory / "state.json").exists()
        with pytest.raises(AssetChangedError):
            o.service.predictive_review(
                o.owner, o.research["id"], original["input_job_id"], original["input_id"], "prior"
            )
        return
    review = o.service.predictive_review(
        o.owner, o.research["id"], original["input_job_id"], original["input_id"], "prior"
    )
    assert review.status == "stopped"
    if sidecar_status is not None:
        assert json.loads((directory / "state.json").read_text())["status"] == "stopped"

    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_predictive_review",
        predictive_service.calculate_predictive_review,
    )
    calls = []

    def worker(kind, source, output, **kwargs):
        calls.append((kind, output))
        raise InterruptedError("Synthetic stop before launching the numerical runner")

    monkeypatch.setattr(predictive_service.storage, "_run_r", worker)
    assert o.a.post(retry_path, json=op(expected_generation=1)).status_code == 200
    function, args = o.service.executor.calls[-1]
    function(*args)
    assert calls == [("prior", directory)]
    current = o.service.job(o.owner, o.research["id"], run_id)
    assert current["predictive"]["prior"] == "stopped"
    assert current["result_handle"] == original["result_handle"]


@pytest.mark.parametrize("failed_check", ["posterior"], indirect=True)
def test_posterior_retry_uses_original_result_without_repeating_prior(failed_check, monkeypatch):
    o, run = failed_check
    path = o.root + "/jobs/" + run["id"] + "/predictive/posterior/retry"
    calls = []

    def calculate(source, output, **kwargs):
        calls.append(kwargs["kind"])
        assert kwargs["kind"] == "posterior"
        assert kwargs["expected_input_id"] == run["input_id"]
        assert kwargs["expected_result_id"] == run["content_result_id"]
        assert output == kwargs["result_directory"] / "predictive" / "posterior"
        assert (kwargs["draws"], kwargs["seed"]) == (
            None,
            run["predictive"]["seed"],
        )

    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_predictive_review", calculate
    )
    response = o.a.post(path, json=op(expected_generation=run["generation"]))
    assert response.status_code == 200
    function, args = o.service.executor.calls[-1]
    function(*args)
    o.service.futures[run["id"]].set_result(None)
    current = o.service.job(o.owner, o.research["id"], run["id"])
    assert calls == ["posterior"]
    assert current["status"] == "succeeded" and current["generation"] == run["generation"]
    assert current["predictive"]["prior"] == "not_computed"
    assert current["predictive"]["posterior"] == "available"
    assert not current["predictive"]["errors"]


def test_assistant_retry_checks_current_task_before_queue(failed_check):
    from grammosaic.app.relationships.contracts import RetryPredictiveCheck
    from grammosaic.errors import ConflictError

    o, run = failed_check
    count = len(o.service.executor.calls)
    for task_context in (
        {"task_id": "missing-task", "generation": 1},
        {"task_id": "missing-task", "generation": 2},
    ):
        with pytest.raises(ConflictError, match="助手任务已停止"):
            o.service.retry_predictive(
                o.owner,
                o.research["id"],
                run["id"],
                "prior",
                RetryPredictiveCheck(**op(expected_generation=run["generation"])),
                task_context=task_context,
            )
    assert len(o.service.executor.calls) == count
    unchanged = o.service.job(o.owner, o.research["id"], run["id"])
    assert unchanged["predictive"]["prior"] == "failed"
    assert unchanged["result_handle"] == run["result_handle"]
    assert unchanged["input_id"] == run["input_id"]
