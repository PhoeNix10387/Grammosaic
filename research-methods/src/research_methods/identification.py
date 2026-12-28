"""Conditional identification on a declared frame, with separate exploratory searches."""

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product
from math import isfinite, prod
from random import Random
from typing import Literal

from .method_references import method_references

Reason = Literal["missing", "coarsened", "eligibility", "pairing", "conflict", "frame"]
Value = str | int | float | bool | None
Number = int | float | Fraction
Assignment = dict[str, Value]


def _positions(key, kind, rows):
    if not key.strip() or kind not in (
        "missing",
        "coarsened",
        "eligibility",
        "pairing",
        "conflict",
        "frame",
    ):
        raise ValueError("Name the unknown and the reason for uncertainty")
    rows = tuple(rows)
    if any(type(i) is not int or i < 0 for i in rows):
        raise ValueError("Original positions must be zero-based row indices")
    return tuple(dict.fromkeys(rows))


def _number(value) -> Fraction:
    if isinstance(value, bool | str):
        raise ValueError("Specify a finite number")
    try:
        ratio = (
            Fraction(*value.as_integer_ratio())
            if hasattr(value, "as_integer_ratio")
            else Fraction(value)
        )
        return Fraction(int(ratio.numerator), int(ratio.denominator))
    except (ValueError, TypeError, OverflowError, ZeroDivisionError) as error:
        raise ValueError("Specify a finite number") from error


def threshold_options(lower, upper, threshold, *, include_equal=True):
    """Compare a closed measured interval with a threshold without imputing a midpoint."""
    low, high, cut = map(_number, (lower, upper, threshold))
    if low > high:
        raise ValueError("A lower limit cannot exceed an upper limit")
    return tuple(
        side
        for side, possible in (
            ("below", low < cut),
            ("equal", include_equal and low <= cut <= high),
            ("above", high > cut),
        )
        if possible
    )


@dataclass(frozen=True)
class Unknown:
    """One shared uncertainty. Rows locate all affected contributions in the original frame."""

    key: str
    kind: Reason
    options: Sequence[Value]
    rows: Sequence[int] = ()
    note: str = ""

    def __post_init__(self):
        if (
            isinstance(self.options, str)
            or not self.options
            or any(
                not isinstance(v, str | bool | int | float | None)
                or isinstance(v, float)
                and not isfinite(v)
                for v in self.options
            )
        ):
            raise ValueError("A finite domain needs explicit scalar alternatives")
        if len(set(self.options)) != len(self.options):
            raise ValueError("Domain alternatives must be distinct")
        object.__setattr__(self, "options", tuple(self.options))
        object.__setattr__(self, "rows", _positions(self.key, self.kind, self.rows))


@dataclass(frozen=True)
class Interval:
    """One real-valued record with defensible closed limits, where available."""

    key: str
    lower: Number | None
    upper: Number | None
    rows: Sequence[int] = ()
    note: str = ""
    kind: Reason = "missing"

    def __post_init__(self):
        object.__setattr__(self, "rows", _positions(self.key, self.kind, self.rows))
        for limit in self.lower, self.upper:
            if limit is not None:
                _number(limit)
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError("A lower limit cannot exceed an upper limit")


@dataclass(frozen=True, slots=True)
class Case:
    """One actual configuration. Excluded and undefined configurations stay distinguishable."""

    options: tuple[Value, ...]
    value: Number | None
    state: Literal["evaluated", "excluded", "undefined"]
    reason: str | None = None


@dataclass(frozen=True)
class Endpoint:
    value: Number
    assignment: Mapping[str, Value | Fraction]
    denominator: Fraction | None = None
    sides: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def exact(self):
        return not isinstance(self.value, float)

    @property
    def rounding_error(self):
        """Exact absolute conversion error when displaying a rational as a binary float."""
        if self.exact:
            return abs(Fraction(float(self.value)) - self.value)
        return None


def _cardinality(factors: Iterable[int]) -> int | str:
    """Keep very large finite counts exact across JSON and browser readers."""
    counts = Counter(factors)
    if 0 in counts:
        return 0
    total = prod(size**n for size, n in counts.items())
    if total < 2**53:
        return total
    return " × ".join(f"{size}^{n}" for size, n in sorted(counts.items()) if size > 1)


@dataclass(frozen=True)
class _RatioTerms:
    """Materialized local choices. Condition later without re-running the user's callback."""

    target: str
    assumptions: str
    offset: tuple[Fraction, Fraction]
    effects: dict[str, dict[Value, tuple[Fraction, Fraction]]]

    def restrict(self, unknowns, fixed):
        numerator, denominator = self.offset
        rest = []
        for item in unknowns:
            if item.key not in self.effects:
                continue
            if item.key in fixed:
                a, b = self.effects[item.key][fixed[item.key]]
                numerator += a
                denominator += b
            else:
                rest.append(item)
        return ratio_bounds(
            rest,
            lambda k, v: self.effects[k][v],
            target=self.target,
            assumptions=self.assumptions,
            offset=(numerator, denominator),
        )


def _check_domain(target, assumptions, facts):
    if not target.strip() or not assumptions.strip():
        raise ValueError("State the target and the assumptions defining its domain")
    if len({d.key for d in facts}) != len(facts):
        raise ValueError("Provide one domain per shared unknown, with all affected rows")


@dataclass
class RangeResult:
    """Extrema belong to the declared domain, conditional on the statistic being defined."""

    target: str
    assumptions: str
    method: Literal[
        "enumeration", "random_search", "linear", "fractional", "ratio_difference", "unresolved"
    ]
    unknowns: tuple[Unknown | Interval, ...]
    minimum: Endpoint | None = None
    maximum: Endpoint | None = None
    cases: list[Case] = field(default_factory=list, repr=False)
    undefined: int = 0
    undefined_label: str | None = None
    excluded: int = 0
    seed: int | None = None
    needs: list[str] = field(default_factory=list)
    iterations: tuple[int, int] | None = None
    terms: tuple[_RatioTerms, ...] = field(default=(), repr=False)

    frame_roles: dict[str, dict[str, tuple[int, ...]]] = field(default_factory=dict, repr=False)

    def conditioned(self, fixed: Mapping[str, Value]):
        """Evaluate the original independent domains with specified options held fixed."""
        if not self.terms:
            raise ValueError(
                "Only exact additive ratios and their disjoint differences support this operation"
            )
        options = {u.key: u.options for u in self.unknowns}
        for k, v in fixed.items():
            if not any(type(v) is type(x) and x == v for x in options.get(k, ())):
                raise ValueError(f"Outside the declared alternatives for {k}")
        arms = [spec.restrict(self.unknowns, fixed) for spec in self.terms]
        if len(arms) == 1:
            return arms[0]
        return ratio_difference(
            reference=arms[0], comparison=arms[1], target=self.target, assumptions=self.assumptions
        )

    def __post_init__(self):
        _check_domain(self.target, self.assumptions, self.unknowns)

    @property
    def status(self):
        if self.method == "random_search":
            return "explored"
        if self.needs:
            return "unresolved"
        if self.minimum is None or self.maximum is None:
            return "undefined" if self.undefined else "infeasible"
        if self.undefined:
            return "conditional"
        return "identified" if self.minimum.value == self.maximum.value else "bounded"

    @property
    def bounds(self):
        if self.status not in ("bounded", "identified"):
            return None
        return (self.minimum.value, self.maximum.value)

    @property
    def references(self):
        keys = ["partial-identification"]
        if self.method in ("fractional", "ratio_difference"):
            keys.append("fractional-optimization")
        return method_references(*keys)

    def summary(self):
        """Machine-readable scope and numerical guarantees, with no assignments or row data."""
        report = dict(
            method=self.method,
            status=self.status,
            target=self.target,
            assumptions=self.assumptions,
            unknowns=len(self.unknowns),
            reasons=dict(Counter(d.kind for d in self.unknowns)),
        )
        if self.method in ("random_search", "enumeration", "fractional", "ratio_difference"):
            report["configurations"] = _cardinality(len(d.options) for d in self.unknowns)
            report["undefined"] = self.undefined if self.undefined < 2**53 else self.undefined_label
            report["excluded"] = self.excluded
        if self.frame_roles:
            report["frame_counts"] = {
                name: {role: len(indices) for role, indices in roles.items()}
                for name, roles in self.frame_roles.items()
            }
        if self.cases:
            report.update(
                attempts=len(self.cases), evaluated=len(self.cases) - self.excluded - self.undefined
            )
        if self.seed is not None:
            report["seed"] = self.seed
        if self.needs:
            report["needs"] = self.needs
        if self.iterations:
            report["iterations"] = self.iterations
        if (
            self.method in ("fractional", "ratio_difference", "linear")
            and self.minimum
            and self.maximum
        ):
            report["optimization_gap"] = 0
        for side, endpoint in (("lower", self.minimum), ("upper", self.maximum)):
            if endpoint is None:
                continue
            label = {"explored": "seen_", "conditional": "conditional_"}.get(self.status, "")
            report[label + side] = float(endpoint.value)
            if endpoint.exact:
                report[label + side + "_exact"] = str(endpoint.value)
                report[label + side + "_rounding_error"] = str(endpoint.rounding_error)
            if endpoint.sides:
                report[label + side + "_sides"] = endpoint.sides
            if endpoint.denominator is not None:
                report[label + side + "_denominator"] = str(endpoint.denominator)
        return report


def unresolved(*, target: str, assumptions: str, needs: Sequence[str]):
    """Record why a frame, admissible values or other required information are unavailable."""
    if isinstance(needs, str) or not needs or any(not note.strip() for note in needs):
        raise ValueError("Name each missing condition")
    return RangeResult(target, assumptions, "unresolved", (), needs=list(needs))


def _selections(facts, draws, seed):
    if draws is None:
        if seed is not None:
            raise ValueError("Supply a seed only for random exploration")
        return product(*(f.options for f in facts))
    if type(draws) is not int or draws < 1 or type(seed) is not int:
        raise ValueError("Set positive random draws and a seed")
    rng = Random(seed)
    return (tuple(rng.choice(f.options) for f in facts) for _ in range(draws))


def _evaluate(trial, evaluate, reject):
    reason = reject(trial.copy()) if reject else None
    if reason is not None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A rejected configuration requires a reason")
        return None, "excluded", reason
    value = evaluate(trial)
    if isinstance(value, str) or value is None:
        return None, "undefined", (value or "").strip() or "undefined"
    if isinstance(value, bool) or not isfinite(value):
        raise ValueError("Return a finite estimate or the reason it is undefined")
    if not isinstance(value, (int, float, Fraction)):
        value = float(value)
    return value, "evaluated", None


def one_at_a_time(
    unknowns: Iterable[Unknown],
    evaluate: Callable[[Assignment], Number | str | None],
    *,
    baseline: Mapping[str, Value],
    target: str,
    assumptions: str,
    reject: Callable[[Assignment], str | None] | None = None,
):
    """Change each original decision in turn, holding the others at baseline.

    The callback sees the complete assignment. Apply a decision to all affected
    records and rebuild support inside it. Only the changed coordinate is stored
    per attempt. The scan says nothing about untried joint changes.
    """
    facts = tuple(unknowns)
    _check_domain(target, assumptions, facts)
    original = dict(baseline)
    if original.keys() != {f.key for f in facts}:
        raise ValueError("Give one baseline option for each declared key")
    for fact in facts:
        value = original[fact.key]
        if not any(type(v) is type(value) and v == value for v in fact.options):
            raise ValueError(f"Unknown baseline option for {fact.key}")
    base, status, reason = _evaluate(original.copy(), evaluate, reject)
    attempts = []
    for fact in facts:
        before = original[fact.key]
        for after in fact.options:
            if after == before:
                continue
            trial = original.copy()
            trial[fact.key] = after
            value, state, why = _evaluate(trial, evaluate, reject)
            delta = None if value is None or base is None else value - base
            if isinstance(delta, float) and not isfinite(delta):
                raise ValueError("Choose units that give a finite change in estimate")
            attempts.append(
                dict(
                    key=fact.key,
                    kind=fact.kind,
                    rows=list(fact.rows),
                    note=fact.note,
                    before=before,
                    after=after,
                    estimate=value,
                    state=state,
                    reason=why,
                    delta=delta,
                )
            )
    return dict(
        target=target,
        assumptions=assumptions,
        baseline=dict(assignment=original, estimate=base, state=status, reason=reason),
        attempts=attempts,
        method_references=method_references("one-at-a-time"),
    )


def configurations(
    unknowns: Iterable[Unknown],
    evaluate: Callable[[Assignment], Number | str | None],
    *,
    target: str,
    assumptions: str,
    reject: Callable[[Assignment], str | None] | None = None,
    draws: int | None = None,
    seed: int | None = None,
) -> RangeResult:
    """Compute all finite combinations, or explicitly report only randomly explored extrema.

    A restriction returns a reason to exclude a combination before evaluation. A statistic
    returns a finite value, or a reason it is undefined despite a feasible configuration.
    Exceptions propagate. No retries, frequency weights or probabilities are implied.
    """
    facts = tuple(unknowns)
    result = RangeResult(
        target, assumptions, "enumeration" if draws is None else "random_search", facts, seed=seed
    )
    keys = tuple(f.key for f in facts)
    for row in _selections(facts, draws, seed):
        trial = dict(zip(keys, row, strict=True))
        value, state, reason = _evaluate(trial, evaluate, reject)
        result.cases.append(Case(row, value, state, reason))
        if state == "excluded":
            result.excluded += 1
            continue
        if state == "undefined":
            result.undefined += 1
            continue
        if not result.minimum or value < result.minimum.value:
            result.minimum = Endpoint(value, dict(zip(keys, row, strict=True)))
        if not result.maximum or value > result.maximum.value:
            result.maximum = Endpoint(value, dict(zip(keys, row, strict=True)))
    return result


def linear_bounds(
    terms: Iterable[tuple[Interval, Number]], *, target: str, assumptions: str, constant: Number = 0
) -> RangeResult:
    """Exact extrema of a linear statistic on an independent box, merging repeated terms."""
    facts = {}
    totals = Counter()
    for fact, coefficient in terms:
        if previous := facts.get(fact.key):
            if (previous.lower, previous.upper, previous.kind, previous.note) != (
                fact.lower,
                fact.upper,
                fact.kind,
                fact.note,
            ):
                raise ValueError("All contributions of one unknown must use the same domain")
            fact = Interval(
                fact.key, fact.lower, fact.upper, (*previous.rows, *fact.rows), fact.note, fact.kind
            )
        facts[fact.key] = fact
        totals[fact.key] += _number(coefficient)
    result = RangeResult(target, assumptions, "linear", tuple(facts.values()))

    def endpoint(minimize):
        value = _number(constant)
        used = {}
        incomplete = False
        for key, fact in facts.items():
            if not (coefficient := totals[key]):
                continue
            lower = minimize == (coefficient > 0)
            x = fact.lower if lower else fact.upper
            if x is None:
                result.needs.append(f"{key}: {'lower' if lower else 'upper'} limit")
                incomplete = True
            else:
                value += coefficient * _number(x)
                used[key] = x
        return None if incomplete else Endpoint(value, used)

    result.minimum = endpoint(True)
    result.maximum = endpoint(False)
    return result


def ratio_bounds(
    unknowns: Iterable[Unknown],
    contribution: Callable[[str, Value], tuple[Number, Number]],
    *,
    target: str,
    assumptions: str,
    offset: tuple[Number, Number] = (0, 0),
) -> RangeResult:
    """Sharp finite extrema of a ratio with additive, choice-local contributions.

    A shared key contributes its total across all its occurrences for a given option.
    Joint restrictions must first be encoded as one choice or handled by enumeration.
    Exact Dinkelbach steps terminate when the optimized residual equals zero.
    """
    facts = tuple(unknowns)
    result = RangeResult(target, assumptions, "fractional", facts)
    base_num, base_den = map(_number, offset)
    effects = []
    for fact in facts:
        alternatives = []
        for option in fact.options:
            a, b = contribution(fact.key, option)
            alternatives.append((_number(a), _number(b)))
        effects.append(alternatives)
    if base_den < 0 or any(b < 0 for group in effects for _, b in group):
        raise ValueError("Give nonnegative denominator contributions")
    result.terms = (
        _RatioTerms(
            target,
            assumptions,
            (base_num, base_den),
            {
                fact.key: dict(zip(fact.options, choices, strict=True))
                for fact, choices in zip(facts, effects, strict=True)
            },
        ),
    )
    if not base_den:
        zero_mass = [sum(b == 0 for _, b in group) for group in effects]
        result.undefined = prod(zero_mass)
        if result.undefined >= 2**53:
            result.undefined_label = _cardinality(zero_mass)
        if result.undefined == prod(map(len, effects)):
            return result

    def solve(sign):
        point = Fraction()
        iteration = 0
        while True:
            iteration += 1
            # Maximize sign*(numerator - point*denominator), choosing positive
            # mass on ties. Each group has independent options.
            scores = [[sign * (a - point * b) for a, b in group] for group in effects]
            chosen = [
                max(range(len(group)), key=lambda i, j=j: (scores[j][i], effects[j][i][1]))
                for j, group in enumerate(effects)
            ]
            if base_den == 0 and not any(
                group[i][1] for group, i in zip(effects, chosen, strict=True)
            ):
                # The unrestricted optimum has zero denominator. Among positive
                # alternatives the cheapest single change is globally optimal.
                _, j, i = max(
                    (scores[j][i] - scores[j][chosen[j]], j, i)
                    for j, group in enumerate(effects)
                    for i, (_, b) in enumerate(group)
                    if b
                )
                chosen[j] = i
            n, d = base_num, base_den
            for group, i in zip(effects, chosen, strict=True):
                a, b = group[i]
                n += a
                d += b
            if n == point * d:
                return Endpoint(
                    point, {f.key: f.options[i] for f, i in zip(facts, chosen, strict=True)}, d
                ), iteration
            point = n / d

    result.minimum, lo = solve(-1)
    result.maximum, hi = solve(1)
    result.iterations = lo, hi
    return result


def ratio_difference(
    *, reference: RangeResult, comparison: RangeResult, target: str, assumptions: str
) -> RangeResult:
    """Sharp comparison minus reference for variation-independent finite ratio problems.

    Unknowns must not affect both arms. Use joint configurations when
    membership, eligibility or a shared source couples their choices.
    """
    arms = (reference, comparison)
    if any(a.method != "fractional" or len(a.terms) != 1 for a in arms):
        raise ValueError("Use two exact ratio_bounds results")
    if reference.terms[0].effects.keys() & comparison.terms[0].effects.keys():
        raise ValueError("Shared unknowns require a joint calculation")
    result = RangeResult(
        target,
        assumptions,
        "ratio_difference",
        reference.unknowns + comparison.unknowns,
        terms=reference.terms + comparison.terms,
    )
    r, c = [prod(len(f.options) for f in a.unknowns) for a in arms]
    result.undefined = r * c - (r - reference.undefined) * (c - comparison.undefined)
    if result.undefined >= 2**53:

        def display(a):
            return a.undefined if a.undefined < 2**53 else a.undefined_label

        rn, cn = [_cardinality(len(x.options) for x in a.unknowns) for a in arms]
        result.undefined_label = (
            f"({rn}) × ({cn}) − ({rn} − ({display(reference)})) × ({cn} − ({display(comparison)}))"
        )
    for role, arm in zip(("reference", "comparison"), arms, strict=True):
        if arm.frame_roles:
            result.frame_roles[role] = arm.frame_roles["rate"]
    if result.undefined == r * c:
        return result

    def side(a, e):
        return dict(
            target=a.target, numerator=str(e.value * e.denominator), denominator=str(e.denominator)
        )

    def endpoint(ref, cmp):
        return Endpoint(
            cmp.value - ref.value,
            {**ref.assignment, **cmp.assignment},
            sides=dict(reference=side(reference, ref), comparison=side(comparison, cmp)),
        )

    result.minimum = endpoint(reference.maximum, comparison.minimum)
    result.maximum = endpoint(reference.minimum, comparison.maximum)
    return result
