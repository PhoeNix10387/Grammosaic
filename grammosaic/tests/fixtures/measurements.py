"""Synthetic source definitions for research adoption tests."""

from grammosaic.data.measurements.models import (
    Category,
    MeasurementDefinition,
    SourceBinding,
    SourceIdentity,
    ValueDomain,
)


def definition(identity="source:x", *, name="Source measure", kind="language"):
    return MeasurementDefinition(
        id=identity,
        name=name,
        definition="Explicit synthetic measurement",
        object_kind=kind,
        observation_unit=f"original_{kind}_record",
        value_domain=ValueDomain(
            categories=[Category(code="a", label="Present"), Category(code="b", label="Unknown")]
        ),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source="synthetic", version="1"),
                table="values",
                object_fields=["Object_ID"],
                object_table="objects",
                object_key_fields=["ID"],
                value_path=["Value"],
                code_path=["Code"],
            )
        ],
    )


def adopt_materials(client, root, monkeypatch, measurements):
    """Adopt synthetic public measurements through the same shelf operation as the UI."""
    definitions = {
        item["id"]: definition(
            item["id"], name=item["id"],
            kind="society" if item["id"].startswith("dplace:") else "language",
        )
        for item in measurements
    }
    install_definitions(client.app.state.research, monkeypatch, definitions)
    response = client.post(root + "/bag", json={"variables": measurements})
    response.raise_for_status()
    by_id = {item["measurement"]["id"]: item for item in response.json()["materials"]}
    return [by_id[item["id"]] for item in measurements]


def install_definitions(service, monkeypatch, definitions):
    monkeypatch.setattr(service.evidence, "measurements", lambda values: None)
    monkeypatch.setattr(service.evidence, "check", lambda: None)
    monkeypatch.setattr(
        service.evidence.foundation, "definition", lambda identity: definitions[identity]
    )


def adopt_frozen_materials(session, record, materials, definitions, interpretations):
    """Install explicit synthetic adopted definitions for application lifecycle tests."""
    from grammosaic.data.measurements.models import Interpretation, MeasurementDefinition
    from grammosaic.data.measurements.store import content_reference
    from grammosaic.research.material_versions import SourceMeasurementReading
    from grammosaic.research.materials import adopt_materials

    readings = {}
    for material in materials:
        identity = material["measurement"]["id"]
        definition = MeasurementDefinition.model_validate(definitions[identity])
        values = [Interpretation.model_validate(v) for v in interpretations[identity]]
        readings[identity] = SourceMeasurementReading(
            measurement=definition,
            measurement_ref=content_reference(definition),
            interpretations=values,
            interpretation_refs=[content_reference(v) for v in values],
        )
    from grammosaic.research.material_versions import store_for

    adopt_materials(store_for(session), record, materials, readings=readings)


def bind_frozen_preparation(session, record, row, materials, definitions, interpretations):
    from grammosaic.research.preparation_adoptions import freeze_preparation

    adopt_frozen_materials(session, record, materials, definitions, interpretations)
    from grammosaic.research.materials import derive_scope

    execution, _, _ = freeze_preparation(
        session,
        record,
        row.id,
        materials,
        {"scope": derive_scope(materials).model_dump(mode="json")},
    )
    row.payload = {
        **row.payload,
        "input": {**row.payload["input"], "execution_input": execution.model_dump(mode="json")},
    }
    return row.payload


def source_materials(session, record, identities, *, y_id, sha256="test"):
    from grammosaic.data.measurements.semantics import default_interpretation
    from grammosaic.research.objects import Material

    values = [
        Material(
            id="material-" + identity,
            name=identity,
            measurement={"id": identity, "sha256": sha256},
            scope={
                "kind": "language"
                if identity == y_id or identity.startswith("grambank:")
                else "society"
            },
        ).model_dump(mode="json")
        for identity in identities
    ]
    definitions = {
        m["measurement"]["id"]: definition(m["measurement"]["id"], kind=m["scope"]["kind"])
        for m in values
    }
    adopt_frozen_materials(
        session,
        record,
        values,
        definitions,
        {k: [default_interpretation(v)] for k, v in definitions.items()},
    )
    record.payload = {**record.payload, "materials": values, "bag": [m["id"] for m in values]}
    return values


def preparation_foundation(service, monkeypatch, *, collection="EA", profiles=None):
    """Current source contract for queue and permission tests, with no source reads."""
    from types import SimpleNamespace as NS

    def source_definition(identity):
        value = definition(
            identity, kind="society" if identity.startswith("dplace:") else "language"
        )
        value.bindings[0].source.source = identity.partition(":")[0]
        return value

    assets = NS(
        id="assets",
        check=lambda: None,
        definition=source_definition,
        source_details=lambda identity: {"society_collections": [collection]},
        connections=NS(
            profiles=profiles or (lambda source: [{"collection_id": collection}]),
            areas=lambda: [{"Area": "A"}],
            classification_nodes=lambda: [],
        ),
    )
    monkeypatch.setattr(service.research, "exploration_assets", lambda: assets)
    return assets
