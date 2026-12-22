"""Descriptive contrasts across explicitly supplied sample scenarios."""

from collections import Counter
from dataclasses import dataclass, replace
from math import fsum, isfinite

import numpy as np


@dataclass(frozen=True)
class _Row:
    value: float | None
    weight: float
    group: str | None
    language_id: str | None
    assignment_key: str | None
    observed_value: float | str | None


def _index_rows(rows, statistic, category):
    indexed = {}
    for row in rows:
        key = row["unit_key"]
        if not isinstance(key, str) or not key.strip() or key in indexed:
            raise ValueError("Sensitivity requires unique nonempty unit keys in each scenario")
        language_id, group = row.get("language_id"), row.get("group")
        assignment = row.get("assignment_key")
        if any(
            item is not None and (not isinstance(item, str) or not item.strip())
            for item in (language_id, group, assignment)
        ):
            raise ValueError("Language, group and assignment identifiers must be nonempty strings")
        weight = float(row["weight"])
        if not isfinite(weight) or weight < 0:
            raise ValueError("Sensitivity weights must be finite and nonnegative")
        observed_value = row["value"]
        value = None
        if observed_value is not None:
            if statistic == "mean":
                if not isinstance(observed_value, (int, float)) or isinstance(observed_value, bool):
                    raise ValueError("Mean sensitivity requires finite numeric values")
                observed_value = value = float(observed_value)
                if not isfinite(value):
                    raise ValueError("Mean sensitivity requires finite numeric values")
            else:
                if not isinstance(observed_value, str):
                    raise ValueError("Proportion sensitivity requires string category codes")
                value = float(observed_value == category)
        indexed[key] = _Row(value, weight, group, language_id, assignment, observed_value)
    return dict(sorted(indexed.items()))


def _finite_sum(values):
    try:
        total = fsum(values)
    except (OverflowError, ValueError):
        return None
    return total if isfinite(total) else None


def _estimate(rows, contrast, multiplicities=None, *, proportion=False):
    groups = (None,) if contrast is None else contrast
    weights = {group: [] for group in groups}
    observed = Counter()
    events = Counter()
    for row in rows:
        group = None if contrast is None else row.group
        if row.value is None or group not in weights:
            continue
        if multiplicities is None:
            observed[group] += 1
            events[group] += int(proportion and row.value == 1)
        if row.weight == 0:
            continue
        count = 1 if multiplicities is None else multiplicities.get(row.language_id, 0)
        if count:
            weights[group].append((row.value, row.weight, count))

    estimates = []
    for group, members in weights.items():
        value = None
        if members:
            scale = max(weight for _, weight, _ in members)
            scaled = [(v, weight / scale * n) for v, weight, n in members]
            total = fsum(weight for _, weight in scaled)
            value = fsum(v * (weight / total) for v, weight in scaled)
        estimate = dict(group=group, estimate=value, contributing_units=len(members))
        if multiplicities is None:
            estimate.update(
                observed_units=observed[group],
                observed_event_count=events[group] if proportion else None,
                weighted_numerator=_finite_sum(v * weight for v, weight, _ in members),
                weight_denominator=_finite_sum(weight for _, weight, _ in members),
            )
        estimates.append(estimate)

    value = estimates[0]["estimate"]
    if contrast is not None:
        value = _difference(value, estimates[1]["estimate"])
    return dict(
        estimate=value,
        status="estimated" if value is not None else "insufficient_support",
        groups=estimates,
    )


def _difference(before, after):
    return None if before is None or after is None else _finite_sum([after, -before])


def _decompose(before, after, baseline_estimate, alternative_estimate, contrast, *, proportion):
    shared = sorted(before.keys() & after.keys())
    support = dict(
        shared=shared,
        baseline_only=sorted(before.keys() - after.keys()),
        alternative_only=sorted(after.keys() - before.keys()),
        assignment_changed=[
            key
            for key in shared
            if before[key].assignment_key != after[key].assignment_key
            and before[key].assignment_key is not None
            and after[key].assignment_key is not None
        ],
        value_changed=[
            key for key in shared if before[key].observed_value != after[key].observed_value
        ],
        group_changed=[key for key in shared if before[key].group != after[key].group],
        weight_changed=[key for key in shared if before[key].weight != after[key].weight],
        language_cluster_changed=[
            key for key in shared if before[key].language_id != after[key].language_id
        ],
    )
    base_shared = _estimate([before[key] for key in shared], contrast, proportion=proportion)
    reassigned = _estimate(
        [replace(after[key], weight=before[key].weight) for key in shared],
        contrast,
        proportion=proportion,
    )
    reweighted = _estimate(
        [replace(before[key], weight=after[key].weight) for key in shared],
        contrast,
        proportion=proportion,
    )
    alt_shared = _estimate([after[key] for key in shared], contrast, proportion=proportion)
    removed = _difference(baseline_estimate, base_shared["estimate"])
    added = _difference(alt_shared["estimate"], alternative_estimate)
    membership = None if removed is None or added is None else _finite_sum((removed, added))

    def ordered(first, middle, last):
        one, two = _difference(first, middle), _difference(middle, last)
        return {
            "status": "estimated"
            if one is not None and two is not None
            else ("no_shared_units" if not shared else "insufficient_support"),
            "first_delta": one,
            "second_delta": two,
        }

    start, end = base_shared["estimate"], alt_shared["estimate"]
    values_first = ordered(start, reassigned["estimate"], end)
    weights_first = ordered(start, reweighted["estimate"], end)
    # The interaction is the change in the effect of replacing values/grouping
    # when evaluated with the new instead of the original weights.
    interaction = _difference(values_first["first_delta"], weights_first["second_delta"])
    if not shared:
        status = "no_shared_units"
    elif membership is None:
        status = "insufficient_support"
    elif values_first["status"] != weights_first["status"]:
        status = "one_order_only"
    else:
        status = values_first["status"]
    return support, dict(
        status=status,
        baseline_shared=base_shared,
        alternative_values_and_groups_with_baseline_weights=reassigned,
        alternative_shared=alt_shared,
        remove_baseline_only_delta=removed,
        baseline_values_and_groups_with_alternative_weights=reweighted,
        values_and_groups_then_weights=values_first,
        weights_then_values_and_groups=weights_first,
        interaction_delta=interaction,
        add_alternative_only_delta=added,
        membership_delta=membership,
    )


def _clustered_bootstrap(
    before, after, contrast, replicates, seed, confidence_level, *, clusters_changed
):
    result = dict(
        method="paired_language_cluster_percentile",
        requested_replicates=replicates,
        seed=seed,
        confidence_level=confidence_level,
        clusters=None,
    )

    def contributors(rows):
        return {
            row.language_id
            for row in rows
            if row.value is not None
            and row.weight > 0
            and (contrast is None or row.group in contrast)
        }

    left, right = contributors(before), contributors(after)
    contributing = left | right
    # A second sample adds resampling units to the joint draw, never to the
    # observed support of the other estimate.
    support = {
        "baseline": len(left - {None}),
        "alternative": len(right - {None}),
    }
    result["endpoint_clusters"] = support
    sufficient = {name: n >= 2 for name, n in support.items()}
    sufficient["delta"] = all(sufficient.values())
    intervals = dict(baseline=[], alternative=[], delta=[])
    clusters = sorted(contributing - {None})
    result["clusters"] = len(clusters)
    if None in contributing:
        status = "missing_language_cluster"
    elif clusters_changed:
        status = "changed_language_cluster"
    elif len(clusters) < 2:
        status = "insufficient_language_clusters"
    else:
        rng = np.random.default_rng(seed)
        for _ in range(replicates):
            counts = Counter(
                clusters[index] for index in rng.integers(len(clusters), size=len(clusters))
            )
            baseline = _estimate(before, contrast, counts)["estimate"]
            alternative = _estimate(after, contrast, counts)["estimate"]
            for name, value in (
                ("baseline", baseline),
                ("alternative", alternative),
                ("delta", _difference(baseline, alternative)),
            ):
                if value is not None:
                    intervals[name].append(value)
        if not sufficient["delta"]:
            status = "insufficient_language_clusters"
        else:
            status = (
                "estimated" if len(intervals["delta"]) >= 2 else "insufficient_estimable_replicates"
            )
    alpha = (1 - confidence_level) / 2
    return {
        **result,
        "status": status,
        **{
            name: dict(
                successful_replicates=len(values),
                interval=np.quantile(values, [alpha, 1 - alpha]).tolist()
                if sufficient[name] and len(values) >= 2
                else None,
            )
            for name, values in intervals.items()
        },
    }


def compare_sensitivity(
    baseline,
    alternatives,
    *,
    target_key,
    statistic="mean",
    category=None,
    contrast=None,
    bootstrap_replicates=0,
    seed=0,
    confidence_level=0.95,
):
    """Compare fixed-target means or fixed-code proportions across scenarios.

    Supply row mappings with unit_key, value, weight and optional language_id,
    group and assignment_key. Use a stable unit identity across reassignments.
    A contrast is (reference_group, comparison_group). See docs/sensitivity.md.
    """
    if not isinstance(target_key, str) or not target_key:
        raise ValueError("Sensitivity requires a fixed target key")
    if statistic not in ("mean", "proportion"):
        raise ValueError("Sensitivity supports a mean or fixed-code proportion")
    if statistic == "proportion" and (not isinstance(category, str) or not category):
        raise ValueError("Proportion sensitivity requires a fixed category code")
    if statistic == "mean" and category is not None:
        raise ValueError("A category code applies only to proportion sensitivity")
    if contrast is not None and (
        not isinstance(contrast, (tuple, list))
        or len(contrast) != 2
        or any(not isinstance(group, str) or not group.strip() for group in contrast)
        or contrast[0] == contrast[1]
    ):
        raise ValueError("A contrast requires two distinct group codes in reference order")
    if type(bootstrap_replicates) is not int or bootstrap_replicates < 0:
        raise ValueError("Bootstrap replicates must be a nonnegative integer")
    if type(seed) is not int or seed < 0:
        raise ValueError("Bootstrap seed must be a nonnegative integer")
    if not isfinite(confidence_level) or not 0 < confidence_level < 1:
        raise ValueError("Bootstrap confidence level must be between zero and one")
    if not alternatives or any(not isinstance(key, str) or not key for key in alternatives):
        raise ValueError("Sensitivity requires named alternatives")

    before = _index_rows(baseline, statistic, category)
    proportion = statistic == "proportion"
    baseline_result = _estimate(before.values(), contrast, proportion=proportion)
    comparisons = {}
    for scenario_id, rows in sorted(alternatives.items()):
        after = _index_rows(rows, statistic, category)
        alternative = _estimate(after.values(), contrast, proportion=proportion)
        support, decomposition = _decompose(
            before,
            after,
            baseline_result["estimate"],
            alternative["estimate"],
            contrast,
            proportion=proportion,
        )
        comparisons[scenario_id] = dict(
            **alternative,
            delta=_difference(baseline_result["estimate"], alternative["estimate"]),
            support=support,
            decomposition=decomposition,
            bootstrap=_clustered_bootstrap(
                tuple(before.values()),
                tuple(after.values()),
                contrast,
                bootstrap_replicates,
                seed,
                confidence_level,
                clusters_changed=bool(support["language_cluster_changed"]),
            )
            if bootstrap_replicates
            else None,
        )
    return dict(
        estimand=dict(
            target_key=target_key,
            statistic=statistic,
            category=category,
            contrast=(
                dict(reference_group=contrast[0], comparison_group=contrast[1])
                if contrast is not None
                else None
            ),
            weighting="scenario_supplied",
            delta_direction="alternative_minus_baseline",
        ),
        baseline=baseline_result,
        alternatives=comparisons,
    )
