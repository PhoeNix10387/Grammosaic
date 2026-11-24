"""Read saved transform input/output facts without source reads or calculation."""

from collections import Counter, defaultdict

from pydantic import ValidationError

from grammosaic.data.exploration.descriptive import distribution
from grammosaic.data.exploration.sampling import reason
from grammosaic.data.exploration.types import (
    ComparisonObservation,
    ComparisonRow,
    ComparisonValue,
    ComparisonVariable,
    ExplorationObservation,
    TransformComparison,
    TransformProduct,
)
from grammosaic.data.measurements.models import MeasurementDefinition
from grammosaic.errors import InvalidInputError


def compare_transform(
    product: TransformProduct, cards: list[MeasurementDefinition]
) -> TransformComparison:
    """Align this product's recorded inputs and outputs by original object key."""
    ids = product.input_variable_ids
    by_id = {card.id: card for card in cards}
    if not set(ids) <= by_id.keys():
        raise InvalidInputError("Transform comparison requires every saved input definition")
    if product.variable_id in ids:
        raise InvalidInputError("Transform comparison requires a distinct output identity")
    if product.command.method.kind == "code":
        raise InvalidInputError("Code measurements do not support saved transform comparison")
    by_id[product.variable_id] = product.definition
    variables = [*ids, product.variable_id]
    groups = defaultdict(lambda: defaultdict(list))
    originals = {}
    units = set()
    for output in product.observations:
        if output.variable_id != product.variable_id:
            raise InvalidInputError("Saved transform output has an inconsistent variable identity")
        inputs = (output.raw_record or {}).get("inputs")
        if not isinstance(inputs, dict) or set(inputs) != set(ids):
            raise InvalidInputError(
                "Saved transform comparison requires recorded raw_record.inputs"
            )
        for identifier in ids:
            records = inputs[identifier]
            if not isinstance(records, list):
                raise InvalidInputError("Saved transform input observations must be a list")
            for record in records:
                try:
                    original = ExplorationObservation.model_validate(record)
                except ValidationError as exc:
                    raise InvalidInputError("Saved transform input observation is invalid") from exc
                if (
                    original.variable_id != identifier
                    or original.object_key != output.object_key
                    or original.unit != output.unit
                ):
                    raise InvalidInputError("Saved transform input and output identities disagree")
                groups[output.object_key][identifier].append(original)
        groups[output.object_key][product.variable_id].append(output)
        originals.setdefault(output.object_key, output)
        units.add(output.unit)
    if len(units) > 1:
        raise InvalidInputError("Saved transform comparison requires one original record unit")
    rows = []
    for key, group in groups.items():
        values = {}
        for identifier in variables:
            records = group.get(identifier, [])
            why = reason(records) if records else "no_observation"
            values[identifier] = ComparisonValue(
                value=records[0].value if why == "usable" else None,
                reason=why,
                observations=[
                    ComparisonObservation(
                        **record.model_dump(
                            include={
                                "observation_id",
                                "value",
                                "raw_value",
                                "raw_code",
                                "status",
                                "unit_usable",
                                "transform_reason",
                            }
                        )
                    )
                    for record in records
                ],
            )
        rows.append(
            ComparisonRow(
                object_key=key,
                name=originals[key].name,
                unit=originals[key].unit,
                values=values,
            )
        )
    summaries = []
    for identifier in variables:
        counts = Counter(row.values[identifier].reason for row in rows)
        valid = [
            (row.values[identifier].value, 1.0)
            for row in rows
            if row.values[identifier].reason == "usable"
        ]
        summaries.append(
            ComparisonVariable(
                variable_id=identifier,
                name=by_id[identifier].name,
                measurement_unit=by_id[identifier].value_domain.unit,
                distribution=distribution(
                    by_id[identifier],
                    valid,
                    len(rows) - len(valid),
                    {key: count for key, count in counts.items() if key != "usable"},
                ),
            )
        )
    return TransformComparison(
        variable_id=product.variable_id,
        method=product.command.method,
        scope=product.command.scope,
        unit=next(iter(units), None),
        variables=summaries,
        rows=rows,
        conditions=[
            "Inputs are the actual observations recorded in this saved product; "
            "no source reread or transform execution occurs.",
            "Rows align original object keys; each variable distribution counts its own "
            "uniquely usable original objects once.",
            "Duplicate observations remain unresolved and retain their original composition; "
            "unavailable values are not imputed.",
            "Only objects recorded in this product are compared; "
            "estimation membership does not restrict this read.",
        ],
    )
