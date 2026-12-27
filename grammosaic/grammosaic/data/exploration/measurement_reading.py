"""Source measurement reading for exploration, independent of presentation cards."""

import json
from math import isfinite

from grammosaic.data.measurements.semantics import code_key
from grammosaic.data.measurements.semantics import numeric_measurement as numeric_definition
from grammosaic.errors import InvalidInputError


def display_codes(values, column):
    """Resolve a text-only selector to its unique original code in this column."""
    codes = {}
    for value in values:
        if value is None:
            continue
        text = str(value)
        original = codes.setdefault(text, value)
        if type(original) is not type(value) and code_key(original) != code_key(value):
            raise InvalidInputError(
                f"Ambiguous category {text!r} in {column}. The original codes "
                f"{code_key(original)} and {code_key(value)} have the same display text. "
                "Assign distinct category codes before selecting or grouping them."
            )
    return codes


def measurement_value(definition, *, value, code, physical_state, semantic, interpretations=()):
    numeric = numeric_definition(definition, interpretations)
    raw = value if numeric or not definition.value_domain.categories else code
    if semantic != "substantive" or physical_state != "present":
        return None
    if numeric:
        try:
            number = float(raw)
        except (ValueError, TypeError):
            return None
        return number if isfinite(number) else None
    return str(raw) if raw is not None else None


def observation_status(value, semantic):
    """Classify one observed cell before any selection of categories or objects."""
    if semantic == "substantive" and value is not None:
        return "usable"
    if semantic in {"substantive", "uninterpreted"}:
        return "undetermined"
    return semantic


def observation_value(definition, interpreted, *, interpretations=()):
    observation = interpreted.observation
    if observation.conditions.get("number_error") is not None:
        return None
    return measurement_value(
        definition,
        value=observation.conditions.get("value_number", observation.value),
        code=observation.code,
        physical_state=observation.physical_state,
        semantic=interpreted.semantic,
        interpretations=interpretations,
    )


def source_code_counts(observations, definition=None, interpretations=()):
    """Count originals, preserving JSON code identity including null and repeated codes."""
    counts = {}
    literal_counts = {}
    if definition is not None:
        from grammosaic.data.measurements.semantics import compile_interpretation

        interpret = compile_interpretation(definition, interpretations)
    for observation in observations:
        code = observation.code
        identity = json.dumps(code, sort_keys=True, ensure_ascii=False)
        if identity not in counts:
            counts[identity] = {"code": code, "count": 0}
        item = counts[identity]
        item["count"] += 1
        if (definition is not None and definition.value_domain.categories
                and "raw_value" in observation.conditions):
            # Count the source cell before missing markers are decoded. No row is
            # a coverage fact and does not contribute a synthetic null here.
            literal = observation.conditions["raw_value"]
            key = json.dumps(literal, sort_keys=True, ensure_ascii=False)
            by_literal = literal_counts.setdefault(identity, {})
            raw = by_literal.setdefault(key, {"value": literal, "observations": 0})
            raw["observations"] += 1
        if definition is not None:
            meaning = interpret(observation)
            semantics = item.setdefault("semantic_counts", {})
            semantics[meaning.semantic] = semantics.get(meaning.semantic, 0) + 1
            if len(semantics) == 1:
                item.update(
                    semantic=meaning.semantic, support=meaning.support, reason=meaning.reason
                )
            else:
                item.update(
                    semantic="mixed",
                    support="conflicting",
                    reason="Original code has observations with distinct interpreted meanings",
                )
    for identity, literals in literal_counts.items():
        counts[identity]["source_cell_counts"] = list(literals.values())
    return list(counts.values())


def load_measurement(read_assets, identifier):
    """Read one declared definition without scanning its observation table."""
    read_assets.check()
    return read_assets.definition(identifier)
