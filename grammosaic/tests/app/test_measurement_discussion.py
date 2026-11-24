"""Discussion references retain exact adopted meanings across later material edits."""

import pytest

from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
from grammosaic.app.storage import ResearchRecord
from grammosaic.data.measurements.models import (
    Adoption,
    Category,
    CategoryInterpretation,
    Interpretation,
    MeasurementDefinition,
    SourceBinding,
    SourceIdentity,
    ValueDomain,
)
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import ConflictError
from grammosaic.research.measurement_interpretations import exploration_readings, store_for
from grammosaic.research.objects import ExplorationReference, ResearchExplorationQuery
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, seed_trial, trial_item


def adopt(session, record, material_id, semantic):
    definition = MeasurementDefinition(
        id="grambank:synthetic",
        name="Synthetic contrast",
        definition="Published contrast",
        object_kind="language",
        observation_unit="original_language_record",
        value_domain=ValueDomain(categories=[Category(code="a", label="Present")]),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source="grambank", version="synthetic"),
                table="values",
                object_fields=["language"],
                object_table="languages",
                object_key_fields=["ID"],
                value_path=["Value"],
                code_path=["Code"],
            )
        ],
    )
    interpretation = Interpretation(
        id="local-reading",
        measurement=content_reference(definition),
        research_id=record.id,
        author="synthetic-expert",
        statement="Explicit local interpretation",
        basis="Source evidence",
        category_rules=[
            CategoryInterpretation(
                code="a",
                semantic=semantic,
                support="project_interpreted",
                basis="Expert judgment",
            )
        ],
    )
    store = store_for(session)
    definition_ref = store.save_definition(definition)
    interpretation_ref = store.save_interpretation(interpretation)
    adoption = store.adopt(
        Adoption(
            research_id=record.id,
            material_id=material_id,
            measurement=definition_ref,
            interpretations=[interpretation_ref],
            scope={"kind": "language"},
        )
    )
    reading = {
        "measurement": definition_ref.model_dump(mode="json"),
        "interpretations": [interpretation_ref.model_dump(mode="json")],
    }
    record.payload = {
        **record.payload,
        "measurement_readings": {
            **record.payload.get("measurement_readings", {}),
            material_id: reading,
        },
    }
    for item in record.payload["materials"]:
        if item["id"] == material_id:
            item["adoption"] = adoption.model_dump(mode="json")
    trial = record.payload.get("trial")
    if trial:
        for item in trial["variables"]:
            if item["id"] == material_id:
                item["adoption"] = adoption.model_dump(mode="json")
    record.payload = dict(record.payload)
    return reading


@pytest.mark.parametrize("attachment_kind", ["exploration", "trial", "material"])
def test_adopted_trial_discussion_retains_meaning_after_original_changes(
    clients,
    monkeypatch,
    attachment_kind,
):
    client, _, _ = clients
    study = create(client)
    service = client.app.state.relationships.research
    monkeypatch.setattr(service, "validate_measurements", lambda *args: None)
    trial = seed_trial(
        client,
        f"/api/researches/{study['id']}",
        focus={"variable_ids": ["trial-original"]},
        variables=[
            trial_item(
                {"id": "grambank:synthetic", "sha256": "same"},
                identity="trial-original",
            )
        ],
    )
    with service.database.session() as session:
        record = session.get(ResearchRecord, study["id"])
        owner = record.owner_id
        if attachment_kind == "material":
            record.payload = {
                **record.payload,
                "materials": [
                    {
                        key: value
                        for key, value in trial["variables"][0].items()
                        if key in {"id", "measurement", "name", "scope", "adoption"}
                    }
                ],
            }
        original_reading = adopt(session, record, "trial-original", "substantive")
        session.commit()
    if attachment_kind == "trial":
        from grammosaic.app.research.discussion_contracts import TrialReference

        request = TrialReference(
            draft={key: value for key, value in trial.items() if key not in {"id", "version"}}
        )
    elif attachment_kind == "material":
        from grammosaic.app.research.discussion_contracts import MaterialReference

        request = MaterialReference(material_id="trial-original")
    else:
        request = ExplorationReference(query=ResearchExplorationQuery(variables=["trial-original"]))
    snapshot = freeze_reference(service, owner, study["id"], request)
    retained_id = (
        snapshot["value"]["id"]
        if attachment_kind == "material"
        else snapshot["read_query"]["variables"][0]
    )
    if attachment_kind == "material":
        assert retained_id == "trial-original"
        assert snapshot["measurement_reading"] == original_reading
    else:
        assert retained_id != "trial-original"
        assert snapshot["measurement_readings"] == {retained_id: original_reading}
    with service.database.session() as session:
        record = service.owned(session, owner, study["id"])
        register_discussion_references(record, [snapshot])
        session.commit()
    with service.database.session() as session:
        record = service.owned(session, owner, study["id"])
        adopt(session, record, "trial-original", "unknown")
        session.commit()
    changed = freeze_reference(service, owner, study["id"], request)
    changed_id = (
        changed["value"]["id"]
        if attachment_kind == "material"
        else changed["read_query"]["variables"][0]
    )
    assert (changed_id == retained_id) == (attachment_kind == "material")
    with service.database.session() as session:
        record = service.owned(session, owner, study["id"])
        _, readings = exploration_readings(
            session,
            study["id"],
            record.payload,
            ResearchExplorationQuery(
                variables=[retained_id],
                input_materials=[snapshot["value"]] if attachment_kind == "material" else None,
            ),
        )
        assert readings["grambank:synthetic"][0].category_rules[0].semantic == "substantive"
        if attachment_kind != "material":
            assert record.payload["measurement_readings"][retained_id] == original_reading
        with pytest.raises(ConflictError):
            register_discussion_references(record, [snapshot])
