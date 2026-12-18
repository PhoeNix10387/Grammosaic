"""Define a masked task, release fold-local inputs, then score the sealed predictions.

The host supplies process isolation. Tests can use these public functions directly.
One row represents an original target observation, before any expansion of weights.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from math import isclose, isfinite
from random import Random
from statistics import fmean, median
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .auxiliary_support import Auxiliary, eligible_auxiliaries, training_similarity
from .holdouts import Holdout, Partition
from .method_references import method_references


def _scalar_key(v):
    if (
        not isinstance(v, (bool, int, str, float))
        or v == ""
        or isinstance(v, float)
        and not isfinite(v)
    ):
        raise ValueError("A category must be a finite, nonempty scalar.")
    return type(v).__name__, v


class PredictionCandidate(Auxiliary):
    name: str = Field(min_length=1, description="An exact column in the input file.")


class PredictionStudy(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    target: str
    unit: str
    kind: Literal["numeric", "categorical", "ordinal"]
    levels: list[str | int | float | bool] = Field(default_factory=list)
    auxiliaries: list[PredictionCandidate]
    designs: list[Holdout] = Field(min_length=1)
    audit: list[str] = Field(default_factory=list)
    strategy: Literal["fixed", "training_selection"]
    origin: Literal["declared_in_advance", "exploratory", "unknown"] = "unknown"
    seed: int = 0

    @model_validator(mode="after")
    def valid(self) -> Self:
        if not self.unit or not self.target or self.target == self.unit:
            raise ValueError("Supply distinct unit and outcome columns.")
        if (
            self.kind == "numeric"
            and self.levels
            or self.kind != "numeric"
            and (
                len(self.levels) < 2
                or len({_scalar_key(v) for v in self.levels}) != len(self.levels)
            )
        ):
            raise ValueError(
                "Declare distinct codebook levels only for categorical or ordinal targets."
            )
        if len({d.name for d in self.designs}) != len(self.designs):
            raise ValueError("Name each comparison design once.")
        candidates = {c.name for c in self.auxiliaries}
        if len(candidates) != len(self.auxiliaries):
            raise ValueError("Name each nominated measurement once.")
        if self.unit in candidates:
            raise ValueError("The original identifier is reserved for matching.")
        axes = set(self.audit)
        for design in self.designs:
            axes.update(design.blocks + design.within)
        links = {k for design in self.designs for k in design.purge_links}
        if links & (axes | candidates | {self.target, self.unit}):
            raise ValueError(
                "Holdout link fields are host-only. Keep them separate from model inputs."
            )
        if axes & (self.available[1].keys() | {self.target}):
            raise ValueError(
                "Use grouping fields independent of the outcome and excluded nominations."
            )
        return self

    @property
    def references(self):
        return method_references(
            "blocked-validation",
            "prediction-leakage",
            *(["probability-score"] if self.kind != "numeric" else []),
            *(["ranked-probability"] if self.kind == "ordinal" else []),
            *(["nested-selection"] if self.strategy == "training_selection" else []),
        )

    @property
    def available(self):
        return eligible_auxiliaries({c.name: c for c in self.auxiliaries}, self.target)

    def value(self, v):
        if self.kind == "numeric":
            if isinstance(v, bool) or not isfinite(float(v)):
                raise ValueError("Use finite numeric outcomes.")
            return float(v)
        if _scalar_key(v) not in {_scalar_key(k) for k in self.levels}:
            raise ValueError("An outcome is outside the declared codebook.")
        return v

    def prepare(self, records):
        """Retain identifiers in the host. Convert only declared numerical variables."""
        allowed, _ = self.available
        frame = []
        for r in records:
            data = {k: v if v != "" else None for k, v in r.items()}
            if data[self.target] is not None:
                data[self.target] = self.value(data[self.target])
            for k, kind in allowed.items():
                if data[k] is None:
                    continue
                if kind == "numeric":
                    if isinstance(data[k], bool) or not isfinite(float(data[k])):
                        raise ValueError(f"Use finite measurements in {k}.")
                    data[k] = float(data[k])
                else:
                    _scalar_key(data[k])
            frame.append(data)
        return frame


def _selection(info, selected):
    keys = list(selected)
    if isinstance(selected, str) or len(set(keys)) != len(keys) or set(keys) - info.keys():
        raise ValueError("Return distinct keys drawn from the released auxiliary list.")
    return keys


def release(study: PredictionStudy, records, partition: Partition, *, seed: int, selected=None):
    """A fit receives labelled training rows only. A forecast receives just chosen inputs.

    Positions stay with the caller and must never be passed to the worker.
    """
    eligible, _ = study.available
    groups = {c.name: c.group for c in study.auxiliaries}
    fitting = selected is None
    x = list(eligible) if fitting else _selection(eligible, selected)
    if not fitting and study.strategy == "fixed" and set(x) != set(eligible):
        raise ValueError(
            "In fixed mode declare the full usable set. Select inside training_selection."
        )
    indices = list(partition.train if fitting else partition.test)
    Random(seed).shuffle(indices)
    rows = []
    aliases = {k: {} for k in study.audit}
    for i in indices:
        original = records[i]
        row = {"x": {k: original[k] for k in x}, "id": str(len(rows))}
        if fitting:
            row["y"] = original[study.target]
            row["groups"] = {
                k: table.setdefault(_scalar_key(original[k]), str(len(table)))
                if original[k] is not None
                else None
                for k, table in aliases.items()
            }
        rows.append(row)
    return tuple(indices), dict(
        phase="fit" if fitting else "predict",
        rows=rows,
        seed=seed,
        task=dict(
            kind=study.kind,
            levels=study.levels.copy(),
            strategy=study.strategy,
            candidates={k: dict(kind=eligible[k], group=groups[k]) for k in x},
        ),
    )


def fold_audit(study, records, partition):
    """Outcome-based warnings are strictly training-only."""
    usable, _ = study.available
    return training_similarity(
        [records[i] for i in partition.train],
        target=study.target,
        kind="numeric" if study.kind == "numeric" else "categorical",
        kinds=usable,
    )


def _prediction(task, raw):
    if task.kind == "numeric":
        return task.value(raw)
    if not isinstance(raw, (list, tuple)) or len(raw) != len(task.levels):
        raise ValueError("Give probabilities in the original declared level order.")
    if not all(type(p) in (float, int) and 0 <= p <= 1 for p in raw) or not isclose(
        sum(raw), 1.0, abs_tol=1e-7
    ):
        raise ValueError("Category probabilities must be nonnegative and sum to one.")
    return list(raw)


def loss(study, y, forecast):
    """Absolute error, multicategory quadratic score or unscaled ranked probability score."""
    if study.kind == "numeric":
        result = abs(y - forecast)
        if not isfinite(result):
            raise ValueError("The error cannot be represented at this scale.")
        return result
    errors = [
        p - int(_scalar_key(y) == _scalar_key(level))
        for level, p in zip(study.levels, forecast, strict=True)
    ]
    if study.kind == "ordinal":
        from itertools import accumulate

        errors = list(accumulate(errors[:-1]))
    return sum(d * d for d in errors)


def naive(study: PredictionStudy, training):
    if not training:
        return None
    if study.kind == "numeric":
        return median(training)
    counts = Counter(map(_scalar_key, training))
    return [counts[_scalar_key(v)] / len(training) for v in study.levels]


def score_cases(
    study: PredictionStudy,
    records,
    partition: Partition,
    order: Sequence[int],
    responses: Mapping,
    *,
    failure=None,
):
    """Resolve once against original positions, including abstentions and unsupported folds."""
    if len(order) != len(partition.test) or set(order) != set(partition.test):
        raise ValueError("Forecast order must match the full released test partition.")
    if not isinstance(responses, Mapping) or set(responses) - set(map(str, range(len(order)))):
        raise ValueError("Key predictions by the released local ids.")
    baseline = naive(study, [records[i][study.target] for i in partition.train])
    scored = []
    for n, i in enumerate(order):
        y = records[i][study.target]
        supplied = responses.get(str(n))
        reason = failure
        if baseline is None:
            reason = "no_training_target"
        elif not reason and supplied is None:
            reason = "abstained" if str(n) in responses else "no_prediction"
        if isinstance(supplied, dict) and "reason" in supplied:
            reason = reason or str(supplied["reason"]) or "abstained"
        forecast = None
        if not reason:
            try:
                forecast = _prediction(study, supplied)
            except (ValueError, TypeError, OverflowError) as e:
                reason = str(e)
        scored.append(
            dict(
                position=i,
                unit_id=records[i][study.unit],
                observed=y,
                predicted=forecast,
                reason=reason,
                baseline=baseline,
                loss=loss(study, y, forecast) if forecast is not None else None,
                baseline_loss=loss(study, y, baseline) if baseline is not None else None,
            )
        )
    return scored


def summarize(study: PredictionStudy, cases):
    paired = [c for c in cases if c["loss"] is not None and c["baseline_loss"] is not None]
    control = [c["baseline_loss"] for c in cases if c["baseline_loss"] is not None]
    return dict(
        metric={
            "ordinal": "ranked_probability_score",
            "numeric": "mae",
            "categorical": "multiclass_brier",
        }[study.kind],
        test=len(cases),
        supported=len(paired),
        baseline_supported=len(control),
        baseline_all=fmean(control) if control else None,
        baseline_paired=fmean(c["baseline_loss"] for c in paired) if paired else None,
        loss_paired=fmean(c["loss"] for c in paired) if paired else None,
        improvement=fmean(c["baseline_loss"] - c["loss"] for c in paired) if paired else None,
        reasons=dict(Counter(c["reason"] for c in cases if c["reason"])),
    )
