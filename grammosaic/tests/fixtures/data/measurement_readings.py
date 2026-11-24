"""Actual synthetic definitions, readings and adoptions for formal preparation checks."""

from pathlib import Path

from grammosaic.data.exploration.measurement_reading import source_measurement
from grammosaic.data.measurements.models import Adoption, ExecutionInput
from grammosaic.data.measurements.semantics import default_interpretation
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.sources.database import SourceDatabase


def selected_readings(root, identifiers, *, products=None, scope=None):
    definitions, readings = {}, {}
    for identity in identifiers:
        if identity in (products or {}):
            product = products[identity]
            definition, actual = product.definition, [product.interpretation]
        else:
            source, parameter = identity.split(":", 1)
            _, definition = source_measurement(
                SourceDatabase(Path(root) / "databases/prepared" / source),
                identity,
                parameter,
                society=source == "dplace",
            )
            actual = [default_interpretation(definition)]
        definitions[identity], readings[identity] = definition, actual
    research = next(
        (value.research_id for value in definitions.values() if value.research_id), "synthetic"
    )
    execution = ExecutionInput(
        research_id=research,
        execution_id="synthetic-execution",
        materials=[
            Adoption(
                research_id=research,
                material_id="material:" + identity,
                measurement=content_reference(definition),
                interpretations=[content_reference(value) for value in readings[identity]],
                scope={"kind": definition.object_kind, **(scope or {})},
            )
            for identity, definition in definitions.items()
        ],
        parameters={"scope": scope or {}},
    )
    return dict(measurements=definitions, interpretations=readings, execution_input=execution)


def prepare_selected(root, identifiers, **kwargs):
    from grammosaic.data.samples.analysis_wide import prepare_analysis_wide

    actual = selected_readings(root, identifiers, products=kwargs.get("products"))
    return prepare_analysis_wide(root, identifiers, **actual, **kwargs)
