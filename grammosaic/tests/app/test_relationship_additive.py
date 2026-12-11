"""Owned v3 integration using explicitly synthetic saved artifacts; no R or fitting."""

import json
import shutil
from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from grammosaic.app.relationships.contracts import SaveSpecification, StopJob
from grammosaic.app.storage import PreparationRow, RelationshipJobRow
from grammosaic.errors import ConflictError
from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods import additive_service
from grammosaic.modeling.methods import loo as loo_method
from tests.fixtures.modeling.additive_owned import additive_owned as additive_owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def test_run_reads_frozen_input_without_blocking_another_writer(additive_owned, monkeypatch):
    o = additive_owned
    original = additive_service.read_input_view
    reads = []

    def read(*args, **kwargs):
        with o.service.database.session() as session:
            session.execute(text("PRAGMA busy_timeout=10"))
            session.execute(text("BEGIN IMMEDIATE"))
            session.commit()
        reads.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(additive_service, "read_input_view", read)
    command = op(
        expected_revision=1,
        input_job_id="input-job",
        input_id=o.input_id,
        authorized=True,
    )
    url = o.root + "/plans/" + o.plan["id"] + "/runs"
    response = o.a.post(url, json=command)
    assert response.status_code == 200, response.text
    assert response.json()["input_job_id"] == "input-job"
    assert reads == [True]
    monkeypatch.setattr(
        additive_service, "read_input_view", lambda *a, **kw: pytest.fail("Retry reread input")
    )
    assert o.a.post(url, json=command).json() == response.json()
    assert len(o.service.executor.calls) == 1


def test_run_rechecks_generation_changed_while_reading_input(additive_owned, monkeypatch):
    o = additive_owned
    original = additive_service.read_input_view

    def read(*args, **kwargs):
        value = original(*args, **kwargs)
        with o.service.database.session() as session:
            row = session.get(RelationshipJobRow, "input-job")
            row.generation += 1
            row.payload = {**row.payload, "generation": row.generation}
            session.commit()
        return value

    monkeypatch.setattr(additive_service, "read_input_view", read)
    response = o.a.post(
        o.root + "/plans/" + o.plan["id"] + "/runs",
        json=op(
            expected_revision=1,
            input_job_id="input-job",
            input_id=o.input_id,
            authorized=True,
        ),
    )
    assert response.status_code == 409, response.text
    assert not o.service.executor.calls


def synthetic_joint(meta, rows, request):
    keys = sorted({row["language_object_key"] for row in rows})
    return dict(
        input_id=meta["input_id"],
        result_id=request["expected_result_id"],
        seed=request["seed"],
        complete_joint=True,
        language_keys=keys,
        language_linear_predictors=[[v] * len(keys) for v in (-1, 0, 1)],
        category_coefficients={
            name: [i - 1, i, i + 2]
            for i, name in enumerate(meta["design"]["columns"])
            if name.startswith(("u:", "u_between:"))
        },
        continuous_coefficients={
            name: [-0.8, 0.2, 1.1]
            for name in meta["design"]["columns"]
            if name.startswith(("beta:", "beta_between:"))
        },
        sampling={"method": "synthetic_only"},
    )


@pytest.mark.parametrize("additive_owned", [False, True, "nominal"], indirect=True)
@pytest.mark.parametrize("posterior_source", ["injected", "saved"])
def test_saved_probabilities_match_http_assistant_and_source(
    additive_owned, posterior_source, monkeypatch
):
    from grammosaic.assistant.tools.handlers.analysis import result_evidence
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.modeling.methods.category_probabilities import produce_category_probabilities

    o = additive_owned

    def no_sampling(*args, **kwargs):
        pytest.fail("Saved probability production must not start another sampler")

    monkeypatch.setattr("research_methods.execution.run_r", no_sampling)

    produce_category_probabilities(
        o.input_dir,
        o.run_dir,
        expected_input_id=o.input_id,
        expected_result_id=o.result_id,
        **(
            dict(draws=3, seed=5, joint_draw_provider=synthetic_joint)
            if posterior_source == "injected"
            else {}
        ),
    )
    url = o.root + f"/results/saved-result?input_id={o.input_id}&content_result_id={o.result_id}"
    response = o.a.get(url)
    assert response.status_code == 200, response.text
    value = response.json()["value"]
    if posterior_source == "saved":
        from grammosaic.app.report_rendering import render_probabilities

        probabilities = value["category_probabilities"]["result"]
        sampling = probabilities["provenance"]["sampling"]
        original = additive_service.read_result(
            o.run_dir, expected_input_id=o.input_id, expected_result_id=o.result_id
        )
        assert sampling["material"] == original.joint_posterior.model_dump()
        assert sampling["selection"] == "all_saved_draws"
        assert probabilities["draws"] == sampling["saved_draw_count"] == 2000
        assert probabilities["seed"] == sampling["sampling_seed"]
        assert "复用保存的全部 2000 次联合后验抽样" in render_probabilities(
            value["category_probabilities"]
        )
    assistant = result_evidence(
        SimpleNamespace(relationships=o.service),
        SimpleNamespace(owner=o.owner, research_id=o.research["id"]),
        SimpleNamespace(
            result_id="saved-result", input_id=o.input_id, content_result_id=o.result_id
        ),
    )
    assert assistant["value"] == value
    from grammosaic.app.evidence.references import resolve

    receipt = dict(tool="analysis.result", status="ok", result_ref="R", data=assistant)
    presented = compact(receipt)

    def expanded(item):
        if isinstance(item, dict):
            if item.get("state") == "not_expanded":
                return resolve({"R": receipt}, item["evidence_ref"])
            return {key: expanded(child) for key, child in item.items()}
        if isinstance(item, list):
            return [expanded(child) for child in item]
        return item

    # The Agent receives an overview, and can recover every original probability
    # detail through its saved reference without another numerical calculation.
    assert expanded(presented["data"]["category_probabilities"]) == value["category_probabilities"]
    continuous = value["category_probabilities"]["result"]["continuous"]
    categorical_decomposition = (
        value["family_decomposition"] and value["family_decomposition"]["kind"] == "nominal"
    )
    if categorical_decomposition:
        assert value["category_probabilities"]["result"]["unavailable"]
        assert not continuous
        pointers = []
    else:
        assert continuous and continuous[0]["difference"] is not None
        pointers = [
            "/category_probabilities/result/differences/",
            "/category_probabilities/result/continuous/",
        ]
    if value["family_decomposition"]:
        assert all(item["estimand"] != "overall" for item in continuous)
        assert value["family_decomposition"]["contrasts"]
        pointers.append("/family_decomposition/contrasts/")
    else:
        assert len(continuous) == 1
    for pointer in pointers:
        fact = next(f for f in value["facts"] if f["pointer"].startswith(pointer))
        location = dict(
            artifact="result", input_id=o.input_id, result_id=o.result_id, pointer=fact["pointer"]
        )
        source = o.a.post(
            o.root + "/inputs/input-job/location?result_handle=saved-result",
            json={"location": location},
        )
        assert source.status_code == 200, source.text
        assert source.json()["value"] == fact["value"]
    assert o.b.get(url).status_code == 404


def test_owned_v3_reads_keep_original_terms_units_sources_and_permissions(additive_owned):
    o = additive_owned
    url = o.root + f"/results/saved-result?input_id={o.input_id}&content_result_id={o.result_id}"
    assert o.b.get(url).status_code == 404
    response = o.a.get(url)
    assert response.status_code == 200, response.text
    value = response.json()["value"]
    assert value == additive_service.read_result_view(
        o.input_dir,
        o.run_dir,
        expected_input_id=o.input_id,
        expected_result_id=o.result_id,
    ).model_dump(mode="json")
    assert [term["kind"] for term in value["input"]["terms"]] == [
        "nominal",
        "continuous",
        "ordinal",
    ]
    for term in value["input"]["terms"]:
        measurement = o.a.get(
            o.root + "/inputs/input-job/measurement",
            params={"input_id": o.input_id, "variable_id": term["variable_id"]},
        )
        assert measurement.status_code == 200, measurement.text
        original = measurement.json()
        assert original["variable"]["id"] == term["variable_id"]
        assert "source_metadata" not in original["variable"]
        source = o.a.post(
            o.root + "/inputs/input-job/location", json={"location": original["source"]}
        )
        assert source.status_code == 200, source.text
        assert source.json()["value"] == original["variable"]
    page = o.a.post(
        o.root + "/inputs/input-job/contributions",
        json={
            "input_id": o.input_id,
            "limit": 3,
            "scope": {"family_roots": None, "society_areas": ["A"]},
        },
    )
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 8
    assert {row["weight"] for row in page.json()["rows"]} == {1 / 2}
    sample_url = o.root + "/inputs/input-job/sample-membership"
    params = {"input_id": o.input_id, "stage": "included", "offset": 1, "limit": 2}
    assert o.b.get(sample_url, params=params).status_code == 404
    membership = o.a.get(sample_url, params=params)
    assert membership.status_code == 200, membership.text
    saved_sample = membership.json()
    assert saved_sample["denominator"] == value["input"]["sample_formation"]["stages"][-1]
    assert saved_sample["next_offset"] == 3
    assert {row["weight"] for row in saved_sample["rows"]} == {1 / 2}
    empty = o.a.post(
        o.root + "/inputs/input-job/contributions",
        json={"input_id": o.input_id, "scope": {"family_roots": [], "society_areas": None}},
    )
    assert empty.status_code == 200 and empty.json()["total"] == 0


def test_v3_all_predictors_and_frozen_source_identity_are_checked_before_queue(additive_owned):
    o = additive_owned
    for variable in ("X2", "X3"):
        with o.service.database.session() as session:
            preparation = session.get(PreparationRow, "preparation-job")
            payload = deepcopy(preparation.payload)
            payload["input"]["variables"] = ["Y", "X1", "X2", "X3"]
            payload["input"]["variables"].remove(variable)
            preparation.payload = payload
            session.commit()
        response = o.a.post(
            o.root + "/plans/" + o.plan["id"] + "/start", json=op(expected_revision=1)
        )
        assert response.status_code == 409, response.text
    command = deepcopy(o.command)
    command.update(op())
    command["preparation"]["source_preparation_id"] = "other-source"
    with pytest.raises(ConflictError):
        o.service.save(o.owner, o.research["id"], SaveSpecification(**command))
    assert not o.service.executor.calls


@pytest.mark.parametrize(
    "stop,probability_failure",
    [(False, False), (True, False), ("probability", False), (False, True)],
)
@pytest.mark.parametrize("additive_owned", [False, True, "nominal"], indirect=True)
def test_v3_one_start_retains_intent_and_stop_with_typed_pipeline(
    additive_owned, monkeypatch, stop, probability_failure
):
    o = additive_owned

    from grammosaic.modeling.methods import category_probabilities

    producer = category_probabilities.produce_category_probabilities

    def synthetic_produce(*args, **kwargs):
        if probability_failure:
            raise RuntimeError("synthetic probability failure")
        if stop == "probability":
            o.service.stop(
                o.owner, o.research["id"], input_job["id"], StopJob(**op(expected_generation=1))
            )
        return producer(*args, **kwargs, draws=3, joint_draw_provider=synthetic_joint)

    monkeypatch.setattr(category_probabilities, "produce_category_probabilities", synthetic_produce)

    def loo(directory, **kwargs):
        run = o.service.job(o.owner, o.research["id"], ready["run_job_id"])
        assert run["status"] == "running" and run["postprocessing_stage"] == "loo"
        # The real HTTP reader can open the sealed fit before any diagnostics finish.
        response = o.a.get(
            o.root + "/results/" + run["result_handle"],
            params={"input_id": o.input_id, "content_result_id": o.result_id},
        )
        assert response.status_code == 200, response.text
        assert response.json()["value"]["result_id"] == o.result_id

    monkeypatch.setattr(loo_method, "calculate_loo", loo)
    monkeypatch.setattr(o.service, "calculate_ess", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.app.relationships.predictive.calculate_for_run", lambda *a, **kw: None
    )

    def prepare(source, catalog, specification, directory, **kwargs):
        assert specification["version"] == c.CONTRACT
        shutil.copytree(o.input_dir, directory)
        return additive_service.read_input_view(directory, expected_input_id=o.input_id)

    def fit(source, directory, **kwargs):
        assert kwargs["authorization_note"] == "用户点击开始分析"
        if stop is True:
            o.service.stop(
                o.owner, o.research["id"], input_job["id"], StopJob(**op(expected_generation=1))
            )
            assert kwargs["stop_requested"]()
        shutil.copytree(o.run_dir, directory)
        return additive_service.read_result_view(
            source, directory, expected_input_id=o.input_id, expected_result_id=o.result_id
        )

    monkeypatch.setattr(additive_service, "prepare_saved", prepare)
    monkeypatch.setattr(additive_service, "fit_saved", fit)
    # Changed source hashes remain provenance: the valid frozen v3 input can run.
    read_input = additive_service.read_input_view
    monkeypatch.setattr(
        additive_service,
        "read_input_view",
        lambda *args, **kwargs: read_input(*args, **kwargs).model_copy(
            update={"execution_code_matches": False}
        ),
    )
    command = op(expected_revision=1)
    response = o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command)
    assert response.status_code == 200, response.text
    input_job = response.json()["job"]
    assert input_job["run_requested"]
    o.service.work(input_job["id"], 1)
    ready = o.service.job(o.owner, o.research["id"], input_job["id"])
    assert ready["status"] == "ready" and ready["run_job_id"]
    o.service.work(ready["run_job_id"], 1)
    run = o.service.job(o.owner, o.research["id"], ready["run_job_id"])
    assert run["status"] == (
        "stopped" if stop else "failed" if probability_failure else "succeeded"
    )
    if stop is True:
        assert not run.get("result_handle")
    elif probability_failure or stop == "probability":
        assert run["result_handle"]
        retained = o.a.get(
            o.root + "/results/" + run["result_handle"],
            params={"input_id": o.input_id, "content_result_id": o.result_id},
        )
        assert retained.status_code == 200, retained.text
    if not stop and not probability_failure:
        saved = o.a.get(
            o.root + "/results/" + run["result_handle"],
            params={"input_id": o.input_id, "content_result_id": o.result_id},
        )
        assert saved.status_code == 200, saved.text
        probabilities = saved.json()["value"]["category_probabilities"]
        assert probabilities["status"] == "complete"
        assert probabilities["result"]["continuous"] or probabilities["result"]["unavailable"]
    assert len(o.service.executor.calls) == 2
    assert (
        o.a.post(o.root + "/plans/" + o.plan["id"] + "/start", json=command).json()
        == response.json()
    )


def test_v3_focus_and_saved_result_cannot_change_method_labels(additive_owned):
    o = additive_owned
    focus = {
        "center": "analysis",
        "analysis_contract": c.CONTRACT,
        "analysis_plan": o.plan["id"],
        "analysis_revision": 1,
        "analysis_input_job": "input-job",
        "analysis_input_id": o.input_id,
        "analysis_result": "saved-result",
        "analysis_content_result_id": o.result_id,
    }
    response = o.a.put(
        f"/api/researches/{o.research['id']}/view", json=op(expected_version=1, view=focus)
    )
    assert response.status_code == 200, response.text
    with o.service.database.session() as session:
        job = session.get(RelationshipJobRow, "saved-run")
        binding = deepcopy(job.binding)
        binding["plan"]["specification"]["version"] = "wide-binary-nominal-relationship-v1"
        job.binding = binding
        session.commit()
    response = o.a.get(
        o.root + "/results/saved-result",
        params={"input_id": o.input_id, "content_result_id": o.result_id},
    )
    assert response.status_code == 409, response.text


def test_v3_preflight_options_and_original_contribution_sources_are_owned_reads(additive_owned):
    o = additive_owned
    with o.service.database.session() as session:
        row = session.get(PreparationRow, "preparation-job")
        row.payload = {**row.payload, "status": "ready", "generation": 1}
        session.commit()
    binding = o.plan["preparation"]
    request = {
        "source_preparation_id": binding["source_preparation_id"],
        "preparation_id": binding["preparation_id"],
        "expected_generation": 1,
    }
    url = f"/api/researches/{o.research['id']}/preparations/preparation-job/options"
    options = {**request, "variable_ids": ["Y", "X1", "X2", "X3"]}
    assert o.b.post(url, json=options).status_code == 404
    response = o.a.post(url, json=options)
    assert response.status_code == 200, response.text
    assert len(response.json()["measurements"]) == 4
    for item in response.json()["measurements"]:
        assert item["variable"] == o.reader.read_location(item["source"])
    response = o.a.post(
        o.root + f"/plans/{o.plan['id']}/support-review", json={**request, "revision": 1}
    )
    assert response.status_code == 200, response.text
    review = response.json()["value"]
    assert review["version"] == "relationship-support-review-v3"
    assert review["status"] == "supported" and review["input_id"] is None
    assert review["numerical_input_created"] is False
    assert not o.service.executor.calls


def test_started_process_registration_is_durable_and_rejects_obsolete_generation(
    additive_owned, monkeypatch
):
    from research_methods import execution as runs

    o = additive_owned
    expected = {"pid": 12345, "start": "test-start", "boot": "test-boot"}
    monkeypatch.setattr(runs, "process_identity", lambda pid: expected if pid == 12345 else None)
    with o.service.database.session() as session:
        row = session.get(RelationshipJobRow, "saved-run")
        row.status = "running"
        row.binding = {**row.binding, "process": None}
        session.commit()
    o.service.record_process("saved-run", 1, 12345)
    with o.service.database.session() as session:
        assert session.get(RelationshipJobRow, "saved-run").binding["process"] == expected
    stopped = o.a.post(o.root + "/jobs/saved-run/stop", json=op(expected_generation=1))
    assert stopped.status_code == 200
    with pytest.raises(InterruptedError):
        o.service.record_process("saved-run", 1, 12345)
    terminated = []
    monkeypatch.setattr(runs, "terminate_owned", terminated.append)
    with o.service.database.session() as session:
        row = session.get(RelationshipJobRow, "saved-run")
        row.status = "running"
        session.commit()
    o.service.recover()
    assert terminated == [expected]
    assert o.a.get(o.root + "/jobs/saved-run").json()["status"] == "interrupted"


@pytest.mark.parametrize("attachment", ["category-probabilities", "predictive/posterior"])
def test_result_remains_readable_while_attachment_directory_is_being_initialized(
    additive_owned, attachment
):
    o = additive_owned
    directory = o.run_dir / attachment
    directory.mkdir(parents=True)
    # Request exists before the atomic publication of its state; not a completed artifact.
    request = (
        dict(
            expected_input_id=o.input_id,
            expected_result_id=o.result_id,
            kind="posterior",
            result_directory=str(o.run_dir),
        )
        if attachment == "predictive/posterior"
        else {}
    )
    (directory / "request.json").write_text(json.dumps(request))
    value = additive_service.read_result_view(
        o.input_dir, o.run_dir, expected_input_id=o.input_id, expected_result_id=o.result_id
    )
    assert value.result_id == o.result_id


def test_result_binding_uses_one_owned_session(additive_owned, monkeypatch):
    from contextlib import contextmanager

    o = additive_owned
    original = o.service.database.session
    opens = []

    @contextmanager
    def counted():
        opens.append(True)
        with original() as session:
            yield session

    monkeypatch.setattr(o.service.database, "session", counted)
    saved, binding, revision, run_id = o.service._result_binding(
        o.owner, o.research["id"], "saved-result", o.input_id, o.result_id
    )
    assert len(opens) == 1
    assert saved["input_job_id"] == "input-job"
    assert saved["input_id"] == o.input_id
    assert saved["content_result_id"] == o.result_id
    assert run_id == "saved-run" and revision == o.plan["revision"]
    assert binding["plan"]["id"] == o.plan["id"]
