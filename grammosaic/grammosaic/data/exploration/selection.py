"""Material category inclusion over unchanged source observation populations."""

from collections import defaultdict

from grammosaic.data.measurements.selection import selected_code
from grammosaic.data.measurements.semantics import code_key


def apply_category_selection(rows, included_codes):
    """Copy each observation; never mutate a shared read or discard duplicates."""
    return [
        row.model_copy(update={"selection_eligible": selected_code(row.raw_code, included_codes)})
        for row in rows
    ]


def selection_counts(rows):
    """Count uniquely available originals, keeping unavailable records independent."""
    groups = defaultdict(list)
    for row in rows:
        groups[row.object_key].append(row)
    selected, excluded, codes = 0, 0, {}
    for originals in groups.values():
        if len(originals) != 1 or not originals[0].unit_usable:
            continue
        row = originals[0]
        if row.selection_eligible:
            selected += 1
        else:
            excluded += 1
            item = codes.setdefault(code_key(row.raw_code), {"code": row.raw_code, "count": 0})
            item["count"] += 1
    return {
        "selected_units": selected,
        "excluded_by_selection_units": excluded,
        "excluded_code_counts": list(codes.values()),
    }
