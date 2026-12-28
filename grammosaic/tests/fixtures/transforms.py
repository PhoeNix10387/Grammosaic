"""Small saved measurement products for application state checks."""

from grammosaic.data.exploration.types import TransformCommand, TransformProduct
from grammosaic.data.measurements.models import (
    Derivation,
    Interpretation,
    MeasurementDefinition,
    SourceBinding,
    SourceIdentity,
    ValueDomain,
)
from grammosaic.data.measurements.store import content_reference


def source_definition(identifier="dplace:X", name="X", object_kind="society"):
    return MeasurementDefinition(
        id=identifier,
        name=name,
        definition="Synthetic source measurement",
        object_kind=object_kind,
        observation_unit=f"original_{object_kind}_record",
        value_domain=ValueDomain(datatype="number", declared_scale="continuous", unit="source"),
        bindings=[
            SourceBinding(
                source=SourceIdentity(source="synthetic", version="test"),
                table="observations",
                object_fields=["object"],
                object_table="objects",
                object_key_fields=["ID"],
                value_path=["value"],
            )
        ],
    )


def product(variable_id="derived:test", assets_id="assets", research_id=None, inputs=None):
    inputs = inputs or [source_definition()]
    identities = [item.id for item in inputs]
    method = (
        {"kind": "reduction", "algorithm": "pca"}
        if len(inputs) > 1
        else {"kind": "numeric", "function": "ln"}
    )
    definition = MeasurementDefinition(
        id=variable_id,
        research_id=research_id,
        name="Saved log X",
        definition="Natural logarithm of X",
        object_kind="society",
        observation_unit="original_society_record",
        value_domain=ValueDomain(datatype="number", declared_scale="continuous", unit="ln(source)"),
        derivation=Derivation(
            inputs=[content_reference(item) for item in inputs],
            execution_ref=f"synthetic:{variable_id}",
            operation="numeric",
            parameters={"function": "ln"},
        ),
    )
    return TransformProduct(
        variable_id=variable_id,
        input_variable_ids=identities,
        source_variable_ids=identities,
        read_assets_id=assets_id,
        definition=definition,
        interpretation=Interpretation(
            id=f"interpretation:{variable_id}",
            research_id=research_id,
            measurement=content_reference(definition),
            author="Synthetic test",
            statement="Explicit logarithm output",
            basis="Saved numeric operation",
        ),
        input_definitions=inputs,
        command=TransformCommand(
            input_variable_ids=identities,
            output_variable_id=variable_id,
            method=method,
        ),
        fixed_parameters={"base": "e"},
        estimation_members=["s1"],
        operation_chain=[],
        counts={"usable": 1},
        observations=[],
    )


def saved_reduction():
    return dict(
        id="saved-pca",
        request=dict(input_variable_ids=["x", "z"], method=dict(kind="reduction", algorithm="pca")),
        read_assets_id="original-assets",
        input_definitions=[product().definition.model_dump(mode="json")],
        source_variable_ids=["x", "z"],
        fixed_parameters={"center": [12, 34]},
        estimation_members=["original-society"],
        counts={"usable": 1},
        components=[
            dict(
                index=1,
                name="PC1",
                eigenvalue=1,
                explained_ratio=1,
                cumulative_ratio=1,
                coefficients=[],
            )
        ],
        scores=[dict(object_key="original-society", values=[3], status="defined", reason=None)],
        observations=[],
        operation_chain=[],
    )
