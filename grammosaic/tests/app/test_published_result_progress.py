"""Published result selection and predictive reads during postprocessing; no fit."""

import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from grammosaic.app.relationships.assistance import freeze_focus
from grammosaic.app.relationships.service import RelationshipService
from grammosaic.app.storage import (
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    RelationshipRevisionRow,
)
from grammosaic.assistant.tools.handlers.analysis import AnalysisTools, PredictiveInput
from grammosaic.errors import AssetChangedError, ConflictError, InvalidAuthorizationError
from grammosaic.modeling.methods.additive_contracts import CONTRACT
from tests.fixtures.modeling.predictive_review import request
from tests.fixtures.workspace import clients as clients  # noqa: F401


@pytest.fixture
def published_focus(clients):
    from tests.fixtures.workspace import create

    client = clients[0]
    research_id = create(client)["id"]
    foreign_id = create(client)["id"]
    focus = {
        "analysis_contract": CONTRACT,
        "analysis_plan": "plan",
        "analysis_revision": 1,
        "analysis_input_job": "input-job",
        "analysis_input_id": "frozen-input",
        "analysis_result": "result-handle",
        "analysis_content_result_id": "original-result",
    }
    with client.app.state.database.session() as session:
        plan = {"specification": {"version": CONTRACT}}
        session.add(RelationshipPlanRow(id="plan", research_id=research_id, revision=1, payload=plan))
        session.add(RelationshipPlanRow(id="other-plan", research_id=foreign_id, revision=1, payload=plan))
        session.flush()
        session.add(RelationshipRevisionRow(plan_id="plan", revision=1, payload=plan))
        seal = {"input_job_id": "input-job", "input_id": "frozen-input", "content_result_id": "original-result"}
        session.add(RelationshipJobRow(id="input-job", kind="input", status="ready", research_id=research_id,
                                       plan_id="plan", generation=1, binding={}, payload={"revision": 1, "input_id": "frozen-input"}))
        run = RelationshipJobRow(id="run", kind="run", status="running", research_id=research_id,
                                 plan_id="plan", generation=1, binding={}, payload={**seal, "result_handle": "result-handle", "revision": 1})
        session.add(run)
        session.flush()
        result = RelationshipResultRow(id="result-handle", run_id=run.id, payload={**seal, "generation": 1})
        session.add(result)
        session.flush()

        def configured(status="running"):
            run.status = status
            session.flush()
            return session, focus, run, foreign_id

        yield configured


@pytest.mark.parametrize("status", ["running", "succeeded", "failed", "stopped", "interrupted"])
def test_published_result_focus_remains_selectable_after_fit(published_focus, status):
    session, focus, run, _ = published_focus(status)
    assert freeze_focus(session, run.research_id, focus) is not None


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "queued"),
        ("status", "ready"),
        ("generation", 2),
        ("research_id", "foreign"),
        ("plan_id", "other-plan"),
        ("input_job_id", "other-input"),
        ("input_id", "other-input-id"),
        ("content_result_id", "other-content"),
        ("result_handle", "other-result"),
    ],
)
def test_published_focus_keeps_status_ownership_generation_and_content_checks(published_focus, field, value):
    from grammosaic.errors import NotFoundError

    session, focus, run, foreign_id = published_focus()
    research_id = run.research_id
    if field in {"status", "generation", "research_id", "plan_id"}:
        setattr(run, field, foreign_id if field == "research_id" else value)
    else:
        run.payload = {**run.payload, field: value}
    with pytest.raises((ConflictError, NotFoundError)):
        freeze_focus(session, research_id, focus)


def test_assistant_result_reference_tracks_published_generation(clients, published_focus):
    from grammosaic.errors import StaleVersionError

    session, _, run, _ = published_focus()
    client = clients[0]
    owner = client.get("/api/auth/me").json()["id"]
    reference = client.app.state.relationships.owned_result_reference
    session.commit()
    assert reference(owner, run.research_id, "result-handle")["input_id"] == "frozen-input"
    run.generation += 1
    session.commit()
    with pytest.raises(StaleVersionError):
        reference(owner, run.research_id, "result-handle")


@pytest.fixture
def prediction(tmp_path, monkeypatch):
    from grammosaic.modeling.methods import additive_service

    service = object.__new__(RelationshipService)
    service._input_binding = Mock(
        return_value=(
            {"run_job_id": "run"},
            {"directory": str(tmp_path / "input"), "plan": {}},
            1,
        )
    )
    service._result_binding = Mock(
        return_value=(
            {"input_job_id": "input-job"},
            {
                "directory": str(tmp_path / "run"),
                "input_directory": str(tmp_path / "input"),
                "plan": {},
            },
            1,
            "run",
        )
    )
    monkeypatch.setattr(additive_service, "read_input_view", Mock())
    monkeypatch.setattr(additive_service, "read_result_input", Mock())
    service.check_input_binding = Mock()
    service._path = lambda directory: tmp_path / directory
    service.job = Mock(
        return_value={
            "input_job_id": "input-job",
            "input_id": "frozen-input",
            "status": "running",
            "predictive": {"prior": "running", "posterior": "not_computed"},
        }
    )
    service.owned_input_reference = Mock(return_value={"input_id": "frozen-input"})
    service.owned_result_reference = Mock(return_value={"content_result_id": "original-result"})
    tools = AnalysisTools()
    tools.service = NS(relationships=service)
    ctx = NS(owner="owner", research_id="research")

    def read(kind):
        return tools.analysis_predictive(
            ctx,
            PredictiveInput(
                input_job_id="input-job",
                kind=kind,
                result_id="result-handle" if kind == "posterior" else None,
            ),
        ).value.model_dump(mode="json")

    return NS(root=tmp_path, service=service, read=read)


def saved_prediction(prediction, kind, status, *, bad_binding=False):
    directory = prediction.root / ("input" if kind == "prior" else "run") / "predictive" / kind
    directory.mkdir(parents=True, exist_ok=True)
    result_id = "original-result" if kind == "posterior" else None
    (directory / "state.json").write_text(
        json.dumps(
            {
                "status": status,
                "input_id": "wrong-input" if bad_binding else "frozen-input",
                "result_id": result_id,
            }
        )
    )
    (directory / "request.json").write_text(
        json.dumps(
            {
                "kind": kind,
                "expected_input_id": "frozen-input",
                "expected_result_id": result_id,
                "result_directory": str((prediction.root / "run").resolve()) if result_id else None,
                "draws": 2,
                "seed": 42,
                "replication_law": "language_mean_linear_predictor_bernoulli",
                "replication_version": "v1",
            }
        )
    )
    return directory


def assert_published_check(prediction, overview, original):
    assert overview["status"] == "complete"
    assert [row["dimension"] for row in overview["value"]["groups"]] == ["overall"]
    assert overview["deferred_evidence_refs"]
    restored = prediction.service.predictive_review(
        "owner", "research", overview["input_job_id"], overview["input_id"],
        original.kind, overview["result_handle"], overview["content_result_id"],
        edition=overview["edition"],
    )
    assert restored == original.model_dump(mode="json")


@pytest.mark.parametrize("kind", ["prior", "posterior"])
@pytest.mark.parametrize(
    "status,expected",
    [
        ("starting", "running"),
        ("running", "running"),
        ("failed", "failed"),
        ("stopped", "stopped"),
    ],
)
def test_predictive_reads_actual_incomplete_state_and_recovers_without_refitting(
    prediction, kind, status, expected
):
    saved_prediction(prediction, kind, status)
    review = prediction.read(kind)
    assert review["status"] == expected and review["value"] is None
    directory = saved_prediction(prediction, kind, "complete")
    value = request(kind=kind, result_id="original-result" if kind == "posterior" else None)
    (directory / "review.json").write_text(value.model_dump_json())
    completed = prediction.read(kind)
    assert_published_check(prediction, completed, value)
    prediction.service._input_binding.assert_called_with(
        "owner", "research", "input-job", "frozen-input"
    )


def test_requested_predictions_before_directory_creation_are_not_missing_evidence(prediction):
    assert prediction.read("prior")["status"] == "running"
    assert prediction.read("posterior")["status"] == "not_ready"
    prediction.service.job.return_value["status"] = "succeeded"
    prediction.service.job.return_value["predictive"]["prior"] = "not_computed"
    assert prediction.read("prior")["status"] == "not_performed"


@pytest.mark.parametrize("status", ["failed", "stopped", "available"])
def test_missing_prediction_uses_recorded_outcome_without_hiding_missing_complete_artifact(
    prediction, status
):
    prediction.service.job.return_value["status"] = "succeeded"
    prediction.service.job.return_value["predictive"]["prior"] = status
    if status == "available":
        with pytest.raises(AssetChangedError):
            prediction.read("prior")
    else:
        assert prediction.read("prior")["status"] == status


def test_prediction_published_between_file_and_job_reads_is_available(prediction):
    value = request(kind="prior", result_id=None)

    def publish(*_args):
        directory = saved_prediction(prediction, "prior", "complete")
        (directory / "review.json").write_text(value.model_dump_json())
        return {
            **prediction.service.job.return_value,
            "status": "succeeded",
            "predictive": {"prior": "available"},
        }

    prediction.service.job.side_effect = publish
    review = prediction.read("prior")
    assert_published_check(prediction, review, value)


@pytest.mark.parametrize("kind", ["prior", "posterior"])
def test_incomplete_prediction_still_checks_real_bindings_and_access(prediction, kind):
    saved_prediction(prediction, kind, "running", bad_binding=True)
    with pytest.raises(AssetChangedError):
        prediction.read(kind)
    prediction.service._input_binding.side_effect = InvalidAuthorizationError("Foreign research")
    with pytest.raises(InvalidAuthorizationError):
        prediction.read(kind)
