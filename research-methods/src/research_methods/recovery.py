"""Reconstruct a declared comparison after masking part of a recorded population.

This is an evaluation on the host. The prediction program sees neither the
unmasked target values, the scoring formula nor scoring-only group labels.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from math import fsum, isfinite
from statistics import mean, stdev
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .measurement_values import Scalar, _identifier, _present
from .method_references import method_references


class RecoveryTarget(BaseModel):
    """Fixed original-unit mean, share or comparison minus reference."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(min_length=1)
    event: list[Scalar] = Field(
        default_factory=list, description="Original event levels, empty for a numeric mean."
    )
    inapplicable: list[Scalar] = Field(
        default_factory=list, description="Original levels outside the event denominator."
    )
    group: str | None = None
    comparison: list[Scalar] = Field(default_factory=list)
    reference: list[Scalar] = Field(default_factory=list)
    weight_by: list[str] = Field(
        default_factory=list,
        description="Optional known fields for a response-weighted comparator.",
    )

    @model_validator(mode="after")
    def validate_levels(self) -> Self:
        if self.group is not None and not self.group.strip():
            raise ValueError("Identify the grouping field or leave it out.")
        if bool(self.group) != bool(self.comparison) or bool(self.group) != bool(self.reference):
            raise ValueError("Specify one grouping field and both sides or leave all three empty.")
        for levels in (self.event + self.inapplicable, self.comparison + self.reference):
            if len(levels) != len(set(map(_identifier, levels))):
                raise ValueError("Do not overlap or repeat the levels of a comparison.")
        if any(not v.strip() for v in self.weight_by) or len(set(self.weight_by)) != len(
            self.weight_by
        ):
            raise ValueError("Use distinct weighting fields.")
        return self

    @property
    def fields(self):
        return set(self.weight_by) | ({self.group} if self.group else set())

    def check(self, study):
        if self.fields.intersection({study.target, study.unit}):
            raise ValueError("Scoring groups cannot use the outcome or the original key.")
        levels = set(map(_identifier, study.levels))
        chosen = set(map(_identifier, self.event + self.inapplicable))
        if (not levels and chosen) or (levels and (not self.event or not chosen < levels)):
            raise ValueError("Specify the event and leave at least one applicable other category.")


def _value(cells, label):
    if not cells or any(r["denominator"] <= 0 for r in cells):
        return dict(status="empty_denominator", estimate=None, cells=cells)
    value = fsum(r["sign"] * r["numerator"] / r["denominator"] for r in cells)
    return dict(status="estimated", estimate=value, cells=cells, scale=label)


class RecoveryFrame:
    """Fixed truth on recorded units. Masked predictions replace only test positions."""

    def __init__(self, study, records, target):
        target.check(study)
        self.study = study
        self.target = target
        self.size = len(records)
        self.events = set(map(_identifier, target.event))
        self.omit = set(map(_identifier, target.inapplicable))
        self.scale = (
            "mean" if not study.levels else "expected_count_ratio" if self.omit else "share"
        )
        self.at = {"comparison": [], "reference": []} if target.group else {"all": []}
        self.original = {}
        self.keys = {}
        self.strata = {}
        excluded = Counter()
        names = {
            _identifier(code): side
            for side in ("comparison", "reference")
            for code in getattr(target, side)
        }
        seen = set()
        for i, row in enumerate(records):
            uid = _identifier(row[study.unit])
            if uid in seen:
                raise ValueError("Define recovery before expanding original units.")
            seen.add(uid)
            self.keys[i] = uid
            if not _present(row[study.target]):
                excluded["unrecorded"] += 1
                continue
            side = "all"
            if target.group:
                group = row[target.group]
                side = names.get(_identifier(group)) if _present(group) else None
                if not side:
                    excluded["outside_groups"] += 1
                    continue
            y = study.value(row[study.target])
            if study.levels:
                key = _identifier(y)
                self.original[i] = (int(key in self.events), int(key not in self.omit))
            else:
                self.original[i] = (y, 1)
            self.at[side].append(i)
            if target.weight_by:
                values = [row[k] for k in target.weight_by]
                self.strata[i] = (
                    tuple(map(_identifier, values)) if all(map(_present, values)) else None
                )
        self.excluded = dict(excluded)
        self.sizes = Counter(self.strata.values())
        self.event_positions = [
            j for j, x in enumerate(study.levels) if _identifier(x) in self.events
        ]
        self.applicable_positions = [
            j for j, x in enumerate(study.levels) if _identifier(x) not in self.omit
        ]
        self.truth = self._score({}, method="recorded")

    def _expected(self, forecast):
        from .blind_prediction import _prediction

        v = _prediction(self.study, forecast)
        if not self.study.levels:
            return v, 1
        return fsum(v[j] for j in self.event_positions), fsum(
            v[j] for j in self.applicable_positions
        )

    def _score(self, hidden, *, method):
        weights = {}
        if method == "weighted":
            visible = Counter(g for k, g in self.strata.items() if k not in hidden)
            if None in self.sizes or self.sizes.keys() - visible.keys():
                return dict(status="missing_weighting_support", estimate=None)
            weights = {g: n / visible[g] for g, n in self.sizes.items()}
        cells = []
        for side, positions in self.at.items():
            pairs = []
            gaps = 0
            for i in positions:
                if i not in hidden:
                    top, bottom = self.original[i]
                elif method in ("observed", "weighted"):
                    continue
                elif hidden[i].get(method) is None:
                    gaps += 1
                    continue
                else:
                    top, bottom = self._expected(hidden[i][method])
                w = weights[self.strata[i]] if weights else 1
                pairs.append((top * w, bottom * w))
            cells.append(
                dict(
                    side=side,
                    sign=-1 if side == "reference" else 1,
                    numerator=fsum(x for x, _ in pairs),
                    denominator=fsum(y for _, y in pairs),
                    units=len(positions),
                    contributed=len(pairs),
                    unsupported=gaps,
                )
            )
        if any(c["unsupported"] for c in cells):
            return dict(status="unsupported", estimate=None, cells=cells)
        return _value(cells, self.scale)

    def evaluate(self, cases):
        """Run one mask. Purged training neighbours remain observed in the estimand."""
        hidden = {}
        for case in cases:
            i = case["position"]
            if (
                type(i) is not int
                or i not in self.keys
                or i in hidden
                or self.keys[i] != _identifier(case["unit_id"])
            ):
                raise ValueError(
                    "Use each original test position and its actual key once per mask."
                )
            hidden[i] = case
        n = len(self.original.keys() & hidden.keys())
        names = ["observed", "baseline", "predicted"]
        if self.strata:
            names.append("weighted")
        results = {}
        for method in names:
            score = (
                self._score(hidden, method=method)
                if n
                else dict(status="no_held_out_target", estimate=None)
            )
            if self.truth["estimate"] is None:
                score = dict(status="truth_undefined", estimate=None)
            score["error"] = (
                score["estimate"] - self.truth["estimate"]
                if score["estimate"] is not None
                else None
            )
            results[method] = score
        return dict(
            originals=len(self.original),
            excluded=self.excluded,
            masked=n,
            masked_positions=sorted(self.original.keys() & hidden.keys()),
            truth=self.truth,
            methods=results,
        )


def _average(values, independent):
    return dict(
        n=len(values),
        mean=mean(values) if values else None,
        mcse=stdev(values) / len(values) ** 0.5 if independent and len(values) > 1 else None,
    )


def recovery_summary(trials, *, independent=False):
    """Average each attempt equally. Cross-validation folds are not independent repeats."""
    trials = list(trials)
    if not trials:
        return dict(attempts=0, methods={}, paired={})
    errors = defaultdict(list)
    states = defaultdict(Counter)
    paired = defaultdict(list)
    comparator = set(trials[0]["methods"])
    for trial in trials:
        if set(trial["methods"]) != comparator:
            raise ValueError("Retain all methods with a status on every scheduled attempt.")
        selected = trial["methods"]["predicted"]["error"]
        for name, result in trial["methods"].items():
            states[name][result["status"]] += 1
            e = result["error"]
            if e is None:
                continue
            if not isfinite(e):
                raise ValueError("Mark a non-finite estimate as a failed attempt.")
            errors[name].append(e)
            if name != "predicted" and selected is not None:
                paired[name].append(abs(selected) - abs(e))
    return dict(
        attempts=len(trials),
        independent_repetitions=independent,
        methods={
            m: dict(
                statuses=dict(states[m]),
                without_estimate=len(trials) - len(errors[m]),
                bias=_average(errors[m], independent),
                mae=_average(list(map(abs, errors[m])), independent),
            )
            for m in sorted(comparator)
        },
        paired={
            m: dict(
                absolute_error_change=_average(paired[m], independent),
                improved=sum(x < 0 for x in paired[m]),
                worse=sum(x > 0 for x in paired[m]),
            )
            for m in sorted(comparator - {"predicted"})
        },
        method_references=method_references("blocked-validation", "simulation-performance"),
    )
