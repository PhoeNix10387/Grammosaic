"""Describe the frozen observations behind the endpoints of a probability contrast."""

import math
from collections import defaultdict


def _counts(rows):
    return dict(
        languages=len({row["language_object_key"] for row in rows}),
        observations=len(rows),
        weight_sum=math.fsum(row["weight"] for row in rows),
    )


def _by_group(rows, key, summarize):
    groups = defaultdict(list)
    for row in rows:
        groups[row.get(key) or "（未知）"].append(row)
    return {group: summarize(groups[group]) for group in sorted(groups)}


def category_observation_support(rows, variable, code):
    matches = [row for row in rows if row["values"][variable] == code]
    return dict(
        total=_counts(matches),
        by_family=_by_group(matches, "family_root", _counts),
        by_society_area=_by_group(matches, "society_area_label", _counts),
        note=(
            "计数取自实际具有该类别的冻结贡献，同一语言可出现在多个类别或 Area。"
            "端点概率把全部参照语言的所有社会贡献设为该类别，实际类别计数不保证"
            "与其他 X 或语系背景共同出现。"
        ),
    )


def continuous_contrast_support(rows, curve, design):
    layered = curve.estimand != "overall"
    if layered:
        # Saved observations are on the exact original-unit scale of this layer's endpoints.
        rows = [
            dict(language_object_key=key, family_root=family, weight=1.0, endpoint_value=value)
            for key, family, value in zip(
                design["language_keys"],
                design["language_family_roots"],
                curve.support["observed_language_values"],
                strict=True,
            )
        ]
    else:
        rows = [dict(row, endpoint_value=row["values"][curve.variable_id]) for row in rows]

    def describe(group):
        values = [row["endpoint_value"] for row in group]
        low, high = min(values), max(values)
        return dict(
            **_counts(group),
            observed_min=low,
            observed_max=high,
            q25_in_range=low <= curve.q25 <= high,
            q75_in_range=low <= curve.q75 <= high,
        )

    return dict(
        q25=curve.q25,
        q75=curve.q75,
        observation_unit="language" if layered else "society_contribution",
        total=describe(rows),
        by_family=_by_group(rows, "family_root", describe),
        by_society_area={} if layered else _by_group(rows, "society_area_label", describe),
        note=(
            "端点落在组内观察范围外时，该组涉及外推。落在范围内仍可能资料稀疏，"
            "也不保证端点与其他 X 共同出现；概率对比保留原参照语言及背景。"
        ),
    )
