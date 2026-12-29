"""Source measurement reading for exploration, independent of presentation cards."""

from math import isfinite

from grammosaic.data.exploration.sampling import has_source_record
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


def source_code_counts(rows, definition):
    """Count the already interpreted rows, including duplicates but never coverage gaps."""
    counts = {}
    literals = {}
    original_categories = (
        definition and not definition.derivation and definition.value_domain.categories
    )
    for row in rows:
        if not has_source_record(row):
            continue
        key = code_key(row.raw_code)
        item = counts.setdefault(key, {"code": row.raw_code, "count": 0, "semantic_counts": {}})
        item["count"] += 1
        meanings = item["semantic_counts"]
        meanings[row.semantic] = meanings.get(row.semantic, 0) + 1
        if len(meanings) == 1:
            item.update(semantic=row.semantic, support=row.support, reason=row.semantic_reason)
        else:
            item.update(
                semantic="mixed",
                support="conflicting",
                reason="One code has observations with distinct interpreted meanings",
            )
        if original_categories and row.value_present:
            cells = literals.setdefault(key, {})
            cell = cells.setdefault(
                code_key(row.raw_value), {"value": row.raw_value, "observations": 0}
            )
            cell["observations"] += 1
    for key, cells in literals.items():
        counts[key]["source_cell_counts"] = list(cells.values())
    return list(counts.values())


def load_measurement(read_assets, identifier):
    """Read one declared definition without scanning its observation table."""
    read_assets.check()
    return read_assets.definition(identifier)
