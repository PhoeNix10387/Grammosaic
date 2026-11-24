"""HTTP and assistant read identical saved facts in an isolated research store."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import ResearchRecord, TransformRow
from grammosaic.assistant.tools.handlers.workspace import TransformRead, WorkspaceTools
from grammosaic.data.exploration.types import ExplorationObservation
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import NotFoundError
from grammosaic.research.objects import ResearchTrial
from tests.fixtures.transforms import product
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


def observation(variable_id, value, key):
    return ExplorationObservation(
        variable_id=variable_id,
        source="synthetic",
        source_version="test",
        unit="original_society_record",
        object_id=key,
        object_key="society:" + key,
        name=key,
        glottocode=None,
        family_root=None,
        family_name=None,
        classification_status="not_matched",
        latitude=None,
        longitude=None,
        observation_id="observation:" + key,
        ordinal=None,
        value_present=True,
        raw_value=str(value),
        raw_code=None,
        value=value,
        status="usable",
        unit_observation_count=1,
        unit_usable=True,
        raw_record={"saved": True},
    )


@pytest.fixture
def saved_comparison(clients, monkeypatch):
    a, b, _ = clients
    research = create(a)
    other = create(a)
    rid = research["id"]
    service = a.app.state.preparations.research
    parent = product("derived:saved_parent", research_id=rid)
    parent.definition.name = "Saved parent measurement"
    parent.definition.value_domain.unit = "saved parent unit"
    parent.interpretation.measurement = content_reference(parent.definition)
    child = product("derived:saved_child", research_id=rid)
    child.input_variable_ids = [parent.variable_id]
    child.input_definitions = [parent.definition.model_copy(deep=True)]
    child.input_interpretations = {
        parent.variable_id: [parent.interpretation.model_copy(deep=True)]
    }
    child.definition.derivation.inputs = [content_reference(parent.definition)]
    child.definition.derivation.input_interpretations = {
        parent.variable_id: [content_reference(parent.interpretation)]
    }
    child.interpretation.measurement = content_reference(child.definition)
    child.command.input_variable_ids = [parent.variable_id]
    for key, original_value, output_value in [("a", 25.0, 75.0), ("b", 0.0, None)]:
        original = observation(parent.variable_id, original_value, key)
        output = observation(child.variable_id, output_value, key)
        output.raw_record = {"inputs": {parent.variable_id: [original.model_dump(mode="json")]}}
        if output_value is None:
            output.value_present = False
            output.unit_usable = False
            output.status = "transform_undefined"
            output.transform_reason = "saved_undefined_reason"
        child.observations.append(output)
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        owner = record.owner_id
        record.payload = {
            **record.payload,
            "trial": ResearchTrial(id="existing-trial", version=3).model_dump(mode="json"),
        }
        for saved in (parent, child):
            session.add(
                TransformRow(
                    variable_id=saved.variable_id,
                    research_id=rid,
                    payload=saved.model_dump(mode="json"),
                )
            )
        session.commit()
        before = deepcopy(record.payload)

    def forbidden(*args, **kwargs):
        pytest.fail("Comparison must use saved facts without source reads or execution")

    monkeypatch.setattr("grammosaic.data.exploration.reader.read_observations", forbidden)
    monkeypatch.setattr("grammosaic.data.exploration.transforms.execute_transform", forbidden)
    # Every immediate input is saved: even requesting asset metadata would be wrong.
    monkeypatch.setattr(service.preparations.assets, "ready", forbidden)
    return a, b, service, owner, rid, other["id"], child, before


def test_http_and_assistant_share_saved_facts_and_leave_trial_unchanged(saved_comparison):
    a, _, service, owner, rid, _, child, before = saved_comparison
    response = a.get(f"/api/researches/{rid}/transforms/{child.variable_id}/comparison")
    assert response.status_code == 200, response.text
    tools = WorkspaceTools()
    tools.service = service
    ctx = SimpleNamespace(owner=owner, research_id=rid)
    actual = tools.workspace_transform_read(
        ctx,
        TransformRead(
            variable_id=child.variable_id,
            reading="comparison",
        ),
    )
    assert actual["value"] == response.json()
    value = actual["value"]
    assert value["variables"][0]["name"] == "Saved parent measurement"
    assert value["variables"][0]["measurement_unit"] == "saved parent unit"
    assert value["rows"][0]["values"][child.input_variable_ids[0]]["value"] == 25
    assert value["rows"][0]["values"][child.variable_id]["value"] == 75
    undefined = value["rows"][1]["values"][child.variable_id]
    assert undefined["value"] is None
    assert undefined["reason"] == "transform_undefined"
    assert undefined["observations"][0]["transform_reason"] == "saved_undefined_reason"
    with service.database.session() as session:
        record = session.get(ResearchRecord, rid)
        assert record.payload == before
        assert record.payload["trial"]["version"] == 3
        assert session.get(TransformRow, child.variable_id).payload == child.model_dump(mode="json")


def test_http_and_assistant_reject_other_owner_and_other_research(saved_comparison):
    a, b, service, owner, rid, other_id, child, _ = saved_comparison
    assert (
        b.get(f"/api/researches/{rid}/transforms/{child.variable_id}/comparison").status_code == 404
    )
    assert (
        a.get(f"/api/researches/{other_id}/transforms/{child.variable_id}/comparison").status_code
        == 404
    )
    tools = WorkspaceTools()
    tools.service = service
    for actual_owner, actual_research in [("different-owner", rid), (owner, other_id)]:
        with pytest.raises(NotFoundError):
            tools.workspace_transform_read(
                SimpleNamespace(owner=actual_owner, research_id=actual_research),
                TransformRead(variable_id=child.variable_id, reading="comparison"),
            )


@pytest.mark.parametrize("estimation,application", [(None, None), ([], []), (["a"], ["a", "b"])])
def test_overview_keeps_unknown_and_empty_populations_distinct(
    saved_comparison, estimation, application
):
    from grammosaic.research.transforms import product_storage, read_overview

    _, _, service, owner, rid, _, child, _ = saved_comparison
    child.estimation_status = "estimated" if estimation is not None else "not_declared"
    child.estimation_members = estimation
    child.application_members = application
    payload, summary = product_storage(child, [])
    with service.database.session() as session:
        session.get(TransformRow, child.variable_id).payload = payload
        record = session.get(ResearchRecord, rid)
        record.payload = {**record.payload, "products": [summary]}
        session.commit()
    overview = read_overview(service, owner, rid, child.variable_id)
    assert overview["estimation_object_count"] == (None if estimation is None else len(estimation))
    assert overview["application_object_count"] == (
        None if application is None else len(application)
    )
    assert overview["definition"] == child.definition.model_dump(mode="json")
    assert "estimation_members" not in overview
    assert "application_members" not in overview
    assert "observations" not in overview
    assert summary["definition"] == child.definition.definition
