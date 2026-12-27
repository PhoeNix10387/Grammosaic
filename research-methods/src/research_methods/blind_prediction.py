"""Define a masked task, release fold-local inputs, then score the sealed predictions.

The host supplies process isolation. Tests can use these public functions directly.
One row represents an original target observation, before any expansion of weights.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from hashlib import blake2b
from math import isclose, isfinite
from secrets import token_bytes
from statistics import fmean, median
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .auxiliary_support import Auxiliary, eligible_auxiliaries, training_similarity
from .holdouts import Holdout, Partition
from .measurement_values import _identifier, _native, _present
from .method_references import method_references
from .recovery import RecoveryTarget

_PROCESS_ORDER_KEY = token_bytes(32)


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
    recovery: list[RecoveryTarget] = Field(
        default_factory=list,
        description=(
            "Host-only comparisons to restore on the known records, replacing only the masked "
            "part. One result per mask and target."
        ),
    )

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
                or len({_identifier(v) for v in self.levels}) != len(self.levels)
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
        if len({r.name for r in self.recovery}) != len(self.recovery):
            raise ValueError("Name each recovery target once.")
        for target in self.recovery:
            target.check(self)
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
            *(["simulation-performance"] if self.recovery else []),
            *(["observation-weighting"] if any(r.weight_by for r in self.recovery) else []),
            "prediction-leakage",
            *(["probability-score"] if self.kind != "numeric" else []),
            *(["ranked-probability"] if self.kind == "ordinal" else []),
            *(["nested-selection"] if self.strategy == "training_selection" else []),
        )

    @property
    def available(self):
        return eligible_auxiliaries({c.name: c for c in self.auxiliaries}, self.target)

    def value(self, v):
        v = _native(v)
        if not _present(v):
            raise ValueError("Use a known outcome.")
        if self.kind == "numeric":
            if isinstance(v, bool) or not isfinite(float(v)):
                raise ValueError("Use finite numeric outcomes.")
            return float(v)
        if _identifier(v) not in {_identifier(k) for k in self.levels}:
            raise ValueError("An outcome is outside the declared codebook.")
        return v

    def prepare(self, records):
        """Retain identifiers in the host. Convert only declared numerical variables."""
        allowed, _ = self.available
        scoring = {field for target in self.recovery for field in target.fields}
        frame = []
        for r in records:
            if missing := scoring.difference(r):
                raise ValueError(
                    f"Missing recovery fields on the original input: {sorted(missing)}"
                )
            data = {k: _native(v) if _present(v) else None for k, v in r.items()}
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
                    _identifier(data[k])
            frame.append(data)
        return frame


def _selection(info, selected):
    keys = list(selected)
    if isinstance(selected, str) or len(set(keys)) != len(keys) or set(keys) - info.keys():
        raise ValueError("Return distinct keys drawn from the released auxiliary list.")
    return keys


def release(
    study: PredictionStudy,
    records,
    partition: Partition,
    *,
    seed: int,
    selected=None,
    order_key: bytes | None = None,
):
    """A fit receives labelled training rows only. A forecast receives just chosen inputs.

    The public seed controls the model only. Keep the returned positions and
    evaluator's order_key private. The default key lasts for this process.
    """
    partition.check(records, unit=study.unit)
    eligible, _ = study.available
    groups = {c.name: c.group for c in study.auxiliaries}
    fitting = selected is None
    x = list(eligible) if fitting else _selection(eligible, selected)
    if not fitting and study.strategy == "fixed" and set(x) != set(eligible):
        raise ValueError(
            "In fixed mode declare the full usable set. Select inside training_selection."
        )
    phase = "fit" if fitting else "predict"
    if order_key is None:
        order_key = _PROCESS_ORDER_KEY
    if not isinstance(order_key, bytes) or not 1 <= len(order_key) <= 64:
        raise ValueError("Use a private order_key of 1 to 64 bytes.")

    def rank(i):
        # Rank original units directly. Neither file order nor held-out outcomes
        # may influence an anonymous id, even when the file is sorted by target.
        identity = _identifier(records[i][study.unit])
        return blake2b(repr(identity).encode(), key=order_key, person=phase.encode()).digest()

    indices = sorted(partition.train if fitting else partition.test, key=rank)
    rows = []
    aliases = {k: {} for k in study.audit}
    for i in indices:
        original = records[i]
        row = {"x": {k: original[k] for k in x}, "id": str(len(rows))}
        if fitting:
            row["y"] = study.value(original[study.target])
            row["groups"] = {
                k: table.setdefault(_identifier(original[k]), str(len(table)))
                if original[k] is not None
                else None
                for k, table in aliases.items()
            }
        rows.append(row)
    return tuple(indices), dict(
        phase=phase,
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
    partition.check(records, unit=study.unit)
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
    raw = [_native(p) for p in raw]
    if not all(type(p) in (float, int) and 0 <= p <= 1 for p in raw) or not isclose(
        sum(raw), 1.0, abs_tol=1e-7
    ):
        raise ValueError("Category probabilities must be nonnegative and sum to one.")
    return raw


def loss(study, y, forecast):
    """Absolute error, multicategory quadratic score or unscaled ranked probability score."""
    if study.kind == "numeric":
        result = abs(y - forecast)
        if not isfinite(result):
            raise ValueError("The error cannot be represented at this scale.")
        return result
    errors = [
        p - int(_identifier(y) == _identifier(level))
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
    counts = Counter(map(_identifier, training))
    return [counts[_identifier(v)] / len(training) for v in study.levels]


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
    partition.check(records, unit=study.unit)
    if (
        len(order) != len(partition.test)
        or any(type(_native(i)) is not int for i in order)
        or set(order) != set(partition.test)
    ):
        raise ValueError("Forecast order must match the full released test partition.")
    if not isinstance(responses, Mapping) or set(responses) - set(map(str, range(len(order)))):
        raise ValueError("Key predictions by the released local ids.")
    baseline = naive(study, [study.value(records[i][study.target]) for i in partition.train])
    scored = []
    for n, i in enumerate(order):
        y = study.value(records[i][study.target])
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
