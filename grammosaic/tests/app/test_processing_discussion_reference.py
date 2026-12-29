"""Processing attachments may discuss a working copy without saving or executing it."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.discussion_contracts import (
    ExplorationReference,
    ProcessingDraftReference,
)
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.measurements import adopt_materials
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


@pytest.fixture
def draft_service(clients, monkeypatch):
    client, _, _ = clients
    service = client.app.state.research
    study = create(client)["id"]
    variables = adopt_materials(
        client, "/api/researches/" + study, monkeypatch,
        [{"id": "dplace:" + name, "sha256": name} for name in ("X", "Z")],
    )
    draft = {
        "variables": variables,
        "focus": {"variable_ids": [variables[0]["id"]]},
        "transform_draft": {
            "input_variable_ids": [item["id"] for item in variables],
            "method": {"kind": "composite", "mode": "mean", "unit": "score"},
            "estimation_basis": "common_sample",
            "name": "Draft mean",
        },
    }
    with service.database.session() as session:
        yield service, session.get(ResearchRecord, study), draft


def assert_readable(service, record, snapshot, source):
    request, inputs, _ = service.exploration_parameters(
        record.owner_id, record.id, snapshot["read_query"]
    )
    (material, reading), = inputs
    assert request.variables == [source["id"]]
    assert reading.measurement.id == source["measurement"]["id"]
    assert snapshot["read_query"]["input_materials"] == [source]
    assert material["scope"] == source["scope"]
    assert material["adoption"] == source["adoption"]


def test_discuss_transformation_without_promoting_inputs_or_saving_the_draft(draft_service):
    service, record, draft = draft_service
    before = deepcopy(record.payload)
    source, other = draft["variables"]
    snapshot = freeze_reference(
        service, record.owner_id, record.id, ProcessingDraftReference(draft=draft)
    )
    assert set(snapshot["measurement_readings"]) == {source["id"], other["id"]}
    assert "value" not in snapshot
    draft["transform_draft"]["method"]["mode"] = "sum"
    assert snapshot["request"]["draft"]["transform_draft"]["method"]["mode"] == "mean"
    assert_readable(service, record, snapshot, source)
    check_discussion_references(record, [snapshot, snapshot])
    assert record.payload == before
    assert not service.get(record.owner_id, record.id, include_processing=True)["processing_drafts"]


def test_can_discuss_processing_without_a_descriptive_focus(draft_service):
    service, record, draft = draft_service
    draft["focus"]["variable_ids"] = []
    snapshot = freeze_reference(
        service, record.owner_id, record.id, ProcessingDraftReference(draft=draft)
    )
    assert snapshot["read_query"] is None
    assert snapshot["request"]["draft"]["variables"] == draft["variables"]
    assert len(snapshot["measurement_readings"]) == 2
    check_discussion_references(record, [snapshot])


def test_descriptive_reading_is_frozen_and_belongs_to_actual_variables(draft_service):
    service, record, draft = draft_service
    first = draft["variables"][0]
    request = ExplorationReference(
        query={"variables": [first["id"]]},
        reading={"view": "distribution", "variable_id": "dplace:X"},
    )
    with pytest.raises(ConflictError, match="描述读法"):
        freeze_reference(
            service, record.owner_id, record.id,
            request.model_copy(
                update={"reading": request.reading.model_copy(update={"variable_id": "dplace:Z"})}
            ),
        )
    snapshot = freeze_reference(service, record.owner_id, record.id, request)
    check_discussion_references(record, [snapshot])
    assert snapshot["request"]["reading"] == dict(
        view="distribution", variable_id="dplace:X", column_id=first["id"]
    )
    assert_readable(service, record, snapshot, first)


def test_exploration_requires_adoption_for_every_sample_column(draft_service):
    service, record, draft = draft_service
    first, second = draft["variables"]
    second["adoption"] = None
    request = ExplorationReference(query={
        "variables": [first["id"]], "sample_variables": [first["id"], second["id"]],
        "input_materials": [first, second],
    })
    with pytest.raises(InvalidInputError, match="adoption"):
        freeze_reference(service, record.owner_id, record.id, request)


def test_local_names_and_new_focus_do_not_change_the_underlying_materials(draft_service):
    service, record, draft = draft_service
    before = deepcopy(record.payload)
    first, second = draft["variables"]
    first["name"] = "A working name"
    draft["focus"]["variable_ids"] = [second["id"]]
    snapshot = freeze_reference(
        service, record.owner_id, record.id, ProcessingDraftReference(draft=draft)
    )
    first["name"] = "Changed later"
    check_discussion_references(record, [snapshot])
    assert record.payload == before
    assert_readable(service, record, snapshot, second)
    assert snapshot["request"]["draft"]["variables"][0]["name"] == "A working name"


def test_draft_cannot_borrow_a_different_columns_adoption(draft_service):
    service, record, draft = draft_service
    first, other = draft["variables"]
    first["adoption"] = other["adoption"]
    with pytest.raises(InvalidInputError, match="different material"):
        freeze_reference(service, record.owner_id, record.id, ProcessingDraftReference(draft=draft))


def test_draft_rejects_an_unadopted_measurement(draft_service):
    service, record, draft = draft_service
    draft["variables"][0]["measurement"] = dict(id="dplace:foreign", sha256="foreign")
    with pytest.raises(ConflictError, match="所选变量保存到本研究"):
        freeze_reference(service, record.owner_id, record.id, ProcessingDraftReference(draft=draft))


def test_focus_must_belong_to_the_attached_draft(draft_service):
    _, _, draft = draft_service
    draft["focus"]["variable_ids"] = ["absent"]
    with pytest.raises(ValidationError):
        ProcessingDraftReference(draft=draft)
