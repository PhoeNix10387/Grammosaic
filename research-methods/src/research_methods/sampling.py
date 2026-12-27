"""Repeated stratified selection of units, with a record of every attempted draw."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import expm1, fsum, isfinite, log1p
from random import Random

import numpy as np

from .measurement_values import _native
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

    def check_frame(self, frame):
        """Match the ordered input, allowing additional display-only columns."""
        rows = frame_records(frame)
        binding = self.design["frame"]
        if _frame_binding(rows, binding["columns"]) != binding:
            raise ValueError(
                "Draw positions do not address this frame. Reuse the original input "
                "or rerun the design and estimator on the changed records."
            )
        if (
            "fixed_frame" in self.design
            and _frame_binding(self.design["fixed_rows"]) != self.design["fixed_frame"]
        ):
            raise ValueError("The fixed reference no longer matches the original input")
        return rows


def _cell(value):
    # DataFrame/NumPy scalar wrappers are incidental. Codes such as True, 1,
    # 1.0 and "1" are different observations even if Python considers them equal.
    value = _native(value)
    if isinstance(value, Mapping):
        return ["map", sorted((k, _cell(v)) for k, v in value.items())]
    if isinstance(value, (list, tuple)):
        return [type(value).__name__, list(map(_cell, value))]
    if hasattr(value, "isoformat"):
        return [type(value).__name__, value.isoformat()]
    return value


def _frame_binding(rows, columns=None):
    if columns is None:
        fields = {k for row in rows for k in row}
        if not all(isinstance(k, str) and k.strip() for k in fields):
            raise ValueError("Use named columns in the sampling frame")
        columns = sorted(fields)
    digest = hashlib.sha256()
    for row in rows:
        # A missing cell and an explicit null must remain distinguishable.
        ordered = [[_cell(row[k])] if k in row else [] for k in columns]
        record = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))
        digest.update(record.encode("utf-8"))
        digest.update(b"\n")
    return dict(columns=columns, rows=len(rows), sha256=digest.hexdigest())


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


def draw_units(
    frame: Sequence[Mapping],
    *,
    unit: str,
    quota: int | Mapping[tuple[str, ...], int],
    repeats: int,
    seed: int,
    strata: Sequence[str] = (),
    replacement: bool = False,
    shortfall: str = "fail",
    reject: Callable[[tuple[int, ...]], str | None] | None = None,
    constraint: str | None = None,
    max_attempts: int = 1,
    generator: str = "MT19937",
) -> SamplingSeries:
    """Sample units uniformly within strata and carry all their records together.

    Retain ordered positions, including multiplicity. A rejection rule returns
    a nonempty reason or None and may trigger a fresh attempt. Subsequent
    estimation never changes the selected units.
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
    if generator not in ("MT19937", "PCG64"):
        raise ValueError("Select MT19937 or PCG64")
    frame = frame_records(frame)
    units, groups = _index(frame, unit, strata)
    cells, problems = _allocation(groups, strata, quota, replacement, shortfall)
    design = dict(
        unit=unit,
        frame=_frame_binding(frame),
        strata=tuple(strata),
        allocation=cells,
        replacement=replacement,
        shortfall=shortfall,
        repeats=repeats,
        max_attempts=max_attempts,
        seed=seed,
        generator="NumPy PCG64" if generator == "PCG64" else "Python random.Random (MT19937)",
        constraint=constraint,
        references=method_references("stratified-design"),
    )
    rng = Random(seed) if generator == "MT19937" else np.random.Generator(np.random.PCG64(seed))

    def sample(pool, k, replace):
        if isinstance(rng, Random):
            return rng.choices(pool, k=k) if replace else rng.sample(pool, k)
        positions = (
            rng.integers(len(pool), size=k) if replace else rng.choice(len(pool), k, replace=False)
        )
        return [pool[i] for i in positions]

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
                    chosen.extend(sample(pool, k, True))
                elif k >= n:
                    chosen.extend(pool)
                    if k > n:
                        chosen.extend(sample(pool, k - n, True))
                else:
                    chosen.extend(sample(pool, k, False))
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
            draws.append(Draw(i, j, "selected", positions, None, None))
            break

    counts = Counter(d.state for d in draws)
    accepted = counts["selected"]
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


def estimate_draws(
    plan: SamplingSeries,
    frame,
    *,
    estimate: Callable[[tuple[int, ...]], float | str | None],
) -> SamplingSeries:
    """Apply one estimator to the accepted positions of a saved design.

    The callback receives positions including repeated rows, and may report a
    failure as a nonempty reason or None. All columns supplied to the estimator
    are bound to its result. Add display-only columns at export time. Inputs
    outside the frame remain the caller's responsibility.
    """
    rows = plan.check_frame(frame)
    binding = plan.design["frame"]
    if any(key not in binding["columns"] for row in rows for key in row):
        binding = _frame_binding(rows)
    result = _estimated_series(
        plan,
        (
            estimate(draw.rows)
            for draw in plan.draws
            if draw.state not in {"infeasible", "rejected"}
        ),
    )
    result.design["frame"] = binding
    return result


def _estimated_series(plan, values):
    """Bind precomputed or streamed estimates in proposal order."""
    draws = []
    iterator = iter(values)
    for draw in plan.draws:
        if draw.state in {"rejected", "infeasible"}:
            draws.append(draw)
            continue
        value = next(iterator)
        if value is None or isinstance(value, str):
            draws.append(
                replace(
                    draw,
                    state="not_estimable",
                    estimate=None,
                    reason=(value or "").strip() or "not_estimable",
                )
            )
        elif isinstance(value, bool) or not isfinite(value):
            raise ValueError("Return a finite estimate or a reason for non-estimability")
        else:
            draws.append(replace(draw, state="estimated", estimate=float(value), reason=None))
    estimated = sum(draw.state == "estimated" for draw in draws)
    summary = dict(
        plan.summary, estimated=estimated, not_estimable=plan.summary["accepted"] - estimated
    )
    # An inference describes its associated estimator, not the selection alone.
    design = {
        k: v for k, v in plan.design.items() if k not in {"inference", "fixed_rows", "fixed_frame"}
    }
    return replace(plan, draws=draws, summary=summary, design=design)


def stratified_draws(
    frame,
    *,
    unit,
    quota,
    repeats,
    seed,
    estimate,
    strata=(),
    replacement=False,
    shortfall="fail",
    reject=None,
    constraint=None,
    max_attempts=1,
    generator="MT19937",
) -> SamplingSeries:
    """Draw units and estimate once per accepted draw, without retrying failed estimates."""
    rows = frame_records(frame)
    plan = draw_units(
        rows,
        unit=unit,
        quota=quota,
        repeats=repeats,
        seed=seed,
        strata=strata,
        replacement=replacement,
        shortfall=shortfall,
        reject=reject,
        constraint=constraint,
        max_attempts=max_attempts,
        generator=generator,
    )
    return estimate_draws(plan, rows, estimate=estimate)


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
    rows = frame_records(frame)
    plan = draw_units(rows, **design)
    series = {key: estimate_draws(plan, rows, estimate=f) for key, f in estimators.items()}
    first, comparisons = series[baseline], {}
    for label, other in series.items():
        if label == baseline:
            continue
        deltas = []
        for before, after in zip(first.draws, other.draws, strict=True):
            if before.state in {"infeasible", "rejected"}:
                continue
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
        shared = [d["delta"] for d in deltas if d["delta"] is not None]
        comparisons[label] = dict(
            attempted=first.summary["attempts"],
            accepted=len(deltas),
            estimated_together=len(shared),
            mean_delta=fsum(x / len(shared) for x in shared) if shared else None,
            paired=deltas,
        )
    return dict(baseline=baseline, target=target, series=series, comparisons=comparisons)


def resampling_interval(estimates, *, independent_counts, confidence_level=0.95, identical=False):
    """Describe estimable repetitions separately from percentile inference.

    Each count addresses one required, randomly sampled arm. A fixed benchmark
    is excluded by design. An exact identity can be asserted only on scientific
    grounds, never inferred from a negligible spread among repetitions.
    """
    counts = tuple(independent_counts)
    if not counts or any(type(n) is not int or n < 0 for n in counts):
        raise ValueError("Specify observed independent unit counts for every random arm")
    if not isfinite(confidence_level) or not 0 < confidence_level < 1:
        raise ValueError("Supply a confidence level strictly between zero and one")
    values = [v for v in estimates if v is not None]
    if any(isinstance(v, bool) or not isfinite(v) for v in values):
        raise ValueError("Supply finite repetition estimates or None for unavailable draws")
    if identical and any(v != 0 for v in values):
        raise ValueError("A difference by identity must be zero")
    result = dict(
        successful_replicates=len(values),
        observed_range=[min(values), max(values)] if values else None,
        interval=None,
    )
    if identical and values:
        reason = "identity"
    elif min(counts) < 2:
        reason = "insufficient_independent_units"
    elif len(values) < 2:
        reason = "insufficient_estimable_replicates"
    else:
        alpha = (1 - confidence_level) / 2
        # Centering interpolation on one endpoint can overflow for finite
        # values of opposite signs. In that case use a convex combination.
        with np.errstate(over="ignore", invalid="ignore"):
            low, high = np.quantile(values, [alpha, 1 - alpha]).tolist()
        if not (isfinite(low) and isfinite(high)):
            ordered = sorted(values)

            def quantile(p):
                position = p * (len(ordered) - 1)
                index = int(position)
                fraction = position - index
                if not fraction:
                    return ordered[index]
                return ordered[index] * (1 - fraction) + ordered[index + 1] * fraction

            low, high = quantile(alpha), quantile(1 - alpha)
        if low == high:
            reason = "collapsed_percentiles"
        else:
            result["interval"] = [low, high]
            reason = "percentile"
    return dict(**result, interpretation=reason)
