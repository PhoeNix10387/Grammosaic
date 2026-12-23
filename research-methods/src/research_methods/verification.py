"""Value of resolving shared unknowns under a declared finite possibility set."""

from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from itertools import product
from math import fsum, isfinite, prod
from typing import Literal

from .identification import Case, RangeResult, Unknown, Value, _cardinality
from .method_references import method_references


@dataclass(frozen=True)
class Check:
    """One source lookup can resolve several original facts. Cost uses a common unit."""

    name: str
    keys: tuple[str, ...]
    cost: float = 1
    access: str = ""
    group: str = ""

    def __post_init__(self):
        if not self.name.strip() or not self.keys or not isfinite(self.cost) or self.cost < 0:
            raise ValueError("Name the lookup, its facts and a finite nonnegative cost")
        if isinstance(self.keys, str):
            raise ValueError("Supply a sequence of original keys")
        object.__setattr__(self, "keys", tuple(dict.fromkeys(self.keys)))


@dataclass(frozen=True)
class Finding:
    """A research decision about a source. Only an adopted reading conditions later checks."""

    source: str
    status: Literal["adopted", "unavailable", "conflict", "uncertain", "proposed"]
    note: str
    facts: Mapping[str, Value] = field(default_factory=dict)
    check: str = ""


@dataclass(frozen=True)
class Verification:
    """Compare possible source checks without treating hypothetical values as observations."""

    domain: RangeResult
    history: tuple[Finding, ...] = ()

    def uncertain(self, *, model: str, weight: Callable):
        """Start a hypothetical plan with explicit joint masses on the surviving cases."""
        if not model.strip():
            raise ValueError("Name the assumptions behind the joint probabilities")
        if self.domain.terms:
            raise ValueError("A probability model for joint outcomes requires explicit enumeration")
        positions, cases, _ = self._remaining()
        if any(c.state != "evaluated" for c in cases):
            raise ValueError("Squared loss needs a defined value in every feasible case")
        masses = [float(weight(dict(zip(positions, c.options, strict=True)))) for c in cases]
        return InformationPlan(
            self.domain.target,
            self.domain.assumptions,
            model,
            tuple(self.domain.unknowns),
            tuple(cases),
            _probabilities(masses),
        )

    def revise(self, finding: Finding):
        if (
            not finding.source.strip()
            or not finding.note.strip()
            or finding.status not in ("adopted", "unavailable", "conflict", "uncertain", "proposed")
        ):
            raise ValueError("Record the source, assessment and explanation")
        if finding.status == "adopted" and not finding.facts:
            raise ValueError("An adopted reading needs observed facts")
        updated = replace(
            self, history=(*self.history, replace(finding, facts=dict(finding.facts)))
        )
        updated._remaining()
        return updated

    def _remaining(self, trace=None):
        if self.domain.method != "enumeration" and not self.domain.terms:
            raise ValueError("A worst-case guarantee needs a full enumeration")
        positions = {u.key: i for i, u in enumerate(self.domain.unknowns)}
        fixed = {}
        cases = [c for c in self.domain.cases if c.state != "excluded"]
        if self.domain.terms:
            cases = self.domain
        elif not cases:
            raise ValueError("The domain contains no feasible cases")
        if trace:
            trace(cases)
        for item in self.history:
            if item.status != "adopted":
                if trace:
                    trace(cases)
                continue
            additions = {}
            for key, value in item.facts.items():
                if key not in positions:
                    raise ValueError(f"Unknown fact {key!r}")
                i = positions[key]
                if not any(
                    type(value) is type(x) and value == x for x in self.domain.unknowns[i].options
                ):
                    raise ValueError(f"Outside the declared alternatives for {key}")
                if fixed.setdefault(i, value) != value:
                    raise ValueError("Conflicting evidence requires a new decision")
                additions[i] = value
            if self.domain.terms:
                cases = self._condition(fixed)
            else:
                cases = [c for c in cases if all(c.options[i] == v for i, v in additions.items())]
            if not cases:
                raise ValueError(
                    "Incompatible evidence. Revisit the assumptions before conditioning"
                )
            if trace:
                trace(cases)
        return positions, cases, fixed

    def _condition(self, fixed):
        return self.domain.conditioned({self.domain.unknowns[i].key: v for i, v in fixed.items()})

    def assess(
        self,
        *checks: Check,
        threshold=0,
        model="",
        weight: Callable | None = None,
        explanation: Callable | None = None,
    ):
        """Partition remaining cases by joint answers, conditional on successful retrieval.

        weight(assignment) gives joint masses under an explicitly named assumption.
        explanation(assignment) may classify competing accounts independently of the sign.
        Undefined outcomes prevent a finite guarantee. Search failure leaves the prior set intact.
        """
        if not checks or len({c.name for c in checks}) != len(checks):
            raise ValueError("Supply distinct lookup actions")
        if bool(model.strip()) != (weight is not None) or not isfinite(threshold):
            raise ValueError("Use explicit joint weights with a named model and a finite threshold")
        trajectory = []

        def track(rows):
            trajectory.append(extent(rows))

        def extent(rows):
            if isinstance(rows, RangeResult):
                defined = rows.bounds is not None
                lo, hi = rows.bounds or (None, None)
                cases = _cardinality(len(u.options) for u in rows.unknowns)
                undefined = rows.undefined if rows.undefined < 2**53 else rows.undefined_label
            else:
                valid = [c.value for c in rows if c.state == "evaluated"]
                defined = len(valid) == len(rows)
                lo, hi = (min(valid), max(valid)) if defined else (None, None)
                cases, undefined = len(rows), len(rows) - len(valid)
            direction = "unresolved"
            if defined:
                if lo > threshold:
                    direction = "above"
                elif hi < threshold:
                    direction = "below"
                elif lo == hi:
                    direction = "equal"
            return dict(
                cases=cases,
                undefined=undefined,
                lower=lo,
                upper=hi,
                direction=direction,
                width=hi - lo if defined else None,
            )

        pos, cases, fixed = self._remaining(track)
        keys = tuple(dict.fromkeys(k for c in checks for k in c.keys))
        if set(keys) - pos.keys():
            raise ValueError("Resolve original fact keys before comparing checks")
        columns = [pos[k] for k in keys]
        partitions = defaultdict(list)
        if self.domain.terms:
            if weight is not None or explanation is not None:
                raise ValueError(
                    "Joint probabilities and explanations need enumerated possibilities"
                )
            options = [
                (fixed[i],) if i in fixed else self.domain.unknowns[i].options for i in columns
            ]
            for answer in product(*options):
                partitions[answer] = self._condition(
                    {**fixed, **dict(zip(columns, answer, strict=True))}
                )
        else:
            for case in cases:
                partitions[tuple(case.options[i] for i in columns)].append(case)

        def summary(rows):
            data = extent(rows)
            if explanation:
                data["explanations"] = list(
                    dict.fromkeys(explanation(dict(zip(pos, c.options, strict=True))) for c in rows)
                )
            return data

        before = summary(cases)
        outcomes = []
        for values, remaining in partitions.items():
            after = summary(remaining)
            gain = before["width"] - after["width"] if before["width"] is not None else None
            entry = dict(answer=dict(zip(keys, values, strict=True)), gain=gain, **after)
            if weight is not None:
                w = [float(weight(dict(zip(pos, c.options, strict=True)))) for c in remaining]
                if any(v < 0 or not isfinite(v) for v in w):
                    raise ValueError("Use nonnegative finite joint weights")
                entry["probability"] = fsum(w)
            outcomes.append(entry)
        guaranteed = min(r["gain"] for r in outcomes) if before["width"] is not None else None
        expected = None
        if weight is not None:
            total = fsum(r["probability"] for r in outcomes)
            if total <= 0:
                raise ValueError("The proposed model gives no mass to the surviving cases")
            for r in outcomes:
                r["probability"] /= total
            if guaranteed is not None:
                expected = fsum(float(r["gain"]) * r["probability"] for r in outcomes)
        # The worst joint answer need not be the worst answer to either action.
        # Re-aggregate the same partitions instead of adding singleton gains.
        singles = {}
        for check in checks:
            if guaranteed is None:
                singles[check.name] = None
                continue
            spans = {}
            for o in outcomes:
                key = tuple(o["answer"][k] for k in check.keys)
                lo, hi = spans.get(key, (o["lower"], o["upper"]))
                spans[key] = min(lo, o["lower"]), max(hi, o["upper"])
            singles[check.name] = before["width"] - max(hi - lo for lo, hi in spans.values())
        return dict(
            target=self.domain.target,
            assumptions=self.domain.assumptions,
            checks=[asdict(c) for c in checks],
            history=[asdict(h) for h in self.history],
            trajectory=trajectory,
            single_guarantees=singles,
            gain_over_best_single=(
                None if guaranteed is None else guaranteed - max(singles.values())
            ),
            fixed_keys=[k for k in keys if pos[k] in fixed],
            newly_decisive=sum(
                before["direction"] == "unresolved" and o["direction"] != "unresolved"
                for o in outcomes
            ),
            explanations_separated=(
                sum(len(o["explanations"]) == 1 for o in outcomes)
                if explanation and len(before["explanations"]) > 1
                else None
            ),
            cost=sum(c.cost for c in checks),
            rows=sorted({i for j in columns for i in self.domain.unknowns[j].rows}),
            repeated_keys=[
                k for k in keys if pos[k] in fixed or sum(k in c.keys for c in checks) > 1
            ],
            before=before,
            threshold=threshold,
            outcomes=outcomes,
            guaranteed_gain=guaranteed,
            model=model or None,
            expected_gain=expected,
        )


def _probabilities(masses):
    if any(m < 0 or not isfinite(m) for m in masses):
        raise ValueError("Use nonnegative finite joint weights")
    scale = max(masses)
    if not scale:
        raise ValueError("No feasible case supports this assumption or answer")
    total = fsum(m / scale for m in masses)
    return tuple((m / scale) / total for m in masses)


@dataclass(frozen=True)
class SourceModel:
    """Independent retrieval and conditional correctness of a whole joint answer."""

    check: Check
    availability: float
    accuracy: float

    def __post_init__(self):
        if not (0 <= self.availability <= 1 and 0 <= self.accuracy <= 1):
            raise ValueError("Use probabilities in [0, 1] for retrieval and correctness")


@dataclass(frozen=True)
class InformationPlan:
    """Hypothetical source answers affect conditional risk, never adopted facts."""

    target: str
    assumptions: str
    model: str
    unknowns: tuple[Unknown, ...]
    cases: tuple[Case, ...]
    masses: tuple[float, ...]
    attempts: tuple[tuple[SourceModel, tuple[Value, ...] | None], ...] = ()

    @property
    def estimate(self):
        return fsum(p * float(c.value) for p, c in zip(self.masses, self.cases, strict=True))

    @property
    def risk(self):
        mu = self.estimate
        return fsum(
            p * (float(c.value) - mu) ** 2 for p, c in zip(self.masses, self.cases, strict=True)
        )

    def _answers(self, source):
        if any(s.check.name == source.check.name for s, _ in self.attempts):
            raise ValueError("A source reply cannot be counted twice")
        positions = {u.key: i for i, u in enumerate(self.unknowns)}
        keys = source.check.keys
        if set(keys) - positions.keys():
            raise ValueError("Resolve original fact keys before comparing checks")
        columns = [positions[k] for k in keys]
        levels = [self.unknowns[j].options for j in columns]
        n = prod(map(len, levels))
        if n == 1 and source.accuracy < 1 and source.availability:
            raise ValueError("An incorrect reply requires an alternative answer")
        wrong = (1 - source.accuracy) / (n - 1) if n > 1 else 0
        latent = [tuple(c.options[j] for j in columns) for c in self.cases]
        return levels, latent, wrong

    def assess(self, source: SourceModel):
        """Expected reduction in squared loss, including paid retrieval failures."""
        levels, latent, wrong = self._answers(source)
        before = self.estimate
        groups = defaultdict(list)
        for key, p, case in zip(latent, self.masses, self.cases, strict=True):
            if p:
                groups[key].append((p, float(case.value)))
        mass = {k: fsum(p for p, _ in g) for k, g in groups.items()}
        moment = {k: fsum(p * (x - before) for p, x in g) for k, g in groups.items()}
        outcomes = []
        if source.availability:
            for answer in product(*levels):
                # An error may report an impossible joint truth. Keep all declared answers.
                right = mass.get(answer, 0.0)
                others = (
                    1 - right if right <= 0.5 else fsum(m for k, m in mass.items() if k != answer)
                )
                pr = source.accuracy * right + wrong * others
                if pr:
                    movement = (
                        (source.accuracy - wrong) * moment.get(answer, 0.0) / pr if others else 0.0
                    )
                    outcomes.append(
                        dict(
                            answer=dict(zip(source.check.keys, answer, strict=True)),
                            probability=pr * source.availability,
                            estimate=before + movement,
                        )
                    )
        if source.availability < 1:
            outcomes.append(dict(answer=None, probability=1 - source.availability, estimate=before))
        gain = fsum(o["probability"] * (o["estimate"] - before) ** 2 for o in outcomes)
        return dict(
            target=self.target,
            assumptions=self.assumptions,
            model=self.model,
            previous=[
                dict(
                    source=asdict(s),
                    answer=None if a is None else dict(zip(s.check.keys, a, strict=True)),
                )
                for s, a in self.attempts
            ],
            source=asdict(source),
            estimate=before,
            risk=self.risk,
            outcomes=outcomes,
            expected_reduction=gain,
            per_cost=gain / source.check.cost if source.check.cost else None,
            references=method_references("value-of-information"),
        )

    def suppose(self, source: SourceModel, answer: Mapping[str, Value] | None):
        """Reweight a hypothetical plan, without modifying the verification record."""
        levels, latent, wrong = self._answers(source)
        values = None
        masses = self.masses
        if answer is None:
            if source.availability == 1:
                raise ValueError("Missing reply impossible under this retrieval model")
        else:
            if not source.availability or set(answer) != set(source.check.keys):
                raise ValueError("Supply a possible joint reply for exactly the checked keys")
            values = tuple(answer[k] for k in source.check.keys)
            for value, choices in zip(values, levels, strict=True):
                if not any(type(x) is type(value) and x == value for x in choices):
                    raise ValueError("Outside the declared alternatives for this source")
            masses = _probabilities(
                [
                    p * (source.accuracy if key == values else wrong)
                    for p, key in zip(self.masses, latent, strict=True)
                ]
            )
        return replace(self, masses=masses, attempts=(*self.attempts, (source, values)))
