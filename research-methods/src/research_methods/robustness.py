"""Organize observed sensitivity contrasts without generating unobserved combinations."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from itertools import combinations, pairwise
from math import fsum, isfinite

from .contrast_support import observed_sides
from .measurement_values import valid_cluster_label
from .sensitivity import _difference, _estimate, _index_rows


@dataclass(frozen=True)
class Estimand:
    """What a number would mean even if the method of estimation changed."""

    population: str
    unit: str
    quantity: str
    denominator: str
    event: str | None = None
    comparison: str | None = None
    reference: str | None = None

    def __post_init__(self):
        for k, v in asdict(self).items():
            if v is None and k in ("event", "comparison", "reference"):
                continue
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"Specify {k} of the estimand")
        if (self.comparison is None) != (self.reference is None) or (
            self.comparison is not None and self.comparison == self.reference
        ):
            raise ValueError("Give both distinct groups in comparison-minus-reference order")


@dataclass(frozen=True)
class Scenario:
    """A performed analysis or an explicit failure, with the decisions actually made."""

    target: Estimand
    settings: Mapping[str, str]
    estimate: float | None
    reason: str | None = None

    def __post_init__(self):
        if not isinstance(self.target, Estimand):
            raise ValueError("Give the target of each scenario")
        if not self.settings or any(
            not isinstance(v, str) or not v.strip() for kv in self.settings.items() for v in kv
        ):
            raise ValueError("Identify the design decisions compared in this scenario")
        if self.estimate is None:
            if not self.reason or not self.reason.strip():
                raise ValueError("Keep the reason for an unestimated scenario")
        elif isinstance(self.estimate, bool) or not isfinite(self.estimate):
            raise ValueError("Supply a finite estimate or a reason it is unavailable")


def _contrast(before, after):
    original, alternative = asdict(before.target), asdict(after.target)
    changed_target = [k for k in original if original[k] != alternative[k]]
    a, b = before.settings, after.settings
    changes = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
    incomplete = sorted(a.keys() ^ b.keys())
    delta = None if changed_target else _difference(before.estimate, after.estimate)
    if changed_target:
        status = "different_target"
    elif delta is None:
        status = "not_estimable"
    elif incomplete:
        status = "incomplete_design"
    elif not changes:
        status = "same_declared_settings"
    elif len(changes) == 1:
        status = "one_change"
    else:
        status = "joint_change"
    return dict(
        status=status,
        delta=delta,
        changes=changes,
        unsupplied=incomplete,
        target_changes=changed_target,
    )


def compare_paths(scenarios: Mapping[str, Scenario], *, baseline: str, paths=()):
    """Compare every alternative and supplied sequence of intermediate recalculations.

    A step is conditional on the other settings. Only compare attribution across
    paths with the same endpoints and exactly one transition on each changed axis.
    """
    if (
        baseline not in scenarios
        or len(scenarios) < 2
        or any(not isinstance(k, str) or not k.strip() for k in scenarios)
    ):
        raise ValueError("Name the reference and at least one alternative")
    reference = scenarios[baseline]
    comparisons = {key: _contrast(reference, s) for key, s in scenarios.items() if key != baseline}
    traces = []
    by_endpoint = defaultdict(list)
    for raw in paths:
        path = list(raw)
        if (
            len(path) < 2
            or path[0] != baseline
            or path[-1] == baseline
            or any(k not in scenarios for k in path)
        ):
            raise ValueError("A path starts at the reference and uses named calculations")
        steps = [
            dict(before=a, after=b, **_contrast(scenarios[a], scenarios[b]))
            for a, b in pairwise(path)
        ]
        endpoint = path[-1]
        comparison = comparisons[endpoint]
        axes = [s["changes"][0] for s in steps if s["status"] == "one_change"]
        separated = (
            len(steps) == len(axes)
            and sorted(axes) == comparison["changes"]
            and comparison["delta"] is not None
            and not comparison["unsupplied"]
        )
        traces.append(dict(cases=path, steps=steps, separated=separated))
        if separated:
            by_endpoint[endpoint].append(
                (len(traces) - 1, dict(zip(axes, (s["delta"] for s in steps), strict=True)))
            )
    orders = []
    for endpoint, variants in by_endpoint.items():
        for (i, a), (j, b) in combinations(variants, 2):
            if list(a) == list(b):
                continue
            orders.append(
                dict(
                    endpoint=endpoint,
                    first_path=i,
                    second_path=j,
                    attribution_shift={axis: _difference(a[axis], b[axis]) for axis in a},
                )
            )
    return dict(
        baseline=baseline,
        cases={name: asdict(case) for name, case in scenarios.items()},
        comparisons=comparisons,
        paths=traces,
        order_comparisons=orders,
    )


def _weighted_mean(items):
    """Normalize before summing so only relative weight units matter."""
    if not items:
        return None
    scale = max(w for _, w in items)
    total = fsum(w / scale for _, w in items)
    return fsum(v * ((w / scale) / total) for v, w in items)


def group_contrasts(
    rows,
    *,
    strata,
    contrast,
    statistic="mean",
    category=None,
    minimum=1,
    weighting="size",
    observation=None,
):
    """Within-stratum estimates and original positions for an explicitly chosen summary.

    The comparison units are the unique unit_key records. 'size' counts
    contributing units, never a sum of analysis weights or of raw file rows.
    A mapping declares fixed target masses. Absence of a target group is
    not permission to redistribute its mass. Optionally identify the original
    outcome by a separate observation column for the distinct-support check.
    """
    names = tuple(strata)
    if not names or len(set(names)) != len(names) or isinstance(strata, str):
        raise ValueError("Name one or more stratification columns")
    if type(minimum) is not int or minimum < 1:
        raise ValueError("The minimum counts positive-weight observed units on each side")
    if (
        len(contrast) != 2
        or isinstance(contrast, str)
        or len(set(contrast)) != 2
        or not all(isinstance(k, str) and k.strip() for k in contrast)
    ):
        raise ValueError("Supply distinct reference and comparison group codes")
    if (
        statistic not in ("mean", "proportion")
        or (statistic == "proportion" and not (isinstance(category, str) and category))
        or (statistic == "mean" and category is not None)
    ):
        raise ValueError("Choose mean or a fixed-code proportion")
    if not isinstance(weighting, Mapping) and weighting not in ("size", "equal"):
        raise ValueError("Use size, equal or a map from stratum tuples to mass")
    fixed = isinstance(weighting, Mapping)
    if fixed and (
        not any(weighting.values())
        or any(
            not isinstance(k, tuple)
            or len(k) != len(names)
            or not valid_cluster_label(k)
            or not isfinite(w)
            or w < 0
            for k, w in weighting.items()
        )
    ):
        raise ValueError("Supply nonnegative, finite stratum masses with a positive total")
    rows = list(rows)
    known = _index_rows(rows, statistic, category)

    def select(positions):
        return [known[rows[i]["unit_key"]] for i in positions]

    indices = defaultdict(list)
    unknown = []
    for i, row in enumerate(rows):
        key = tuple(row[field] for field in names)
        if not valid_cluster_label(key):
            unknown.append(i)
        else:
            indices[key].append(i)
    groups, masses, unresolved = [], [], []
    if fixed:
        for key, mass in weighting.items():
            if mass > 0:
                indices.setdefault(key, [])
    for key, positions in indices.items():
        result = _estimate(select(positions), contrast, proportion=statistic == "proportion")
        active = [
            i
            for i in positions
            if (r := known[rows[i]["unit_key"]]).weight > 0
            and r.value is not None
            and r.group in contrast
        ]
        for side in result["groups"]:
            side["rows"] = [i for i in active if known[rows[i]["unit_key"]].group == side["group"]]
        support = observed_sides(
            [rows[i]["group"] for i in active],
            [rows[i][observation or "unit_key"] for i in active],
            contrast=contrast,
            minimum=minimum,
        )
        support["positions"] = [active[i] for i in support["positions"]]
        supported = support["supported"]
        requested = float(weighting.get(key, 0)) if fixed else None
        mass = 0.0
        if supported and result["estimate"] is not None:
            mass = requested if fixed else float(len(active) if weighting == "size" else 1)
        elif requested:
            unresolved.append(key)
        groups.append(
            dict(
                stratum=key,
                all_rows=positions,
                rows=active,
                supported=supported,
                observations=support,
                requested_mass=requested,
                mass=mass,
                **result,
            )
        )
        if mass:
            masses.append((result["estimate"], mass))
    used = sorted(i for group in groups if group["mass"] > 0 for i in group["rows"])
    return dict(
        stratification=names,
        contrast=tuple(contrast),
        statistic=statistic,
        category=category,
        minimum=minimum,
        weighting="supplied" if isinstance(weighting, Mapping) else weighting,
        all=_estimate(known.values(), contrast, proportion=statistic == "proportion"),
        pooled=_estimate(select(used), contrast, proportion=statistic == "proportion"),
        estimate=None if unresolved else _weighted_mean(masses),
        supported_estimate=_weighted_mean(masses),
        missing_strata=unresolved,
        scope="fixed_strata" if fixed else "observed_supported_strata",
        unknown_rows=unknown,
        rows=used,
        groups=groups,
    )


def group_deletions(analysis, *, sizes=(1,), recalculate=None):
    """Try *all* stated deletions, on both estimable and non-estimable subsets.

    By default renormalize positive group masses. A custom callable receives
    remaining original row positions and returns an estimate or a failure reason.
    """
    if analysis.get("missing_strata"):
        raise ValueError("The fixed target is not estimable. Declare a supported target first.")
    groups = [g for g in analysis["groups"] if g["mass"] > 0]
    sizes = list(sizes)
    if not sizes or any(type(k) is not int or k <= 0 or k > len(groups) for k in sizes):
        raise ValueError("Specify feasible positive deletion sizes")
    if len(set(sizes)) != len(sizes):
        raise ValueError("Specify each deletion size once")

    def run(remaining):
        if not remaining:
            return None, "no_groups_left"
        if recalculate is None:
            value = _weighted_mean([(g["estimate"], g["mass"]) for g in remaining])
        else:
            value = recalculate(sorted(i for g in remaining for i in g["rows"]))
        if value is None or isinstance(value, str):
            return None, value or "insufficient_support"
        if isinstance(value, bool) or not isfinite(value):
            raise ValueError("The recalculated value must be finite or carry a failure reason")
        return value, None

    reference, failure = run(groups)
    attempts = []
    for size in sizes:
        for selected in combinations(range(len(groups)), size):
            removed = set(selected)
            value, reason = run([g for i, g in enumerate(groups) if i not in removed])
            attempts.append(
                dict(
                    strata=[groups[i]["stratum"] for i in selected],
                    removed_rows=sorted(j for i in selected for j in groups[i]["rows"]),
                    estimate=value,
                    reason=reason,
                    delta=_difference(reference, value),
                )
            )
    return dict(baseline=reference, reason=failure, attempts=attempts)
