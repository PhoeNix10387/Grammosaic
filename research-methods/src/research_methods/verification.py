"""Value of resolving shared unknowns under a declared finite possibility set."""

from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from math import fsum, isfinite
from typing import Literal

from .identification import RangeResult, Value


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
        if self.domain.method != "enumeration":
            raise ValueError("A worst-case guarantee needs a full enumeration")
        positions = {u.key: i for i, u in enumerate(self.domain.unknowns)}
        fixed = {}
        cases = [c for c in self.domain.cases if c.state != "excluded"]
        if not cases:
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
            cases = [c for c in cases if all(c.options[i] == v for i, v in additions.items())]
            if not cases:
                raise ValueError(
                    "Incompatible evidence. Revisit the assumptions before conditioning"
                )
            if trace:
                trace(cases)
        return positions, cases, fixed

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
            valid = [c.value for c in rows if c.state == "evaluated"]
            defined = len(valid) == len(rows)
            lo, hi = (min(valid), max(valid)) if defined else (None, None)
            direction = "unresolved"
            if defined:
                if lo > threshold:
                    direction = "above"
                elif hi < threshold:
                    direction = "below"
                elif lo == hi:
                    direction = "equal"
            return dict(
                cases=len(rows),
                undefined=len(rows) - len(valid),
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
