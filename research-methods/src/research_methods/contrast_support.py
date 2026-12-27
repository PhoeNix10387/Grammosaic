"""Directly available contrasts and concentration, without inference from group names."""

from collections import Counter, defaultdict
from math import fsum, isfinite

from .measurement_values import _cluster_key, valid_cluster_label


def observed_sides(arms, observations, *, contrast, minimum=1, require_disjoint=True):
    """Count original outcomes available on each side and across both, ignoring unknowns.

    The two sets may overlap. A distinct-unit comparison needs at least one
    assignment of disjoint sets with the requested size. If reuse across sides
    is allowed, only the two separate counts constrain support. Neither test
    establishes independence or exchangeability of those units.
    """
    if (
        isinstance(contrast, str)
        or len(contrast) != 2
        or not all(map(valid_cluster_label, contrast))
        or _cluster_key(contrast[0]) == _cluster_key(contrast[1])
        or type(minimum) is not int
        or minimum < 1
        or type(require_disjoint) is not bool
    ):
        raise ValueError("Specify two ordered, distinct arms and a positive minimum")
    contrast = tuple(map(_cluster_key, contrast))
    observations = tuple(observations)
    sides = {k: set() for k in contrast}
    positions = {k: [] for k in contrast}
    for i, (arm, unit) in enumerate(zip(arms, observations, strict=True)):
        if valid_cluster_label(arm) and valid_cluster_label(unit):
            key = _cluster_key(arm)
            if key in sides:
                sides[key].add(_cluster_key(unit))
                positions[key].append(i)
    a, b = sides.values()
    distinct = len(a | b)
    each = min(len(a), len(b), distinct // 2)
    supported = (each if require_disjoint else min(len(a), len(b))) >= minimum
    candidates = [
        i
        for arm, other in (contrast, contrast[::-1])
        for i in positions[arm]
        if supported
        and (
            not require_disjoint
            or len(sides[other]) > minimum
            or _cluster_key(observations[i]) not in sides[other]
        )
    ]
    return {
        "observed_rows": [len(v) for v in positions.values()],
        "distinct_per_side": [len(a), len(b)],
        "shared": len(a & b),
        "distinct": distinct,
        "maximum_disjoint_pairs": each,
        "supported": supported,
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
    original = {}
    for label, weight in zip(labels, values, strict=True):
        if weight and valid_cluster_label(label):
            key = _cluster_key(label)
            assigned[key].append(weight / scale)
            original[key] = label
        elif weight:
            unknown.append(weight / scale)
    all_mass = fsum(w / scale for w in values)
    counts = {g: len(v) for g, v in assigned.items()}
    shares = {g: fsum(v) / all_mass for g, v in assigned.items()}
    return dict(
        groups=len(assigned),
        unknown_rows=len(unknown),
        unknown_share=fsum(unknown) / all_mass if all_mass else None,
        largest=original.get(max(shares, key=shares.get, default=None)),
        largest_share=max(shares.values(), default=None),
        repeated_groups=sum(n > 1 for n in counts.values()),
    )


def work_overlap(works, observations):
    """Keep many-to-many source membership. Count an observation once per work."""
    members, reading = defaultdict(set), defaultdict(set)
    missing, seen = set(), set()
    original = {}
    by_row = Counter()
    for i, (sources, unit) in enumerate(zip(works, observations, strict=True)):
        if not valid_cluster_label(unit):
            continue
        if isinstance(sources, str):
            raise ValueError("Give a sequence of distinct work keys for each observation")
        unit = _cluster_key(unit)
        known = set()
        for work in sources or ():
            if not valid_cluster_label(work):
                raise ValueError("Unknown works must not form a shared publication")
            identity = _cluster_key(work)
            original[identity] = work
            known.add(identity)
        seen.add(unit)
        if not known:
            missing.add(unit)
        for work in known:
            members[work].add(unit)
            reading[work].add(i)
            by_row[work] += 1
    details = [
        dict(work=original[k], observations=len(v), rows=sorted(reading[k]))
        for k, v in members.items()
    ]
    details.sort(
        key=lambda r: (
            -r["observations"],
            -by_row[_cluster_key(r["work"])],
            _cluster_key(r["work"]),
        )
    )
    return dict(
        observations=len(seen),
        unknown_at_least_once=len(missing),
        shared_works=sum(d["observations"] > 1 for d in details),
        works=len(members),
        largest=details[0]["observations"] if details else 0,
        details=details,
    )
