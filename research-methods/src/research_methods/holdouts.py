"""Prediction tasks defined by who is held out and what may remain in training."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from itertools import chain
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .measurement_values import _identifier, _native, _present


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
    purge_links: list[str] = Field(
        default_factory=list,
        description=(
            "Host-only fields containing lists of shared identifiers, e.g. original sources. "
            "Purge training units sharing any listed ID with test units. "
            "Empty lists are unresolved."
        ),
    )
    folds: int | None = Field(
        default=None,
        ge=2,
        description="Omit for one fold per primary block, or one record per cell without blocks.",
    )

    @model_validator(mode="after")
    def check_axes(self) -> Self:
        fields = self.blocks + self.within + self.purge_links
        if any(not f.strip() for f in fields) or len(set(fields)) != len(fields):
            raise ValueError("Use different variables for blocking and shared support.")
        return self


@dataclass(frozen=True)
class Partition:
    test: tuple[int, ...]
    train: tuple[int, ...]
    purged: tuple[int, ...]
    shared: dict[str, tuple[int, ...]]
    # Purging is based on the original holdout. These withheld records can
    # explain removals even though they never reach the prediction worker.
    no_training_peer: tuple[int, ...] = ()
    label: str | float | int | bool | None = None

    def positions(self, size):
        """All positions in a disjoint fold, before resolving them against the unit axis."""
        seen = set()
        for i in chain(self.test, self.train, self.purged, self.no_training_peer):
            if type(_native(i)) is not int or not 0 <= i < size:
                raise ValueError("Partition positions must be valid zero-based row indices.")
            if i in seen:
                raise ValueError("Training, test and withheld units must be distinct and disjoint.")
            seen.add(i)
        return seen

    def check(self, records, *, unit):
        """Check external partitions before releasing labels or resolving local ids."""
        positions = self.positions(len(records))
        if len({_identifier(records[i][unit]) for i in positions}) != len(positions):
            raise ValueError("Training, test and withheld units must be distinct and disjoint.")


@dataclass(frozen=True)
class Splits:
    design: Holdout
    partitions: tuple[Partition, ...]
    ineligible: dict[int, str]
    # Preserve row identity without retaining targets or candidate predictors.
    unit_keys: tuple
    # No test member had a peer. Keep the original exclusions off the worker queue.
    skipped: tuple[Partition, ...] = ()


def _links(value):
    """A list of related endpoints is an overlap set, never a single group label."""
    if isinstance(value, str) and value.strip():
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError("Use a list of link IDs, encoded as a JSON array in CSV") from exc
    if not _present(value):
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError("Use a list of link IDs, encoded as a JSON array in CSV")
    if not value or not all(map(_present, value)):
        return None
    return frozenset(_identifier(x) for x in value)


def link_membership(row, fields):
    """Separate key namespaces. An unresolved key list does not certify disjointness."""
    keys, missing = set(), []
    for field in fields:
        if field not in row:
            raise ValueError(f"Missing link column {field}")
        if endpoints := _links(row[field]):
            keys.update((field, endpoint) for endpoint in endpoints)
        else:
            missing.append(field)
    return frozenset(keys), missing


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

    Return original zero-based positions and their unit keys. Known yet ineligible units are
    accounted for separately. Missing grouping keys never act as a group.
    """
    identifiers = set()
    linked = {}
    axes = tuple(dict.fromkeys(chain(design.blocks, design.within, audit)))
    if target in axes or unit == target:
        raise ValueError("Do not partition on the target itself.")
    if set(design.purge_links).intersection([target, unit, *audit]):
        raise ValueError("Keep link fields separate from the target, unit and audit fields.")
    unavailable = {}
    valid = []
    values = {k: {} for k in axes}
    for i, r in enumerate(records):
        if not _present(r.get(unit)) or (identity := _identifier(r[unit])) in identifiers:
            raise ValueError("Supply one row per original target unit with a unique identity.")
        identifiers.add(identity)
        if target not in r:
            raise ValueError(f"Missing target column {target}")
        if not _present(r.get(target)):
            unavailable[i] = "target_unobserved"
            continue
        _identifier(r[target])  # Non-finite or nullable sentinels cannot supply a label.
        missing = []
        for field in axes:
            if field not in r:
                raise ValueError(f"Missing grouping column {field}")
            if _present(r[field]):
                values[field][i] = _identifier(r[field])
            elif field in design.blocks or field in design.within:
                missing.append(field)
        linked[i], unknown = link_membership(r, design.purge_links)
        missing.extend(unknown)
        if missing:
            unavailable[i] = "unresolved_group:" + ",".join(missing)
            continue
        valid.append(i)

    strata = defaultdict(lambda: defaultdict(list))
    for i in valid:
        cell = tuple(values[k][i] for k in design.within)
        block = values[design.blocks[0]][i] if design.blocks else _identifier(records[i][unit])
        # A primary block must never be assigned to two folds, even if its
        # members span several within-group strata.
        strata[() if design.blocks else cell][block].append(i)
    scheduled = defaultdict(list)
    for members in strata.values():

        def order(block):
            return sha256(repr((seed, block)).encode()).digest()

        for rank, block in enumerate(sorted(members, key=order)):
            scheduled[rank % (design.folds or len(members))].extend(members[block])
    partitions, skipped = [], []
    for rank, indices in enumerate(scheduled.values(), 1):
        test = set(indices)
        if not test:
            continue
        excluded = {k: {values[k][i] for i in test} for k in design.blocks}
        held_links = set().union(*(linked[i] for i in test))
        train = []
        purged = []
        for i in valid:
            if i not in test:
                if not linked[i].isdisjoint(held_links) or any(
                    values[k][i] in levels for k, levels in excluded.items()
                ):
                    purged.append(i)
                else:
                    train.append(i)
        if design.within:
            seen = {tuple(values[k][i] for k in design.within) for i in train}
            for i in tuple(test):
                if tuple(values[k][i] for k in design.within) not in seen:
                    unavailable[i] = "no_training_peer"
                    test.remove(i)
        shared = {}
        for key in axes:
            seen = {values[key][i] for i in train if i in values[key]}
            shared[key] = tuple(i for i in sorted(test) if values[key].get(i) in seen)
        destination = partitions if test else skipped
        destination.append(
            Partition(
                tuple(sorted(test)),
                tuple(train),
                tuple(purged),
                shared,
                no_training_peer=tuple(sorted(set(indices) - test)),
                label=(
                    _native(records[indices[0]][design.blocks[0]])
                    if design.blocks and design.folds is None
                    else rank
                ),
            )
        )
    return Splits(
        design.model_copy(deep=True),
        tuple(partitions),
        unavailable,
        tuple(_native(r[unit]) for r in records),
        tuple(skipped),
    )
