"""Outcome identity shared by the prediction frame and the workbench analysis."""

from math import isfinite


def source_description(code, categories):
    """A display label may omit alternatives included by the original codebook."""
    for category in categories:
        if type(category["code"]) is type(code) and category["code"] == code:
            return (category.get("description") or "").strip() or None
    return None


def check_level(code, column, markers):
    """Apply the frozen measurement reading even when there are no eligible instances."""
    unavailable = (column.get("unavailable_codes") or {}).get(str(code))
    if unavailable in {"source_missing", "unknown", "no_observation"} or any(
        type(v) is type(code) and v == code for v in markers
    ):
        raise ValueError(
            "Exclude source_missing_markers from the outcome. Source missing markers "
            "cannot define an event."
        )
    included = column.get("included_codes")
    if unavailable == "outside_selection" or (
        included is not None and not any(type(v) is type(code) and v == code for v in included)
    ):
        raise ValueError("Choose a code inside the selected categories of the frozen measurement.")
    if unavailable:
        raise ValueError(f"This code is treated as {unavailable} by the adopted reading.")


def check_event(code, column, markers, observed):
    """An adopted category can be a true zero. JSON object keys alone lose scalar types."""
    if type(code) not in (str, int, float, bool) or (type(code) is float and not isfinite(code)):
        raise ValueError("Use a scalar event code")
    observed = list(observed)
    check_level(code, column, markers)
    if any(type(v) is type(code) and v == code for v in observed):
        return
    if categories := column.get("source_categories"):
        if any(type(c["code"]) is type(code) and c["code"] == code for c in categories):
            return
        raise ValueError("Choose a target event using its original scalar type and code.")
    if str(code) not in (column.get("categories") or {}) or any(
        str(v) == str(code) for v in (*observed, *markers)
    ):
        raise ValueError("Choose a target event using its original scalar type and code.")
