"""Align paired societies on original observations, independently of the join anchor."""

from collections import defaultdict

from grammosaic.data.observation_units import LANGUAGE

from .sample_validation_data import sensitivity_rows


def _common_language(left, right, target, group):
    """Only compare the same language measurement, never a truncated language code."""
    for column in dict.fromkeys([target, group, *sorted(left.columns)]):
        if column is None or left.columns[column]["unit"] != LANGUAGE:
            continue
        name = left.columns[column]["measurement_id"]
        matches = [
            other
            for other, info in right.columns.items()
            if info["unit"] == LANGUAGE and info["measurement_id"] == name
        ]
        if column in matches:
            return column, column
        if len(matches) == 1:
            return column, matches[0]
    return None


def _partition(data, rows, column):
    # Preserve the language weights already computed on each frozen sample. Cluster
    # labels can be exchanged only if this is a relabelling of the same partition.
    objects, anchors = defaultdict(set), defaultdict(set)
    for original, row in zip(data.rows, rows, strict=True):
        obj = original["object_keys"][column]
        anchor = original["language_id"]
        row["assignment_key"] = obj
        objects[anchor].add(obj)
        anchors[obj].add(anchor)
    return all(len(values) == 1 for values in (*objects.values(), *anchors.values()))


def align_sensitivity(baseline, alternative):
    """Build a separate bridge per comparison so a third sample cannot change the first."""
    left, target, group = baseline
    right, other_target, other_group = alternative
    before = sensitivity_rows(left, target, group)
    after = sensitivity_rows(right, other_target, other_group)
    details = {}
    if not left.matching or not right.matching:
        return before, after, {}, details
    left_anchors = {row["unit_key"]: row["language_id"] for row in before}
    right_anchors = {row["unit_key"]: row["language_id"] for row in after}
    shared = sorted(left_anchors.keys() & right_anchors.keys())
    changed_source = left.matching["language_source"] != right.matching["language_source"]
    details["pairing_anchor_changed"] = [
        unit for unit in shared if left_anchors[unit] != right_anchors[unit]
    ]
    columns = _common_language(left, right, target, group)
    basis = {
        "anchor_source_changed": changed_source,
        "assignment_basis": "original_anchor",
        "cluster_basis": "original_anchor",
    }
    if columns:
        a, b = columns
        basis["assignment_basis"] = left.columns[a]["measurement_id"]
        direct_before = _partition(left, before, a)
        direct_after = _partition(right, after, b)
        if changed_source:
            if direct_before and direct_after:
                for row in (*before, *after):
                    row["language_id"] = row["assignment_key"]
                basis["cluster_basis"] = basis["assignment_basis"]
            else:
                basis["cluster_basis"] = None
    elif changed_source:
        for row in (*before, *after):
            row["assignment_key"] = None
        details["assignment_unresolved"] = shared
        basis.update(assignment_basis=None, cluster_basis=None)
    if basis["cluster_basis"] is None:
        # No cross-source equivalence of clusters. Point estimates remain available.
        details["language_cluster_unresolved"] = shared
        for row in (*before, *after):
            row["language_id"] = None
    return before, after, basis, details
