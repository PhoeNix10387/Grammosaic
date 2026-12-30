"""Deterministic shared readings; these describe evidence, not analysis eligibility."""

import json
import math
import re

from grammosaic.data.measurements.dplace_codes import DPLACE_DECLARATIONS
from grammosaic.data.measurements.models import (
    CategoryInterpretation,
    Interpretation,
    InterpretedObservation,
    MeasurementDefinition,
    Observation,
    ValueInterpretation,
)
from grammosaic.data.measurements.store import content_reference


def code_key(value):
    """Compare original JSON codes without conflating booleans, numbers or strings."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def declaration(definition: MeasurementDefinition):
    """Scientific inputs shared by source references, adoptions and calculations."""
    content = definition.model_dump(mode="json", exclude={"evidence"})
    for binding in content["bindings"]:
        binding["source"].pop("version")
    for item in content["value_domain"]["categories"]:
        item.pop("evidence")
    return content


def same_declaration(left: MeasurementDefinition, right: MeasurementDefinition):
    """Source coordinates may move. A change in binding, domain or code type matters."""
    return code_key(declaration(left)) == code_key(declaration(right))


# Whole declarations only. In particular, 'Missing /p/' is a measured category.
_DECLARATIONS = {
    "unknown": "unknown",
    "don't know": "unknown",
    "do not know": "unknown",
    "not known": "unknown",
    "no data": "source_missing",
    "missing": "source_missing",
    "missing data": "source_missing",
    "not recorded": "source_missing",
    "not coded": "source_missing",
    "not applicable": "not_applicable",
    "insufficient data": "unknown",
    "insufficient information": "unknown",
    "insufficient data to code": "unknown",
    "insufficient information to code": "unknown",
    "insufficient information for coding": "unknown",
    "some information, but insufficient to code": "unknown",
    "some information but insufficient to code": "unknown",
    "uncertain": "uncertain",
}


def _normalized(text):
    return " ".join(text.casefold().replace("’", "'").strip(" .").split())


def _dplace_declaration(definition, category):
    """Reviewed CLDF codes. A code or an ordinal alone cannot establish meaning."""
    code = category.code
    if len(definition.bindings) != 1 or not isinstance(code, str):
        return None
    reviewed = DPLACE_DECLARATIONS.get(code)
    if reviewed is None:
        return None
    binding = definition.bindings[0]
    if (
        binding.source.source != "dplace"
        or binding.table != "observations"
        or binding.code_path != ["code_id"]
        or binding.selector.get("variable_id") != code.partition("-")[0]
        or not any(x.source == binding.source and x.table == "codes" for x in category.evidence)
    ):
        return None

    # Check both declarations to avoid carrying a meaning over a codebook revision.
    original = (_normalized(category.label or ""), _normalized(category.description or ""))
    expected = (_normalized(reviewed.name), _normalized(reviewed.description or reviewed.name))
    if original != expected:
        return None
    return CategoryInterpretation(
        code=code,
        semantic=reviewed.semantic,
        support="source_declared",
        basis=f"D-PLACE defines {code} as “{category.description}”.",
        evidence=category.evidence,
        known_information=category.description,
        unresolved_information=reviewed.unresolved_information,
    )


def _declared_semantic(text):
    """Recognize whole declarations and explicit alternatives, never a keyword alone."""
    if text in _DECLARATIONS:
        return _DECLARATIONS[text]
    parts = re.split(r",? or |\s*/\s*", text)
    if len(parts) != 2 or not all(parts):
        return None
    left, right = (_DECLARATIONS.get(part) for part in parts)
    if left and right:
        return left if left == right else "mixed"
    # A single negative category pooled with unavailable cases cannot establish absence.
    for part, other in ((parts[0], right), (parts[1], left)):
        if other in {"source_missing", "not_applicable"} and (
            part == "absent" or re.fullmatch(r"no [\w -]+", part)
        ):
            return "mixed"
    return None


def _numeric(text):
    if isinstance(text, bool):
        return False
    try:
        return math.isfinite(float(text))
    except (TypeError, ValueError):
        return False


def numeric_measurement(definition: MeasurementDefinition, interpretations=()) -> bool:
    domain = definition.value_domain
    if domain.declared_scale in {"ordinal", "nominal", "categorical"}:
        return False
    if domain.categories:
        if domain.declared_scale != "continuous":
            return False
        rules = {
            code_key(rule.code): rule for rule in default_interpretation(definition).category_rules
        }
        for interpretation in interpretations:
            validate_interpretation(definition, interpretation)
            rules.update((code_key(rule.code), rule) for rule in interpretation.category_rules)
        if any(
            rules[code_key(category.code)].semantic
            not in {"source_missing", "unknown", "not_applicable"}
            for category in domain.categories
        ):
            return False
    datatype = domain.datatype
    if isinstance(datatype, dict):
        datatype = datatype.get("base")
    return domain.declared_scale == "continuous" or datatype in {
        "integer",
        "decimal",
        "double",
        "float",
        "number",
        "nonNegativeInteger",
    }


def default_interpretation(definition: MeasurementDefinition) -> Interpretation:
    """Read explicit domain declarations, leaving unexplained bare codes unresolved."""
    domain = definition.value_domain
    rules = []
    for category in domain.categories:
        if declaration := _dplace_declaration(definition, category):
            rules.append(declaration)
            continue
        label = (category.label or "").strip()
        description = (category.description or "").strip()
        meanings = {_normalized(value) for value in (label, description) if value}
        declared = {text: _declared_semantic(text) for text in meanings}
        declarations = {meaning for meaning in declared.values() if meaning}
        substantive = any(
            not meaning and not _numeric(text) and text not in {"na", "n/a", "?", "-"}
            for text, meaning in declared.items()
        )
        if declarations and substantive:
            declarations.add("substantive")
        if len(declarations) > 1:
            semantic, support, basis = "mixed", "conflicting", "Source declarations disagree"
        elif declarations:
            semantic, support, basis = (
                declarations.pop(),
                "source_declared",
                "Explicit source declaration",
            )
        elif substantive:
            semantic, support, basis = (
                "substantive",
                "project_interpreted",
                "Meaning stated by source category",
            )
        elif _numeric(label) and domain.unit and definition.definition:
            semantic, support, basis = (
                "substantive",
                "project_interpreted",
                "Numeric category with explicit unit and measurement definition",
            )
        else:
            semantic, support, basis = (
                "uninterpreted",
                "insufficient",
                "Category meaning is not established by a bare code",
            )
        rules.append(
            CategoryInterpretation(
                code=category.code,
                semantic=semantic,
                support=support,
                basis=basis,
                evidence=category.evidence,
                unresolved_information=(
                    "Category meaning requires source evidence"
                    if semantic == "uninterpreted"
                    else None
                ),
            )
        )
    return Interpretation(
        id=f"{definition.id}:default-interpretation",
        measurement=content_reference(definition),
        research_id=definition.research_id,
        author="deterministic-source-reader",
        statement="Shared reading of source category declarations",
        basis="Exact measurement definition and original value-domain declarations",
        evidence=definition.evidence,
        category_rules=_merge_categories(rules, domain.categories),
    )


def _merge_categories(rules, categories):
    merged = {}
    originals = {}
    for rule, category in zip(rules, categories, strict=True):
        key = code_key(rule.code)
        signature = (category.label, category.description)
        if key in originals and (
            originals[key] != signature or merged[key].support == "conflicting"
        ):
            merged[key] = CategoryInterpretation(
                code=rule.code,
                semantic="mixed",
                support="conflicting",
                basis="Repeated source code has inconsistent category declarations",
                evidence=merged[key].evidence + rule.evidence,
            )
        else:
            merged[key] = rule
        originals[key] = signature
    return list(merged.values())


def validate_interpretation(definition, interpretation):
    if interpretation.measurement != content_reference(definition):
        raise ValueError("Interpretation refers to different measurement content")
    codes = {code_key(category.code) for category in definition.value_domain.categories}
    for rule in interpretation.category_rules:
        if code_key(rule.code) not in codes:
            raise ValueError("Interpretation category is not declared in the measurement domain")


def compile_value_interpretation(definition: MeasurementDefinition, interpretations=()):
    """Compile scientific meaning shared by source and saved derived values."""
    definition = MeasurementDefinition.model_validate(definition.model_dump())
    rules = {
        code_key(rule.code): rule for rule in default_interpretation(definition).category_rules
    }
    for interpretation in interpretations:
        validate_interpretation(definition, interpretation)
        rules.update(
            (code_key(rule.code), rule.model_copy(deep=True))
            for rule in interpretation.category_rules
        )
    missing_markers = {code_key(value) for value in definition.value_domain.missing_markers}
    numeric_domain = numeric_measurement(definition, interpretations)

    def read(*, value, code, physical_state) -> ValueInterpretation:
        key = code_key(code if code is not None else value)
        rule = rules.get(key)
        value_missing = code_key(value) in missing_markers
        if rule is not None:
            if value_missing and rule.semantic == "substantive":
                return ValueInterpretation(
                    semantic="mixed",
                    support="conflicting",
                    reason="Value-column missing marker conflicts with substantive category",
                )
            return ValueInterpretation(
                semantic=rule.semantic,
                support=rule.support,
                reason=rule.basis,
                known_information=rule.known_information,
                unresolved_information=rule.unresolved_information,
            )
        if value_missing:
            semantic, support, reason = (
                "source_missing",
                "source_declared",
                "Declared source missing marker",
            )
        elif physical_state != "present":
            semantic, support, reason = (
                "uninterpreted",
                "insufficient",
                "Physical absence does not establish a semantic missing reason",
            )
        elif numeric_domain and _numeric(value):
            semantic, support, reason = (
                "substantive",
                "project_interpreted" if definition.derivation else "source_declared",
                "Numeric output with explicit measurement derivation and scale"
                if definition.derivation
                else "Numeric observation with explicit measurement definition and scale",
            )
        else:
            semantic, support, reason = (
                "uninterpreted",
                "insufficient",
                "No established interpretation for the original value or code",
            )
        return ValueInterpretation(semantic=semantic, support=support, reason=reason)

    return read


def compile_interpretation(definition: MeasurementDefinition, interpretations=()):
    """Compile one exact source reading and retain its original observation identity."""
    reference = content_reference(definition)
    read_value = compile_value_interpretation(definition, interpretations)
    # Grambank's Basics of coding defines the original CLDF Value '?' as an
    # unknown answer. CSVW decodes the cell to null while retaining its token.
    grambank_bindings = {
        (binding.source.version, binding.table, tuple(binding.value_path))
        for binding in definition.bindings
        if binding.source.source == "grambank"
        and binding.table == "observations"
        and binding.value_path == ["value_raw"]
        and binding.code_path == ["code_id"]
        and "?" in definition.value_domain.missing_markers
    }

    def read(observation: Observation) -> InterpretedObservation:
        if observation.measurement != reference:
            raise ValueError("Observation refers to different measurement content")
        location = observation.location
        # A finite spelling can still violate a source bound or lose precision.
        # A category override cannot turn a failed source check into a valid number.
        if (error := observation.conditions.get("number_error")) is not None:
            return InterpretedObservation(
                observation=observation,
                semantic="uninterpreted",
                support="conflicting",
                reason=f"Source numeric validation failed ({error})",
                unresolved_information=error,
            )
        if (
            location.source.source == "grambank"
            and (location.source.version, location.table, tuple(location.path)) in grambank_bindings
            and observation.value is None
            and observation.code is None
            and observation.physical_state == "null"
            and observation.conditions.get("raw_value") == "?"
            and observation.conditions.get("source_missing") is True
        ):
            return InterpretedObservation(
                observation=observation,
                semantic="unknown",
                support="source_declared",
                reason="Grambank coding guide defines the original '?' value as unclear or unknown",
            )
        # CSVW may have decoded the declared marker to null. Retain the
        # literal for matching without treating a bare null as a declaration.
        value = observation.value
        if value is None and observation.conditions.get("source_missing") is True:
            value = observation.conditions.get("raw_value")
        meaning = read_value(
            value=value,
            code=observation.code,
            physical_state=observation.physical_state,
        )
        return InterpretedObservation(observation=observation, **meaning.model_dump())

    return read


def interpret_observation(
    definition: MeasurementDefinition,
    observation: Observation,
    *,
    interpretations=(),
) -> InterpretedObservation:
    """Interpret one observation; bulk readers should compile the definition once."""
    return compile_interpretation(definition, interpretations)(observation)
