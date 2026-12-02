"""One user intent prepares and runs, using saved fixtures without calculation."""

import shutil

import pytest

from grammosaic.app.relationships.contracts import ReviseSpecification, StopJob
from grammosaic.modeling.methods import additive_service, loo
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationship_start import saved_workers
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import edit_payload, op


@pytest.fixture(autouse=True)
def skip_diagnostics(owned, monkeypatch):
    o = owned
    # Lifecycle checks reuse saved numerical output; diagnostics have their own checks.
    monkeypatch.setattr(o.service, "calculate_ess", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.modeling.methods.category_probabilities.produce_category_probabilities",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *args: None
    )


def test_start_creates_input_and_runs_once_without_extra_approval(owned, monkeypatch):
    o = owned
    saved_workers(o, monkeypatch)
    command = op(expected_revision=1)
    response = o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command)
    assert response.status_code == 200, response.text
    started = response.json()
    job = started["job"]
    assert job["kind"] == "input" and job["run_requested"] is True
    assert started["plan"]["revision"] == 1
    assert o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command).json() == started
    assert len(o.service.executor.calls) == 1
    from grammosaic.app.storage import RelationshipJobRow, ResearchRecord
    from grammosaic.research.delegations import begin
    from grammosaic.research.objects import WorkspacePlan

    submitted = []
    monkeypatch.setattr(
        o.service.research.actions.runtime, "submit", lambda *args: submitted.append(args[-1])
    )
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, o.research["id"])
        workspace_plan = WorkspacePlan(
            id="original-plan",
            version=1,
            analysis_plan_id=o.plan["id"],
            scope={"family_roots": None, "society_areas": None},
        ).model_dump(mode="json")
        record.payload = {**record.payload, "plans": [workspace_plan]}
        delegation = begin(
            session,
            record,
            workspace_plan,
            session.get(RelationshipJobRow, job["id"]),
            "input",
            deliverable="analysis_result",
        )
        session.commit()
    o.service.work(job["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], job["id"])
    assert ready["status"] == "ready" and ready["run_job_id"]
    assert len(o.service.executor.calls) == 2
    run = o.service.job(o.owner, o.research["id"], ready["run_job_id"])
    assert run["input_id"] == ready["input_id"] == o.input_id
    with o.service.database.session() as session:
        current = session.get(ResearchRecord, o.research["id"]).payload["delegations"][-1]
        assert current["id"] == delegation["id"] and current["status"] == "waiting"
        assert current["waiting"] == {"kind": "run", "id": run["id"], "generation": 1}
    assert not submitted

    def scoring(directory, **kwargs):
        early = o.service.job(o.owner, o.research["id"], run["id"])
        assert early["status"] == "running" and early["result_handle"]
        assert not submitted  # Early display must not end the assistant's original delivery.
        assert (
            o.service.result(
                o.owner, o.research["id"], early["result_handle"], o.input_id, o.result_id
            )["value"]["result_id"]
            == o.result_id
        )

    monkeypatch.setattr(loo, "calculate_loo", scoring)
    o.service.work(run["id"], 1)
    assert o.service.job(o.owner, o.research["id"], run["id"])["status"] == "succeeded"
    assert len(submitted) == 1 and submitted[0]["background_delivery"]
    with o.service.database.session() as session:
        current = session.get(ResearchRecord, o.research["id"]).payload["delegations"][-1]
        assert current["status"] == "delivering"
        assert current["result"]["input_id"] == o.input_id
        assert current["result"]["content_result_id"] == o.result_id
    o.service.work(run["id"], 1)
    assert len(submitted) == 1
    o.service.work(job["id"], 1)
    assert o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command).json() == started
    assert len(o.service.executor.calls) == 2


def test_prepare_only_does_not_run(owned, monkeypatch):
    o = owned
    saved_workers(o, monkeypatch)
    response = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/inputs",
        json=op(expected_revision=1),
    )
    assert response.status_code == 200, response.text
    job = response.json()
    o.service.work(job["id"], 1)
    after = o.service.job(o.owner, o.research["id"], job["id"])
    assert after["status"] == "ready" and after["run_job_id"] is None
    assert after["run_requested"] is False
    assert len(o.service.executor.calls) == 1


def test_preparation_worker_preserves_scientific_rejection(owned, monkeypatch):
    from grammosaic.modeling.methods.relationship_sources import SupportFailure

    o = owned
    saved_workers(o, monkeypatch)

    def rejected(*args, **kwargs):
        raise SupportFailure(
            "fixed_design_rank_deficient",
            "Selected sample cannot identify the fixed design",
            stage="design",
            completed=[],
            scanned=8,
            total=8,
        )

    monkeypatch.setattr(additive_service, "prepare_saved", rejected)
    response = o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1))
    assert response.status_code == 200, response.text
    job = response.json()["job"]
    o.service.work(job["id"], 1)
    result = o.service.job(o.owner, o.research["id"], job["id"])
    assert result["status"] == "failed"
    assert (
        result["error"]
        == "fixed_design_rank_deficient: Selected sample cannot identify the fixed design"
    )
    assert result["run_job_id"] is None


@pytest.mark.parametrize("stop_at", ["queued", "preparing", "handoff", "running"])
def test_stop_original_input_prevents_late_run_and_keeps_ready_input(owned, monkeypatch, stop_at):
    o = owned
    job = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
    ).json()["job"]

    def stop():
        o.service.stop(
            o.owner,
            o.research["id"],
            job["id"],
            StopJob(**op(expected_generation=1)),
        )

    saved_workers(o, monkeypatch, during_prepare=stop if stop_at == "preparing" else None)
    if stop_at == "queued":
        stop()
    o.service.work(job["id"], 1)
    after = o.service.job(o.owner, o.research["id"], job["id"])
    if stop_at in ("queued", "preparing"):
        assert after["status"] == "stopped" and after["run_job_id"] is None
        assert len(o.service.executor.calls) == 1
        return
    run_id = after["run_job_id"]
    if stop_at == "running":

        def fit(source, directory, **kwargs):
            stop()
            assert kwargs["stop_requested"]() is True
            shutil.copytree(o.run_dir, directory)

        monkeypatch.setattr(additive_service, "fit_saved", fit)
    else:
        stop()
    o.service.work(run_id, 1)
    assert o.service.job(o.owner, o.research["id"], job["id"])["status"] == "ready"
    run = o.service.job(o.owner, o.research["id"], run_id)
    assert run["status"] == "stopped" and run["result_handle"] is None


def test_changed_target_during_prepare_never_autoruns(owned, monkeypatch):
    o = owned

    def change():
        revised = o.service.save(
            o.owner,
            o.research["id"],
            ReviseSpecification(
                **{
                    **o.command,
                    **op(),
                    "expected_revision": 1,
                    "specification": {
                        **o.plan["specification"],
                        "scope": {"family_roots": [], "society_areas": None},
                    },
                }
            ),
            o.plan["id"],
        )
        assert revised["revision"] == 2

    saved_workers(o, monkeypatch, during_prepare=change)
    job = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
    ).json()["job"]
    o.service.work(job["id"], 1)
    after = o.service.job(o.owner, o.research["id"], job["id"])
    assert after["run_job_id"] is None and after["error"]
    assert after["status"] == "ready"
    original = o.service.input(o.owner, o.research["id"], job["id"], after["input_id"])
    assert not original["current_specification_matches"]
    assert original["plan"]["revision"] == 1
    assert len(o.service.executor.calls) == 1


def test_unchanged_specification_revision_during_prepare_keeps_original_authorization(
    owned, monkeypatch
):
    o = owned

    def save_same_settings():
        revised = o.service.save(
            o.owner,
            o.research["id"],
            ReviseSpecification(**{**o.command, **op(expected_revision=1), "reason": "Clarified"}),
            o.plan["id"],
        )
        assert revised["revision"] == 2

    saved_workers(o, monkeypatch, during_prepare=save_same_settings)
    response = o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1))
    assert response.status_code == 200, response.text
    job = response.json()["job"]
    o.service.work(job["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], job["id"])
    assert ready["run_job_id"] and ready["status"] == "ready"
    run = o.service.job(o.owner, o.research["id"], ready["run_job_id"])
    assert run["revision"] == 1 and run["input_job_id"] == job["id"]


def test_start_identity_and_operation_are_checked(owned, monkeypatch):
    o = owned
    monkeypatch.setattr(o.service, "_path", lambda *args: pytest.fail("Unauthorized read"))
    command = op(expected_revision=1)
    assert o.b.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command).status_code == 404
    started = o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command)
    assert started.status_code == 200, started.text
    assert started.json()["plan"] == o.plan
    changed = {**command, "specification": o.plan["specification"]}
    assert o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=changed).status_code == 422
    assert len(o.service.executor.calls) == 1


@pytest.mark.parametrize("title_change", ["before", "preparing"])
def test_title_change_does_not_interrupt_start_or_automatic_run(owned, monkeypatch, title_change):
    o = owned

    def rename():
        current = o.a.get(f"/api/researches/{o.research['id']}").json()
        response = o.a.patch(
            f"/api/researches/{o.research['id']}",
            json=edit_payload(current, title="A clearer research title"),
        )
        assert response.status_code == 200, response.text

    if title_change == "before":
        rename()
    saved_workers(o, monkeypatch, during_prepare=rename if title_change == "preparing" else None)
    command = op(expected_revision=1)
    response = o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command)
    assert response.status_code == 200, response.text
    job = response.json()["job"]
    o.service.work(job["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], job["id"])
    assert ready["status"] == "ready" and ready["run_job_id"]
    o.service.work(ready["run_job_id"], 1)
    assert o.service.job(o.owner, o.research["id"], ready["run_job_id"])["status"] == "succeeded"


def test_ready_run_accepts_title_change_without_client_version_update(owned):
    o = owned
    renamed = o.a.patch(
        f"/api/researches/{o.research['id']}",
        json=edit_payload(o.research, title="A clearer title"),
    )
    assert renamed.status_code == 200, renamed.text
    response = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/runs",
        json=op(
            expected_revision=1,
            input_job_id="input-job",
            input_id=o.input_id,
            authorized=True,
        ),
    )
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "run"


def test_run_uses_selected_frozen_input_after_later_specification_revision(owned):
    from grammosaic.app.storage import PreparationRow, RelationshipJobRow

    o = owned
    revised = o.service.save(
        o.owner,
        o.research["id"],
        ReviseSpecification(
            **{
                **o.command,
                **op(expected_revision=1),
                "specification": {
                    **o.plan["specification"],
                    "scope": {"family_roots": [], "society_areas": None},
                },
            }
        ),
        o.plan["id"],
    )
    assert revised["revision"] == 2
    with o.service.database.session() as session:
        row = session.get(PreparationRow, o.plan["preparation"]["preparation_job_id"])
        row.status = "stale"
        session.commit()

    url = o.root + "/plans/" + o.plan["id"] + "/runs"
    command = op(input_job_id="input-job", input_id=o.input_id, authorized=True)
    assert o.b.post(url, json=command).status_code == 404
    assert o.a.post(url, json={**command, "authorized": False}).status_code == 422
    assert o.a.post(url, json={**command, "expected_revision": 2}).status_code == 409
    assert o.a.post(url, json={**command, "input_id": "unrelated-input"}).status_code == 409
    response = o.a.post(url, json=command)
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["revision"] == 1 and run["input_id"] == o.input_id
    assert o.a.post(url, json=command).json() == run
    assert o.a.post(url, json={**command, **op()}).status_code == 409
    with o.service.database.session() as session:
        saved = session.get(RelationshipJobRow, run["id"])
        assert saved.binding["plan"] == o.plan
        assert saved.binding["authorization"]["input_id"] == o.input_id
    assert len(o.service.executor.calls) == 1


def test_loo_failure_keeps_fit_and_allows_remaining_postprocessing(owned, monkeypatch):
    o = owned
    saved_workers(o, monkeypatch)

    def scoring(*args, **kwargs):
        raise ValueError("synthetic scoring failure")

    monkeypatch.setattr(loo, "calculate_loo", scoring)
    started = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
    ).json()
    o.service.work(started["job"]["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], started["job"]["id"])
    o.service.work(ready["run_job_id"], 1)
    run = o.service.job(o.owner, o.research["id"], ready["run_job_id"])
    assert run["status"] == "succeeded" and run["loo_error"]
    assert run["postprocessing_stage"] is None
    assert (
        o.service.result(o.owner, o.research["id"], run["result_handle"], o.input_id, o.result_id)[
            "value"
        ]["result_id"]
        == o.result_id
    )
