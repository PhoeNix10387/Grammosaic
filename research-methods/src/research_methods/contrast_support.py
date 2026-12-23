"""Directly available contrasts and concentration, without inference from group names."""

from collections import Counter, defaultdict
from math import fsum, isfinite

from .measurement_values import valid_cluster_label


def observed_sides(arms, observations, *, contrast, minimum=1):
    """Count original outcomes available on each side and across both, ignoring unknowns.

    The two sets may overlap. A distinct-unit comparison needs at least one
    assignment of disjoint sets with the requested size. This says nothing
    about independence or exchangeability of those units.
    """
    if (
        isinstance(contrast, str)
        or len(contrast) != 2
        or not all(map(valid_cluster_label, contrast))
        or contrast[0] == contrast[1]
        or type(minimum) is not int
        or minimum < 1
    ):
        raise ValueError("Specify two ordered, distinct arms and a positive minimum")
    arms, observations = tuple(arms), tuple(observations)
    sides = {k: set() for k in contrast}
    positions = {k: [] for k in contrast}
    for i, (arm, unit) in enumerate(zip(arms, observations, strict=True)):
        if arm in sides and valid_cluster_label(unit):
            sides[arm].add(unit)
            positions[arm].append(i)
    a, b = sides.values()
    distinct = len(a | b)
    each = min(len(a), len(b), distinct // 2)
    candidates = [
        i
        for arm, other in (contrast, contrast[::-1])
        for i in positions[arm]
        if each >= minimum and (len(sides[other]) > minimum or observations[i] not in sides[other])
    ]
    return {
        "observed_rows": [len(v) for v in positions.values()],
        "distinct_per_side": [len(a), len(b)],
        "shared": len(a & b),
        "distinct": distinct,
        "maximum_disjoint_pairs": each,
        "supported": each >= minimum,
        "positions": sorted(candidates),
    }


def concentration(groups, *, weights=None):
    """Mass of a repeated unit or grouping. Unknowns retain their own denominator."""
    labels = tuple(groups)
    values = [1.0] * len(labels) if weights is None else list(weights)
    if any(not isfinite(w) or w < 0 for w in values):
        raise ValueError("Use finite nonnegative masses")
    scale = max(values, default=0) or 1
    assigned, unknown = defaultdict(list), []
    for label, weight in zip(labels, values, strict=True):
        if weight:
            (assigned[label] if valid_cluster_label(label) else unknown).append(weight / scale)
    all_mass = fsum(w / scale for w in values)
    counts = {g: len(v) for g, v in assigned.items()}
    shares = {g: fsum(v) / all_mass for g, v in assigned.items()}
    return dict(
        groups=len(assigned),
        unknown_rows=len(unknown),
        unknown_share=fsum(unknown) / all_mass if all_mass else None,
        largest=max(shares, key=shares.get, default=None),
        largest_share=max(shares.values(), default=None),
        repeated_groups=sum(n > 1 for n in counts.values()),
    )


def work_overlap(works, observations):
    """Keep many-to-many source membership. Count an observation once per work."""
    members, reading = defaultdict(set), defaultdict(set)
    missing, seen = set(), set()
    by_row = Counter()
    for i, (sources, unit) in enumerate(zip(works, observations, strict=True)):
        if not valid_cluster_label(unit):
            continue
        if isinstance(sources, str):
            raise ValueError("Give a sequence of distinct work keys for each observation")
        known = set(sources or ())
        if not all(map(valid_cluster_label, known)):
            raise ValueError("Unknown works must not form a shared publication")
        seen.add(unit)
        if not known:
            missing.add(unit)
        for work in known:
            members[work].add(unit)
            reading[work].add(i)
            by_row[work] += 1
    details = [
        dict(work=k, observations=len(v), rows=sorted(reading[k])) for k, v in members.items()
    ]
    details.sort(key=lambda r: (-r["observations"], -by_row[r["work"]], str(r["work"])))
    return dict(
        observations=len(seen),
        unknown_at_least_once=len(missing),
        shared_works=sum(d["observations"] > 1 for d in details),
        works=len(members),
        largest=details[0]["observations"] if details else 0,
        details=details,
    )
