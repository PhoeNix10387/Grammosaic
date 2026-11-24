"""Queued preparation freezes direct saved dependencies once across selected outputs."""

from types import SimpleNamespace as NS

import pytest

from grammosaic.app.preparations.contracts import PrepareCurrentSelection
from grammosaic.app.storage import PreparationRow, TransformRow
from grammosaic.data.exploration.types import StoredTransformCommand
from grammosaic.errors import ConflictError
from grammosaic.research.materials import publish_materials
from grammosaic.research.measurement_interpretations import product_reading, register_product
from grammosaic.research.objects import Material
from tests.fixtures.measurements import preparation_foundation
from tests.fixtures.transforms import product, source_definition
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_preparation_freezes_shared_mixed_source_dependencies(clients, monkeypatch):
    client, _, _ = clients
    research = client.app.state.relationships.research
    study = create(client)
    owner = client.get("/api/auth/me").json()["id"]
    assets = preparation_foundation(NS(research=research), monkeypatch)
    language = source_definition("grambank:Y", "Response", "language")
    society = source_definition("dplace:X", "Predictor", "society")
    for definition, source in ((language, "grambank"), (society, "dplace")):
        definition.bindings[0].source.source = source
    monkeypatch.setattr(
        assets,
        "definition",
        lambda identity: {language.id: language, society.id: society}[identity],
    )
    monkeypatch.setattr(research, "validate_measurements", lambda *args: None)
    monkeypatch.setattr(
        "grammosaic.research.material_scope.execution_scope", lambda assets, scope: scope
    )
    shared = product("derived:shared", research_id=study["id"], inputs=[language])
    shared.definition.object_kind = "language"
    shared.definition.observation_unit = "original_language_record"
    from grammosaic.data.measurements.store import content_reference

    shared.interpretation.measurement = content_reference(shared.definition)
    shared.source_variable_ids = [language.id]
    outputs = []
    for suffix in ("a", "b"):
        value = product(
            "derived:" + suffix, research_id=study["id"], inputs=[society, shared.definition]
        )
        value.source_variable_ids = [society.id, language.id]
        value.command = StoredTransformCommand(
            input_variable_ids=value.input_variable_ids,
            output_variable_id=value.variable_id,
            method={
                "kind": "code",
                "run_id": "saved-run",
                "artifact_name": "score.measurement.json",
                "artifact_sha256": "a" * 64,
                "input_file": "societies.json",
                "coverage": "full",
                "inputs": [
                    {
                        "file": "societies.json",
                        "variable_ids": [society.id],
                        "kind": "observations",
                        "sha256": "b" * 64,
                        "read_assets_id": "assets",
                        "query": {"variables": [society.id]},
                    }
                ],
                "anchor": {"file": "societies.json", "variable_id": society.id},
            },
        )
        outputs.append(value)
    with research.database.session() as session:
        record = research.owned(session, owner, study["id"])
        materials, readings = [], {}
        from tests.fixtures.measurements import adopt_frozen_materials

        response = Material(
            id="response",
            name="Response",
            measurement={"id": language.id, "sha256": "source"},
            scope={"kind": "language"},
        ).model_dump(mode="json")
        from grammosaic.data.measurements.semantics import default_interpretation

        adopt_frozen_materials(
            session,
            record,
            [response],
            {language.id: language},
            {language.id: [default_interpretation(language)]},
        )
        materials.append(response)
        for value in [shared, *outputs]:
            value = register_product(session, record, value)
            session.add(
                TransformRow(
                    variable_id=value.variable_id,
                    research_id=study["id"],
                    payload=value.model_dump(mode="json"),
                )
            )
            if value.variable_id != shared.variable_id:
                material = Material(
                    id=value.variable_id,
                    name=value.definition.name,
                    measurement={"id": value.variable_id, "sha256": "saved"},
                    scope={"kind": "society"},
                ).model_dump(mode="json")
                materials.append(material)
                readings[value.variable_id] = product_reading(value)
        publish_materials(record, materials, readings=readings)
        session.commit()
    command = PrepareCurrentSelection.model_validate(
        op(
            variables=[language.id, *[p.variable_id for p in outputs]],
            response_variable_id=language.id,
            society_collection_id="EA",
        )
    )
    with research.database.session() as session:
        prepared, created = research.preparations.create_in_session(
            session, owner, study["id"], command
        )
        assert created
        session.commit()
    with research.database.session() as session:
        binding = session.get(PreparationRow, prepared["id"]).binding
        assert set(binding["products"]) == {shared.variable_id, *[p.variable_id for p in outputs]}
        frozen = binding["products"][shared.variable_id]
        current = session.get(TransformRow, shared.variable_id)
        current.payload = {**current.payload, "fixed_parameters": {"changed": True}}
        session.commit()
    with research.database.session() as session:
        assert (
            session.get(PreparationRow, prepared["id"]).binding["products"][shared.variable_id]
            == frozen
        )

    with research.database.session() as session:
        current = session.get(TransformRow, shared.variable_id)
        changed = dict(
            current.payload["definition"], definition="A changed current scientific meaning"
        )
        from grammosaic.data.measurements.models import MeasurementDefinition

        interpretation = dict(
            current.payload["interpretation"],
            measurement=content_reference(
                MeasurementDefinition.model_validate(changed)
            ).model_dump(),
        )
        current.payload = {
            **current.payload,
            "definition": changed,
            "interpretation": interpretation,
        }
        session.commit()
    retry = command.model_copy(update={"operation_id": op()["operation_id"]})
    with research.database.session() as session:
        with pytest.raises(ConflictError, match="保存依赖"):
            research.preparations.create_in_session(session, owner, study["id"], retry)
        assert (
            session.get(PreparationRow, prepared["id"]).binding["products"][shared.variable_id]
            == frozen
        )
