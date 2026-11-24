"""Adopt the published starting design when measurements enter a shared plan."""

from grammosaic.app.relationships.defaults import design_defaults
from grammosaic.data.measurements.selection import selected_code
from grammosaic.data.measurements.semantics import code_key, numeric_measurement
from grammosaic.research.objects import PlanDefinition


def substantive_codes(reading, included_codes=None):
    rules = {
        code_key(rule.code): rule.semantic
        for interpretation in reading.interpretations
        for rule in interpretation.category_rules
    }
    return [
        category
        for category in reading.measurement.value_domain.categories
        if rules.get(code_key(category.code)) == "substantive"
        and selected_code(category.code, included_codes)
    ]


def adopt_starting_design(
    definition, variable_ids, read_variables, *, newly_added=(), category_selections=None
):
    """Persist explicit starting choices; never infer a multicategory Y event."""
    category_selections = category_selections or {}
    value = definition.model_dump(mode="json")
    defaults = design_defaults().model_dump(mode="json")
    value["intercept_prior"] = {
        key: (value["intercept_prior"] or {}).get(key, default)
        if (value["intercept_prior"] or {}).get(key) is not None
        else default
        for key, default in defaults["intercept_prior"].items()
    }
    # A drag-add adopts a starting representation once. Later saves never re-add
    # removed terms or disabled dependence blocks from retained shelf materials.
    existing = {term["variable_id"] for term in value["terms"]}
    wanted = list(
        dict.fromkeys(
            [*newly_added, *([value["y_id"]] if value["y_id"] and not value["y_codes"] else [])]
        )
    )
    readings = (
        {reading.measurement.id: reading for reading in read_variables(wanted)} if wanted else {}
    )
    missing = [
        identity
        for identity in newly_added
        if identity not in existing
        and identity != value["y_id"]
        and readings[identity].measurement.object_kind in {"language", "society"}
    ]
    for identity in missing:
        reading = readings[identity]
        measurement = reading.measurement
        if numeric_measurement(measurement):
            term = dict(
                variable_id=identity,
                kind="continuous",
                transform="identity",
                unit=measurement.value_domain.unit,
                scale={"kind": "language_weighted_sd"},
                prior=defaults["continuous_prior"],
                representation_reason="按实际采用的数值测量建立连续项。",
            )
        else:
            term = dict(
                variable_id=identity,
                kind="nominal",
                code_ids=[
                    str(category.code)
                    for category in substantive_codes(
                        reading, category_selections.get(reading.measurement.id)
                    )
                ],
                prior=defaults["category_prior"],
                ordered_code_ids=None,
                representation_reason="按实际采用的实质类别建立自由索引表示。",
            )
        value["terms"].append(term)
    for term in value["terms"]:
        prior = (
            defaults["continuous_prior"]
            if term["kind"] == "continuous"
            else defaults["category_prior"]
        )
        term["prior"] = {
            key: (term["prior"] or {}).get(key)
            if (term["prior"] or {}).get(key) is not None
            else default
            for key, default in prior.items()
        }
    if value["y_id"] in readings:
        reading = readings[value["y_id"]]
        categories = substantive_codes(reading, category_selections.get(reading.measurement.id))
        binary = {
            str(category.code): int(category.label)
            for category in categories
            if category.label in {"0", "1"}
        }
        derivation = reading.measurement.derivation
        explicit_binary = derivation is not None and (
            derivation.operation == "binary"
            or (
                derivation.operation == "composite"
                and derivation.parameters.get("mode") in {"any", "all"}
            )
        )
        if explicit_binary and {str(category.code) for category in categories} == {"0", "1"}:
            binary = {str(category.code): int(str(category.code)) for category in categories}
        if len(categories) == 2 and len(binary) == 2 and set(binary.values()) == {0, 1}:
            value["y_codes"] = binary
    return PlanDefinition.model_validate(value)
