"""Organize observed sensitivity contrasts without generating unobserved combinations."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from fractions import Fraction
from itertools import combinations, pairwise
from math import fsum, isfinite

from .contributions import _allocated_rows, _positions
from .measurement_values import _cluster_key, valid_cluster_label
from .method_references import method_references
from .sensitivity import (
    _check_selected_types,
    _contrast_members,
    _difference,
    _index_rows,
    _validate_target,
)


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


def _exclusion_reason(result, support, minimum, mass):
    counts = [side["contributing_units"] for side in result["groups"]]
    if not any(counts):
        return "no_contributing_rows"
    if not all(counts):
        return "missing_contrast_side"
    if min(support["distinct_per_side"]) < minimum:
        return "insufficient_observations_per_side"
    if not support["supported"]:
        return "insufficient_disjoint_observations"
    if result["estimate"] is None:
        return "unavailable_contrast"
    return None if mass else "zero_target_mass"


def group_contrasts(
    rows,
    *,
    strata,
    contrast,
    statistic="mean",
    category=None,
    empty_string_is_category=False,
    minimum=1,
    weighting="size",
    observation=None,
    require_disjoint=True,
    positions=None,
):
    """Within-stratum estimates and original positions for an explicitly chosen summary.

    The comparison units are the unique unit_key records. 'size' counts
    contributing units, never a sum of analysis weights or of raw file rows.
    A mapping declares fixed target masses. Absence of a target group is
    not permission to redistribute its mass. Optionally identify the original
    outcome by a separate observation column for the distinct-support check.
    The distinct-observation requirement determines a stratum's eligibility.
    It never removes shared observations from an eligible stratum. A result
    of allocate_contributions keeps the original frame's row coordinates.
    """
    names = tuple(strata)
    if not names or len(set(names)) != len(names) or isinstance(strata, str):
        raise ValueError("Name one or more stratification columns")
    if type(minimum) is not int or minimum < 1:
        raise ValueError("The minimum counts positive-weight observed units on each side")
    if contrast is None:
        raise ValueError("Supply distinct reference and comparison group codes")
    _validate_target(statistic, category, contrast, empty_string_is_category)
    if observation is None:
        observation = "unit_key"
    if not isinstance(observation, str) or not observation.strip():
        raise ValueError("Specify an observation column")
    if type(require_disjoint) is not bool:
        raise ValueError("Choose whether the two sides need disjoint observations")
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
    if isinstance(rows, Mapping):
        records, scope = _allocated_rows(rows, positions)
    else:
        records = dict(enumerate(rows))
        selected = _positions(positions, records)
        scope = {
            "selected_rows": selected,
            "excluded_rows": {"outside_selection": sorted(records.keys() - set(selected))},
        }
    known = _index_rows(records.values(), statistic, category, empty_string_is_category)
    _check_selected_types((known,), category, contrast)

    def summarize(indices):
        return _contrast_members(
            records,
            known,
            indices,
            contrast,
            proportion=statistic == "proportion",
            observation=observation,
            minimum=minimum,
            require_disjoint=require_disjoint,
        )

    indices = defaultdict(list)
    strata_codes = {}
    unknown = []
    for i in scope["selected_rows"]:
        row = records[i]
        key = tuple(row[field] for field in names)
        if not valid_cluster_label(key):
            unknown.append(i)
        else:
            identity = _cluster_key(key)
            strata_codes[identity] = key
            indices[identity].append(i)
    groups, masses, unresolved = [], [], []
    if fixed:
        requested_masses = {_cluster_key(k): mass for k, mass in weighting.items()}
        for key, mass in weighting.items():
            if mass > 0:
                identity = _cluster_key(key)
                strata_codes[identity] = key
                indices.setdefault(identity, [])
    for identity, members in indices.items():
        key = strata_codes[identity]
        result, active, support, excluded = summarize(members)
        supported = support["supported"]
        requested = float(requested_masses.get(identity, 0)) if fixed else None
        mass = 0.0
        if supported and result["estimate"] is not None:
            mass = requested if fixed else float(len(active) if weighting == "size" else 1)
        elif requested:
            unresolved.append(key)
        reason = _exclusion_reason(result, support, minimum, mass)
        if reason and active:
            scope["excluded_rows"].setdefault(reason, []).extend(active)
        for cause, omitted in excluded.items():
            if omitted:
                scope["excluded_rows"].setdefault(cause, []).extend(omitted)
        groups.append(
            dict(
                stratum=key,
                all_rows=members,
                rows=active,
                excluded_rows=excluded,
                supported=supported,
                exclusion_reason=reason,
                observations=support,
                requested_mass=requested,
                mass=mass,
                **result,
            )
        )
        if mass:
            masses.append((result["estimate"], mass))
    used = sorted(i for group in groups if group["mass"] > 0 for i in group["rows"])
    scope["excluded_rows"]["unknown_stratum"] = unknown
    scope["excluded_rows"] = {k: sorted(v) for k, v in scope["excluded_rows"].items()}
    return dict(
        **scope,
        stratification=names,
        contrast=tuple(contrast),
        direction="comparison_minus_reference",
        statistic=statistic,
        category=category,
        **({"empty_string_is_category": True} if empty_string_is_category else {}),
        minimum=minimum,
        observation=observation,
        require_disjoint=require_disjoint,
        method_references=method_references("direct-standardization"),
        weighting="supplied" if isinstance(weighting, Mapping) else weighting,
        all=summarize(scope["selected_rows"])[0],
        pooled=summarize(used)[0],
        estimate=None if unresolved else _weighted_mean(masses),
        supported_estimate=_weighted_mean(masses),
        missing_strata=unresolved,
        scope="fixed_strata" if fixed else "observed_supported_strata",
        unknown_rows=unknown,
        rows=used,
        groups=groups,
    )


def _positive_groups(analysis):
    if analysis.get("missing_strata"):
        raise ValueError("The fixed target is not estimable. Declare a supported target first.")
    return [g for g in analysis["groups"] if g["mass"] > 0]


def compare_compositions(analysis):
    """Standardize both sides of a group_contrasts result to common stratum shares.

    Use exactly the strata in the pooled contrast. Their assigned target masses
    determine inclusion only. The observed compositions use actual row weights.
    The symmetric within and composition terms decompose the pooled contrast.
    """
    groups = _positive_groups(analysis)
    # Preserve small differences in shares and avoid overflow when pooling large masses.
    masses = []
    for group in groups:
        pair = [side["weight_denominator"] for side in group["groups"]]
        if None in pair:
            raise ValueError("A stratum weight total overflowed. Rescale weights before grouping.")
        masses.append(tuple(map(Fraction, pair)))
    total_ref = sum(r for r, _ in masses)
    total_cmp = sum(c for _, c in masses)
    totals = dict.fromkeys(("reference", "comparison", "combined", "symmetric", "equal"), 0)
    composition = 0
    details = []
    for group, (r, c) in zip(groups, masses, strict=True):
        ref, cmp = r / total_ref, c / total_cmp
        shares = dict(
            reference=ref,
            comparison=cmp,
            combined=(r + c) / (total_ref + total_cmp),
            symmetric=(ref + cmp) / 2,
            equal=Fraction(1, len(groups)),
        )
        difference = Fraction(group["estimate"])
        for name, share in shares.items():
            totals[name] += share * difference
        average = sum(Fraction(side["estimate"]) for side in group["groups"]) / 2
        term = (cmp - ref) * average
        composition += term
        details.append(
            dict(
                stratum=group["stratum"],
                rows=group["rows"],
                estimate=group["estimate"],
                shares={name: float(value) for name, value in shares.items()},
                within=float(shares["symmetric"] * difference),
                composition=float(term),
            )
        )
    estimates = {name: float(value) if groups else None for name, value in totals.items()}
    try:
        composition = float(composition) if groups else None
    except OverflowError:
        # Like the pooled contrast, the signed sum can exceed the range of a float.
        composition = None
    return dict(
        contrast=analysis["contrast"],
        direction=analysis["direction"],
        pooled=analysis["pooled"]["estimate"],
        estimates=estimates,
        symmetric=dict(within=estimates["symmetric"], composition=composition),
        groups=details,
        method_references=method_references("direct-standardization", "rate-decomposition"),
    )


def group_deletions(analysis, *, sizes=(1,), recalculate=None):
    """Try *all* stated deletions, on both estimable and non-estimable subsets.

    By default renormalize positive group masses. A custom callable receives
    remaining original row positions and returns an estimate or a failure reason.
    """
    groups = _positive_groups(analysis)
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
