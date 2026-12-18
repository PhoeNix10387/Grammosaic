"""Prediction tasks defined by who is held out and what may remain in training."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from itertools import chain
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Holdout(BaseModel):
    """Split on whole blocks, restricting shared axes or requiring seen groups.

    The first blocked field defines the test units. Other blocked axes purge
    associated training records. Within fields require comparable *training*
    observations for each tested group. Multiple within fields form a joint cell.
    """

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    blocks: list[str] = Field(default_factory=list)
    within: list[str] = Field(default_factory=list)
    folds: int | None = Field(
        default=None, ge=2, description="Omit for one fold per primary block."
    )

    @model_validator(mode="after")
    def check_axes(self) -> Self:
        fields = self.blocks + self.within
        if any(not f.strip() for f in fields) or len(set(fields)) != len(fields):
            raise ValueError("Use different variables for blocking and shared support.")
        return self


@dataclass(frozen=True)
class Partition:
    test: tuple[int, ...]
    train: tuple[int, ...]
    purged: tuple[int, ...]
    shared: dict[str, tuple[int, ...]]


@dataclass(frozen=True)
class Splits:
    design: Holdout
    partitions: tuple[Partition, ...]
    ineligible: dict[int, str]


def _present(value):
    return value is not None and value != ""


def _identity(value):
    if (
        not isinstance(value, (int, float, str, bool))
        or isinstance(value, float)
        and value != value
    ):
        raise ValueError("Use a stable scalar identity for each grouping variable.")
    return type(value).__name__, value


def split_records(
    records: Sequence[Mapping],
    *,
    unit: str,
    target: str,
    design: Holdout,
    audit: Sequence[str] = (),
    seed: int = 0,
) -> Splits:
    """Partition distinct observation units without using outcome values.

    Return original zero-based positions. Known yet ineligible units are
    accounted for separately. Missing grouping keys never act as a group.
    """
    identifiers = set()
    axes = tuple(dict.fromkeys(chain(design.blocks, design.within, audit)))
    if target in axes or unit == target:
        raise ValueError("Do not partition on the target itself.")
    unavailable = {}
    valid = []
    values = {k: {} for k in axes}
    for i, r in enumerate(records):
        if not _present(r.get(unit)) or (identity := _identity(r[unit])) in identifiers:
            raise ValueError("Supply one row per original target unit with a unique identity.")
        identifiers.add(identity)
        if target not in r:
            raise ValueError(f"Missing target column {target}")
        if not _present(r.get(target)):
            unavailable[i] = "target_unobserved"
            continue
        missing = []
        for field in axes:
            if field not in r:
                raise ValueError(f"Missing grouping column {field}")
            if _present(r[field]):
                values[field][i] = _identity(r[field])
            elif field in design.blocks or field in design.within:
                missing.append(field)
        if missing:
            unavailable[i] = "unresolved_group:" + ",".join(missing)
            continue
        valid.append(i)

    strata = defaultdict(lambda: defaultdict(list))
    for i in valid:
        cell = tuple(values[k][i] for k in design.within)
        block = values[design.blocks[0]][i] if design.blocks else _identity(records[i][unit])
        # A primary block must never be assigned to two folds, even if its
        # members span several within-group strata.
        strata[() if design.blocks else cell][block].append(i)
    scheduled = defaultdict(list)
    for members in strata.values():

        def order(block):
            return sha256(repr((seed, block)).encode()).digest()

        for rank, block in enumerate(sorted(members, key=order)):
            scheduled[rank % (design.folds or len(members))].extend(members[block])
    partitions = []
    for indices in scheduled.values():
        test = set(indices)
        if not test:
            continue
        excluded = {k: {values[k][i] for i in test} for k in design.blocks}
        train = []
        purged = []
        for i in valid:
            if i not in test:
                if any(values[k][i] in levels for k, levels in excluded.items()):
                    purged.append(i)
                else:
                    train.append(i)
        if design.within:
            seen = {tuple(values[k][i] for k in design.within) for i in train}
            for i in tuple(test):
                if tuple(values[k][i] for k in design.within) not in seen:
                    unavailable[i] = "no_training_peer"
                    test.remove(i)
        if not test:
            continue
        shared = {}
        for key in axes:
            seen = {values[key][i] for i in train if i in values[key]}
            shared[key] = tuple(i for i in sorted(test) if values[key].get(i) in seen)
        partitions.append(Partition(tuple(sorted(test)), tuple(train), tuple(purged), shared))
    return Splits(design, tuple(partitions), unavailable)
