"""Versioned source-code meanings; these are not analysis encodings or eligibility."""

import hashlib
import json
import math
import re
from types import SimpleNamespace

RULE = "source-value-semantics-v1"
SEMANTICS = (
    "substantive",
    "source_missing",
    "unknown",
    "not_applicable",
    "uncertain",
    "mixed",
    "undetermined",
)
_EXPLICIT = {
    "missing data": "source_missing",
    "missing": "source_missing",
    "unknown": "unknown",
    "not known": "unknown",
    "value unknown": "unknown",
    "not applicable": "not_applicable",
    "inapplicable": "not_applicable",
    "uncertain coding": "uncertain",
    "uncertain": "uncertain",
    "weight factor unknown": "unknown",
}
_CLAUSES = {
    **_EXPLICIT,
    "no change": "substantive",
    "no weight": "substantive",
    "absent": "substantive",
    "present": "substantive",
}
_SPECIAL = re.compile(
    r"\b(missing|unknown|uncertain|not known|not applicable|inapplicable|pending)\b", re.I
)


def _id(*parts):
    return hashlib.sha256(
        json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _normal(text):
    return " ".join(text.strip().rstrip(".").lower().split()) if isinstance(text, str) else ""


def code_meaning(code, missing_markers=()):
    """Recognize explicit complete labels; suspicious wording stays undetermined.

    Keyword presence is only an ambiguity guard, never evidence for a special label.
    Numeric category IDs/order alone carry no semantic or statistical interpretation.
    """
    texts = [code.get(field) for field in ("Name", "Description")]
    for value in texts:
        parts = re.split(r",?\s+or\s+|/", _normal(value))
        if len(parts) > 1 and all(part in _CLAUSES for part in parts):
            kinds = {_CLAUSES[part] for part in parts}
            return ("mixed" if len(kinds) > 1 else next(iter(kinds))), "explicit_compound_label"
    meanings = {_EXPLICIT[text] for value in texts if (text := _normal(value)) in _EXPLICIT}
    if meanings:
        return (next(iter(meanings)) if len(meanings) == 1 else "mixed"), "explicit_source_label"
    if any(
        _normal(value)
        in {
            "na",
            "n/a",
            "n.a",
            "n/k",
            "nk",
            "no data",
            "uncoded",
            "unrated",
            "not coded",
            "not available",
        }
        for value in texts
    ):
        return "undetermined", "underspecified_special_label"
    informative = [text for text in texts if isinstance(text, str) and re.search(r"[A-Za-z]", text)]
    if any(_SPECIAL.search(text) for text in informative):
        return "undetermined", "ambiguous_source_description"
    if informative:
        return "substantive", "published_category"
    if any(code.get("Name") == marker for marker in (missing_markers or ())):
        return "source_missing", "declared_missing_marker"
    return "undetermined", "insufficient_source_description"


def build_semantics(card):
    entries = []
    for ordinal, code in enumerate(card.values.codes):
        semantic, basis = code_meaning(code, card.values.missing_markers)
        entries.append(
            {
                "mapping_id": _id(RULE, card.database, card.source_version, card.id, ordinal, code),
                "source": card.database,
                "source_version": card.source_version,
                "variable_id": card.id,
                "code_id": code.get("ID"),
                "semantic": semantic,
                "basis": basis,
                "rule_version": RULE,
                "source_field": f"/values/codes/{ordinal}",
                "source_label": code.get("Name") if isinstance(code.get("Name"), str) else None,
                "source_definition": code.get("Description")
                if isinstance(code.get("Description"), str)
                else None,
            }
        )
    datatype = card.values.datatype
    datatype = datatype.get("base") if isinstance(datatype, dict) else datatype
    measurement = None
    if card.values.declared_type == "continuous" or datatype in {
        "integer",
        "decimal",
        "float",
        "double",
        "number",
    }:
        measurement = {
            "mapping_id": _id(
                RULE, card.database, card.source_version, card.id, "declared_measurement"
            ),
            "source": card.database,
            "source_version": card.source_version,
            "variable_id": card.id,
            "code_id": None,
            "semantic": "substantive",
            "basis": "declared_numeric_measurement",
            "rule_version": RULE,
            "source_field": "/values",
            "source_label": card.values.declared_type,
            "source_definition": card.meaning.definition,
        }
    return {"rule_version": RULE, "entries": entries, "measurement_mapping": measurement}


def observation_meaning(card, observation):
    mappings = card.value_semantics or {}
    if observation.code not in (None, ""):
        entries = [
            entry
            for entry in mappings.get("entries", [])
            if _id(entry["code_id"]) == _id(observation.code)
        ]
        if len(entries) == 1:
            return entries[0]["semantic"], entries[0]["mapping_id"]
        return "undetermined", None
    if observation.value is None:
        return "undetermined", None  # Decoded null does not reveal an original reason/marker.
    measurement = mappings.get("measurement_mapping")
    try:
        numeric = not isinstance(observation.value, bool) and math.isfinite(
            float(observation.value)
        )
    except (TypeError, ValueError, OverflowError):
        numeric = False
    if measurement and numeric:
        return "substantive", measurement["mapping_id"]
    return "undetermined", None


def numeric_measurement(card):
    mappings = card.value_semantics or {}
    return card.values.declared_type == "continuous" or (
        mappings.get("measurement_mapping") is not None
        and not any(e["semantic"] == "substantive" for e in mappings.get("entries", []))
    )


def observation_cell(card, *, value_present, value, code):
    """One source-value rule for raw source reads and already saved observations."""
    semantic, _ = observation_meaning(card, SimpleNamespace(code=code, value=value))
    status = (
        "null_value"
        if not value_present or value is None
        else "empty_value"
        if value == ""
        else "usable"
        if semantic == "substantive"
        else semantic
    )
    if status != "usable":
        return None, status
    if numeric_measurement(card):
        return float(value), status
    if not isinstance(code, str):
        raise ValueError("Usable categorical observation requires an original Code_ID")
    return code, status
