"""Resolve adopted materials and freeze their meanings inside preparation creation."""

from grammosaic.data.measurements.models import ContentReference
from grammosaic.data.measurements.semantics import code_key
from grammosaic.data.measurements.store import adoption_reference
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.measurement_interpretations import store_for


def preparation_materials(record, variables, *, plan=None, material_ids=None):
    """Resolve exact adopted materials, with no implicit choice between scoped readings."""
    registry = {item["id"]: item for item in record.payload["materials"]}
    if plan is not None:
        selected = [
            registry[item["id"]]
            for item in plan["variables"]
            if item["measurement"]["id"] in variables
        ]
        if material_ids is not None and set(material_ids) != {item["id"] for item in selected}:
            raise InvalidInputError("Requested materials differ from the selected analysis")
    elif material_ids is not None:
        if len(set(material_ids)) != len(material_ids) or not set(material_ids) <= registry.keys():
            raise InvalidInputError(
                "Preparation requires distinct materials owned by this research"
            )
        selected = [registry[identity] for identity in material_ids]
    else:
        selected = []
        for identity in variables:
            candidates = [
                item for item in registry.values() if item["measurement"]["id"] == identity
            ]
            if len(candidates) != 1:
                raise InvalidInputError(
                    f"Select an exact adopted material for {identity}; "
                    "add it to the research first, or supply material_ids "
                    "when several scopes/readings exist"
                )
            selected.append(candidates[0])
    if len(selected) != len(variables) or {item["measurement"]["id"] for item in selected} != set(
        variables
    ):
        raise InvalidInputError("Preparation variables must exactly match the selected materials")
    return selected


def freeze_preparation(session, record, identity, materials, parameters):
    """Freeze selected meanings and scopes in the job-creation transaction."""
    store = store_for(session)
    for material in materials:
        if not material.get("adoption"):
            raise InvalidInputError("Preparation requires an adopted measurement reading")
        reference = ContentReference.model_validate(material["adoption"])
        adoption = store.adoption(record.id, material["id"])
        if adoption_reference(adoption) != reference:
            raise ConflictError("Preparation requires the material's current saved adoption")
        if adoption.measurement.id != material["measurement"]["id"]:
            raise ConflictError("Saved adoption refers to a different material measurement")
        if adoption.scope != material["scope"] or code_key(adoption.included_codes) != code_key(
            material.get("included_codes")
        ):
            raise ConflictError("Saved material scope differs from its actual adoption")
    execution = store.freeze_input(
        record.id, identity, [m["id"] for m in materials], parameters=parameters
    )
    definitions = {a.measurement.id: store.definition(a.measurement) for a in execution.materials}
    interpretations = {
        a.measurement.id: [store.interpretation(ref) for ref in a.interpretations]
        for a in execution.materials
    }
    return execution, definitions, interpretations
