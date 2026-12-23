"""Repeated stratified selection of units, with a record of every attempted draw."""

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import expm1, fsum, isfinite, log1p
from random import Random

from .method_references import method_references


def frame_records(frame) -> Sequence[Mapping]:
    """Address rows by position, preserving repeated units and optional pandas columns.

    DataFrame index labels are not row locations. Include source identifiers as
    columns, just as for a sequence of records. No pandas dependency is needed
    for the ordinary record interface.
    """
    if isinstance(frame, Sequence) and not isinstance(frame, (str, bytes)):
        return frame
    if hasattr(frame, "itertuples") and hasattr(frame, "columns"):
        if not frame.columns.is_unique or not all(
            isinstance(k, str) and k.strip() for k in frame.columns
        ):
            raise ValueError("Supply distinct, nonempty string column names")
        if not len(frame.columns):
            raise ValueError("A sampling frame needs at least one column")
        # Keep extension dtypes and large integers out of a floating point
        # matrix. A nullable value must not become the literal string '<NA>'.
        values = frame.astype(object).where(frame.notna(), None)
        return values.to_dict(orient="records")
    raise TypeError("Pass a sequence of row mappings or a pandas DataFrame")


@dataclass(frozen=True)
class Draw:
    repeat: int
    attempt: int
    state: str
    rows: tuple[int, ...]
    estimate: float | None
    reason: str | None


@dataclass(frozen=True)
class SamplingSeries:
    """Positions in draws and units address the supplied frame, including repeat selections."""

    design: dict
    units: list[dict]
    draws: list[Draw]
    summary: dict


def _opportunity(n, k, with_replacement):
    """Marginal probability of at least one appearance in the proposal."""
    if not k:
        return 0.0, "excluded"
    if with_replacement and n > 1:
        return -expm1(k * log1p(-1 / n)), "variable"
    if n == 1 or k >= n:
        return 1.0, "mandatory"
    return k / n, "variable"


def _index(frame, unit, strata):
    units = defaultdict(list)
    by_unit = {}
    for i, row in enumerate(frame):
        key = row[unit]
        group = tuple(row[f] for f in strata)
        if any(not isinstance(v, str) or not v.strip() for v in (key, *group)):
            raise ValueError("Declare each unit and stratum explicitly, including unknown strata")
        if key in by_unit and by_unit[key] != group:
            raise ValueError(f"One sampling unit has multiple strata: {key}")
        units[key].append(i)
        by_unit[key] = group
    groups = defaultdict(list)
    for key in sorted(units):
        groups[by_unit[key]].append(key)
    return units, groups


def _allocation(groups, strata, quota, replacement, shortfall):
    if isinstance(quota, Mapping):
        if set(groups) - quota.keys():
            raise ValueError("Supply an allocation for every stratum, including intentional zeros")
        for key in quota:
            if (
                not isinstance(key, tuple)
                or len(key) != len(strata)
                or not all(isinstance(s, str) and s.strip() for s in key)
            ):
                raise ValueError("Index the allocation by tuples in stratification order")
        allocation = dict(quota)
    else:
        allocation = dict.fromkeys(groups or {()}, quota)
    problems = []
    cells = []
    for group, k in sorted(allocation.items()):
        if type(k) is not int or k < 0:
            raise ValueError("Use integer allocations of zero or more units")
        n = len(groups.get(group, []))
        actual = k
        problem = None
        if k and not n:
            problem = "empty_stratum"
        elif not replacement and k > n:
            if shortfall == "fail":
                problem = "too_few_units"
            elif shortfall == "census":
                actual = n
        if problem:
            problems.append(f"{problem}: {group!r}")
        cells.append(
            dict(
                stratum=group,
                population=n,
                requested=k,
                allocated=0 if problem else actual,
                problem=problem,
                supplements=max(0, k - n) if shortfall == "supplement" and n else 0,
            )
        )
    if not any(c["requested"] for c in cells):
        problems.append("empty_allocation")
    return cells, problems


def stratified_draws(
    frame: Sequence[Mapping],
    *,
    unit: str,
    quota: int | Mapping[tuple[str, ...], int],
    repeats: int,
    seed: int,
    estimate: Callable[[tuple[int, ...]], float | str | None],
    strata: Sequence[str] = (),
    replacement: bool = False,
    shortfall: str = "fail",
    reject: Callable[[tuple[int, ...]], str | None] | None = None,
    constraint: str | None = None,
    max_attempts: int = 1,
) -> SamplingSeries:
    """Sample units uniformly within strata and carry all their records together.

    The estimator gets zero-based positions in frame order within each selected unit,
    including repeated selections. Return a finite estimate or a reason a draw cannot
    be evaluated. A rejection rule returns a nonempty reason or None. Rejection may
    trigger a fresh attempt; a poor or missing estimate never does.
    """
    if isinstance(strata, str) or len(set(strata)) != len(strata):
        raise ValueError("Supply a sequence of distinct stratification column names")
    if type(replacement) is not bool or shortfall not in ("fail", "census", "supplement"):
        raise ValueError("Specify replacement and how to handle a short stratum")
    if replacement and shortfall != "fail":
        raise ValueError("A replacement design already allows repeated units")
    if any(type(n) is not int or n < 1 for n in (repeats, max_attempts)) or type(seed) is not int:
        raise ValueError("Use positive integer replication and attempt counts and an integer seed")
    if not (
        reject is None
        and constraint is None
        and max_attempts == 1
        or (callable(reject) and isinstance(constraint, str) and constraint.strip())
    ):
        raise ValueError("Additional attempts require a named rejection rule")
    frame = frame_records(frame)
    units, groups = _index(frame, unit, strata)
    cells, problems = _allocation(groups, strata, quota, replacement, shortfall)
    design = dict(
        unit=unit,
        strata=tuple(strata),
        allocation=cells,
        replacement=replacement,
        shortfall=shortfall,
        repeats=repeats,
        max_attempts=max_attempts,
        seed=seed,
        generator="Python random.Random (MT19937)",
        constraint=constraint,
        references=method_references("stratified-design"),
    )
    rng = Random(seed)
    proposals, appearances, multiplicities = Counter(), Counter(), Counter()
    draws = []
    for i in range(1, repeats + 1):
        if problems:
            draws.append(Draw(i, 1, "infeasible", (), None, "; ".join(problems)))
            continue
        for j in range(1, max_attempts + 1):
            chosen = []
            for cell in cells:
                k, n = cell["allocated"], cell["population"]
                if not k:
                    continue
                pool = groups[cell["stratum"]]
                if replacement:
                    chosen.extend(rng.choices(pool, k=k))
                elif k >= n:
                    chosen.extend(pool)
                    if k > n:
                        chosen.extend(rng.choices(pool, k=k - n))
                else:
                    chosen.extend(rng.sample(pool, k))
            positions = tuple(row for key in chosen for row in units[key])
            proposals.update(set(chosen))
            refusal = reject(positions) if reject is not None else None
            if refusal is not None:
                if not isinstance(refusal, str) or not refusal.strip():
                    raise ValueError("A rejected proposal needs a reason")
                draws.append(Draw(i, j, "rejected", positions, None, refusal))
                continue
            appearances.update(set(chosen))
            multiplicities.update(chosen)
            value = estimate(positions)
            if value is None or isinstance(value, str):
                draws.append(
                    Draw(
                        i,
                        j,
                        "not_estimable",
                        positions,
                        None,
                        (value or "").strip() or "not_estimable",
                    )
                )
            else:
                if isinstance(value, bool) or not isfinite(value):
                    raise ValueError("Return a finite estimate or a reason for non-estimability")
                draws.append(Draw(i, j, "estimated", positions, float(value), None))
            break

    counts = Counter(d.state for d in draws)
    accepted = counts["estimated"] + counts["not_estimable"]
    chances = []
    for cell in cells:
        group = cell["stratum"]
        n = cell["population"]
        if not n:
            continue
        k = cell["requested"]
        chance, status = _opportunity(n, k, replacement)
        if problems:
            chance, status = None, "infeasible"
        for key in groups[group]:
            chances.append(
                dict(
                    unit=key,
                    stratum=group,
                    rows=tuple(units[key]),
                    proposal_status=status,
                    proposal_inclusion=chance,
                    proposal_expected_count=None if problems else cell["allocated"] / n,
                    inclusion=chance if reject is None else None,
                    proposed=proposals[key],
                    accepted=appearances[key],
                    selections=multiplicities[key],
                )
            )
    summary = dict(
        frame_rows=len(frame),
        units=len(units),
        strata=len(cells),
        attempts=len(draws),
        proposed=len(draws) - counts["infeasible"],
        accepted=accepted,
        estimated=counts["estimated"],
        rejected=counts["rejected"],
        not_estimable=counts["not_estimable"],
        infeasible=counts["infeasible"],
        without_sample=repeats - accepted,
        mandatory_in_proposal=sum(c["proposal_status"] == "mandatory" for c in chances),
        zero_chance_in_proposal=sum(c["proposal_status"] == "excluded" for c in chances),
        never_in_accepted=sum(c["accepted"] == 0 for c in chances),
    )
    return SamplingSeries(design, chances, draws, summary)


def paired_draws(frame, *, estimators, baseline, target, **design):
    """One proposal and one rejection decision per attempt for all estimates.

    Callbacks use the same row positions. A missing estimate retains the
    accepted draw for the other methods. Deltas use only common successes.
    """
    if (
        not isinstance(target, str)
        or not target.strip()
        or baseline not in estimators
        or len(estimators) < 2
        or any(
            not isinstance(k, str) or not k.strip() or not callable(v)
            for k, v in estimators.items()
        )
    ):
        raise ValueError("Declare a shared target, baseline and named estimators")
    first = stratified_draws(frame, estimate=estimators[baseline], **design)
    series, comparisons = {baseline: first}, {}
    for label, estimator in estimators.items():
        if label == baseline:
            continue
        draws, deltas = [], []
        for before in first.draws:
            if before.state not in {"estimated", "not_estimable"}:
                draws.append(before)
                continue
            value = estimator(before.rows)
            if value is None or isinstance(value, str):
                after = replace(
                    before,
                    state="not_estimable",
                    estimate=None,
                    reason=(value or "").strip() or "not_estimable",
                )
            elif isinstance(value, bool) or not isfinite(value):
                raise ValueError("Return a finite estimate or a reason for non-estimability")
            else:
                after = replace(before, state="estimated", estimate=float(value), reason=None)
            draws.append(after)
            delta = (
                after.estimate - before.estimate
                if after.estimate is not None and before.estimate is not None
                else None
            )
            if delta is not None and not isfinite(delta):
                raise ValueError("Use a common finite scale for paired differences")
            deltas.append(
                dict(
                    repeat=before.repeat,
                    attempt=before.attempt,
                    delta=delta,
                    baseline_reason=before.reason,
                    alternative_reason=after.reason,
                )
            )
        success = sum(d.state == "estimated" for d in draws)
        series[label] = replace(
            first,
            draws=draws,
            summary=dict(first.summary, estimated=success, not_estimable=len(deltas) - success),
        )
        shared = [d["delta"] for d in deltas if d["delta"] is not None]
        comparisons[label] = dict(
            attempted=first.summary["attempts"],
            accepted=len(deltas),
            estimated_together=len(shared),
            mean_delta=fsum(x / len(shared) for x in shared) if shared else None,
            paired=deltas,
        )
    return dict(baseline=baseline, target=target, series=series, comparisons=comparisons)
