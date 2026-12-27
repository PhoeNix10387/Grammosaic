"""Discussion retains draft semantics without executing a transformation."""

from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussion_contracts import ExplorationReference, TrialReference
from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
from grammosaic.errors import ConflictError
from grammosaic.research.materials import exploration_query
from grammosaic.research.objects import ResearchTrial
from grammosaic.research.workspace import ResearchService


@pytest.fixture
def draft_service():
    variables = [
        dict(
            id="draft:" + name,
            name=name,
            measurement=dict(id="dplace:" + name, sha256=name),
            scope=dict(kind="society"),
        )
        for name in ("X", "Z")
    ]
    record = SimpleNamespace(
        payload=dict(
            materials=[],
            plans=[],
            bag=[],
            trial=ResearchTrial.model_validate(
                dict(
                    id="trial",
                    version=1,
                    variables=variables,
                    focus=dict(variable_ids=["draft:X"], sample_variables=None),
                    transform_draft=dict(
                        input_variable_ids=["draft:X", "draft:Z"],
                        method=dict(kind="composite", mode="mean", unit="score"),
                        estimation_basis="common_sample",
                        name="Draft mean",
                    ),
                )
            ).model_dump(mode="json"),
        )
    )

    def owned(session, owner, research_id):
        assert owner == "owner" and research_id == "study"
        return record

    service = SimpleNamespace(
        database=SimpleNamespace(session=lambda: nullcontext(None)),
        owned=owned,
        require_adopted_variables=lambda record, ids: ResearchService.require_adopted_variables(
            None, record, ids
        ),
        normalize_material_scopes=lambda variables, established: None,
        validate_measurements=lambda record, measurements: None,
    )
    return service, record


def test_trial_freezes_all_processing_inputs_without_adopting_draft(draft_service):
    service, record = draft_service
    before = deepcopy(record.payload)
    snapshot = freeze_reference(
        service,
        "owner",
        "study",
        TrialReference(
            draft={k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
        ),
    )
    assert record.payload == before
    assert snapshot["value"]["transform_draft"]["method"]["mode"] == "mean"
    assert len(snapshot["materials"]) == 2
    register_discussion_references(record, [snapshot])
    assert record.payload["trial"] == before["trial"]
    record.payload["trial"]["transform_draft"]["method"]["mode"] = "sum"
    assert snapshot["value"]["transform_draft"]["method"]["mode"] == "mean"
    register_discussion_references(record, [snapshot])
    record.payload["trial"] = None
    assert exploration_query(record.payload, snapshot["read_query"]).variables == ["dplace:X"]
    assert {m["measurement"]["id"] for m in record.payload["materials"]} == {"dplace:X", "dplace:Z"}


def test_trial_can_discuss_processing_without_a_descriptive_focus(draft_service):
    service, record = draft_service
    record.payload["trial"]["focus"]["variable_ids"] = []
    snapshot = freeze_reference(
        service,
        "owner",
        "study",
        TrialReference(
            draft={k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
        ),
    )
    assert snapshot["read_query"] is None
    assert len(snapshot["materials"]) == 2


def test_descriptive_reading_is_frozen_and_belongs_to_actual_variables(draft_service):
    service, record = draft_service
    request = ExplorationReference(
        query=dict(variables=["draft:X"]), reading=dict(view="distribution", variable_id="dplace:X")
    )
    with pytest.raises(ConflictError, match="描述读法"):
        freeze_reference(
            service,
            "owner",
            "study",
            request.model_copy(
                update={"reading": request.reading.model_copy(update={"variable_id": "dplace:Z"})}
            ),
        )
    snapshot = freeze_reference(service, "owner", "study", request)
    register_discussion_references(record, [snapshot])
    record.payload["trial"] = None
    assert snapshot["request"]["reading"] == dict(
        view="distribution", variable_id="dplace:X", column_id="draft:X"
    )
    assert exploration_query(record.payload, snapshot["read_query"]).variables == ["dplace:X"]


def test_unsaved_trial_attachment_uses_its_own_focus_and_does_not_save(draft_service):
    service, record = draft_service
    draft = {k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
    draft = deepcopy(draft)
    record.payload["materials"] = [
        dict(id="source:" + item["id"], **{k: item[k] for k in ("measurement", "name", "scope")})
        for item in draft["variables"]
    ]
    record.payload["trial"] = None
    draft["focus"]["variable_ids"] = ["draft:Z"]
    before = deepcopy(record.payload)
    snapshot = freeze_reference(service, "owner", "study", TrialReference(draft=draft))
    assert record.payload == before
    assert snapshot["read_query"]["variables"] != ["draft:Z"]
    register_discussion_references(record, [snapshot])
    assert record.payload["trial"] is None
    assert record.payload["bag"] == before["bag"]
    assert record.payload["plans"] == before["plans"]
    assert exploration_query(record.payload, snapshot["read_query"]).variables == ["dplace:Z"]
    draft["variables"][0]["name"] = "changed"
    assert snapshot["value"]["variables"][0]["name"] == "X"


def test_trial_attachment_rejects_foreign_material_reference(draft_service):
    service, record = draft_service
    draft = {k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
    draft = deepcopy(draft)
    draft["variables"][0]["source_material_id"] = "foreign:material"
    with pytest.raises(ConflictError, match="材料来源"):
        freeze_reference(service, "owner", "study", TrialReference(draft=draft))


def test_trial_attachment_rejects_unadopted_measurement(draft_service):
    service, record = draft_service
    draft = {k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
    draft = deepcopy(draft)
    draft["variables"][0]["measurement"] = dict(id="dplace:foreign", sha256="foreign")
    with pytest.raises(ConflictError, match="所选变量保存到本研究"):
        freeze_reference(service, "owner", "study", TrialReference(draft=draft))


def test_trial_attachment_focus_must_belong_to_attached_draft(draft_service):
    _, record = draft_service
    draft = {k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
    draft = deepcopy(draft)
    draft["variables"] = [draft["variables"][0]]
    draft["focus"]["variable_ids"] = ["draft:Z"]
    draft["transform_draft"] = None
    with pytest.raises(ValidationError, match="focus"):
        TrialReference(draft=draft)


def test_discussing_local_names_does_not_rename_shared_materials(draft_service):
    service, record = draft_service
    draft = {k: v for k, v in record.payload["trial"].items() if k not in {"id", "version"}}
    snapshot = freeze_reference(service, "owner", "study", TrialReference(draft=draft))
    original = {**snapshot["materials"][0], "name": "Shared name"}
    record.payload["materials"] = [original]
    register_discussion_references(record, [snapshot])
    assert record.payload["materials"][0] == original
    assert len(record.payload["materials"]) == 2
    assert snapshot["value"]["variables"][0]["name"] == "X"
