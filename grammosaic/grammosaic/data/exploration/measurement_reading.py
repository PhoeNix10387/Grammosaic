"""Source measurement reading for exploration, independent of presentation cards."""

import json
from math import isfinite

from grammosaic.data.measurements.semantics import numeric_measurement as numeric_definition
from grammosaic.data.measurements.source import MeasurementSource


def source_measurement(source, identifier, parameter_id, *, society=False, reader=None):
    reader = reader or MeasurementSource(source)
    # Declaration names belong to the prepared source schema, not inferred labels.
    table = reader._role("ParameterTable")
    key = reader._column(table, "id")["name"]
    parameters = [
        r["payload"] for r in reader.definition_rows(table) if r["payload"].get(key) == parameter_id
    ]
    if len(parameters) != 1:
        raise ValueError("Expected one source parameter")
    parameter = parameters[0]
    definition = reader.cldf_measurement(
        parameter_id,
        measurement_id=identifier,
        object_kind="society" if society else "language",
        observation_unit="original_society_record" if society else "original_language_record",
        unit_field="unit" if "unit" in parameter else None,
        scale_field=next((f for f in ("type", "data") if parameter.get(f)), None),
    )
    return reader, definition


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
    return measurement_value(
        definition,
        value=observation.value,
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
    from pathlib import Path

    from grammosaic.data.sources.database import SourceDatabase
    from grammosaic.data.sources.foundation import FoundationData

    read_assets.check()
    if isinstance(read_assets, FoundationData):
        return read_assets.definition(identifier)
    card = read_assets.variables([identifier])[0]
    source = SourceDatabase(
        Path(read_assets.manifest["data_root"]) / "databases/prepared" / card.database
    )
    read_assets.dependency_digest(source.path)
    parameter_id = next(iter(card.reading.selector.values()))
    _, definition = source_measurement(
        source, identifier, parameter_id, society=card.database == "dplace"
    )
    read_assets.check()
    return definition
