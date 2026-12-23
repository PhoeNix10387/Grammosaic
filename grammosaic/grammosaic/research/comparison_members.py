"""Identify the units behind a checked rate or contrast without relying on chart order."""

import json
from decimal import Decimal, InvalidOperation
from math import isclose, isfinite
from typing import Literal

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model


class UnitReading(Model):
    index: int
    value: str
    weight: str
    assignment: str | None = None
    group: Literal["focal", "reference", "other"]


class UnitChange(Model):
    keys: list[str]
    changes: list[Literal["joined", "left", "value", "weight", "group", "assignment"]]
    before: UnitReading | None = None
    after: UnitReading | None = None


class ChangeParts(Model):
    removed: float
    added: float
    observations_first: float
    weights_second: float
    weights_first: float
    observations_second: float
    interaction: float


class ContributionChange(Model):
    unit: str
    target: str
    keys: list[str]
    shared: int
    before_table: tuple[str, str]
    after_table: tuple[str, str]
    changes: list[UnitChange]
    delta: float
    parts: ChangeParts | None = None
    limitation: str | None = None


def checked_units(comparison, columns, rows):
    """Check one explicitly bound member table at save or on detail read.

    Unspecified identities stay unspecified. An identifier is never a row ordinal.
    """
    source = comparison.member_source
    if (source.focal is not None) != (comparison.kind != "proportion") or (
        source.reference is not None
    ) != (comparison.kind == "group_contrast"):
        raise InvalidInputError(
            "Supply a focal condition for a baseline shift, both conditions for a group "
            "contrast, and no conditions for a single rate."
        )
    if bool(source.weight_column) != bool(comparison.weighting):
        raise InvalidInputError("Only a weighted comparison takes a member weight column.")
    needed = set(source.keys) | {
        term.column for term in (source.event, source.focal, source.reference) if term
    }
    needed.update(condition.column for condition in source.where)
    needed.update(c for c in (source.assignment_column, source.weight_column) if c)
    missing = needed.difference(columns)
    if missing or len(source.keys) != len(set(source.keys)):
        raise InvalidInputError(
            f"Member keys must be distinct. Missing fields: {sorted(missing)}. "
            f"Columns of {source.artifact_name}: {list(columns)}."
        )

    filters = [(columns[t.column], t.value) for t in source.where]
    units = {}
    for index, row in rows.items():
        if len(row) != len(columns):
            raise InvalidInputError(f"Member row {index} is not rectangular.")
        if any(row[column] != value for column, value in filters):
            continue
        focal = source.focal is None or row[columns[source.focal.column]] == source.focal.value
        reference = source.reference is not None and (
            row[columns[source.reference.column]] == source.reference.value
        )
        # A selected two-group contrast can share a file with other populations.
        # A baseline shift instead keeps every eligible row in the overall rate.
        if source.reference:
            if focal and reference:
                raise InvalidInputError(f"Member row {index} belongs to both comparison groups.")
            if not focal and not reference:
                continue
        key = tuple(row[columns[k]] for k in source.keys)
        if key in units or any(not k.strip() for k in key):
            raise InvalidInputError(
                f"Member row {index} needs a distinct, stable, nonempty unit key. "
                "For a pair use both identifiers."
            )
        assignment = row[columns[source.assignment_column]] if source.assignment_column else None
        value = row[columns[source.event.column]]
        if not value.strip() or (assignment is not None and not assignment.strip()):
            raise InvalidInputError(f"Missing event or assignment in member row {index}.")
        weight = row[columns[source.weight_column]] if source.weight_column else "1"
        try:
            amount = Decimal(weight)
            if (
                not amount.is_finite()
                or amount < 0
                or not isfinite(float(amount))
                or (amount and float(amount) == 0)
            ):
                raise ValueError
        except (InvalidOperation, ValueError, OverflowError) as error:
            raise InvalidInputError(
                f"Expected a finite nonnegative weight at row {index}."
            ) from error
        units[key] = UnitReading(
            index=index,
            value=value,
            weight=weight,
            assignment=assignment,
            group="focal" if focal else "reference" if reference else "other",
        )

    for side in ("focal", "reference"):
        group = getattr(comparison, side)
        if group is None:
            continue
        members = [
            u
            for u in units.values()
            if u.group == side or (comparison.kind == "baseline_shift" and side == "reference")
        ]
        for role in ("numerator", "denominator"):
            selected = [
                u for u in members if role == "denominator" or u.value == source.event.value
            ]
            if source.weight_column:
                total = sum((Decimal(u.weight) for u in selected), Decimal(0))
                stated = getattr(group, role + "_weight")
                # Decimal source values may have been summed in floating point in the script.
                matches = isclose(total, stated, rel_tol=1e-12, abs_tol=0)
            else:
                total = len(selected)
                stated = getattr(group, role + "_count")
                matches = total == stated
            if not matches:
                raise InvalidInputError(
                    f"{source.artifact_name} gives {total} for {side} {role}, saved total {stated}."
                )
    return units


def _scenario(comparison, units):
    for key, row in units.items():
        values = {"value": row.value, "weight": float(row.weight), "assignment_key": row.assignment}
        yield {**values, "unit_key": json.dumps(["group", *key]), "group": row.group}
        if comparison.kind == "baseline_shift":
            # The overall reference contains the entire population, including focal units.
            # These are two terms in one descriptive contrast, never independent observations.
            yield {**values, "unit_key": json.dumps(["overall", *key]), "group": "reference"}


def _changes(before, after):
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if not a or not b:
            labels = ["joined" if b else "left"]
        else:
            labels = [
                field
                for field in ("value", "group", "assignment")
                if getattr(a, field) != getattr(b, field)
            ]
            if Decimal(a.weight) != Decimal(b.weight):
                labels.append("weight")
        if labels:
            yield UnitChange(keys=list(key), changes=labels, before=a, after=b)


def contribution_change(before, after, load):
    """Only align explicitly equivalent targets and verified original rows."""
    from research_methods import compare_sensitivity

    first, last = before.member_source, after.member_source
    if first.definition() != last.definition() or before.kind != after.kind:
        raise InvalidInputError("The estimand or observational unit has changed.")
    a, b = (checked_units(item, *load(item.member_source)) for item in (before, after))
    comparison = compare_sensitivity(
        list(_scenario(before, a)),
        {"after": list(_scenario(after, b))},
        target_key=first.target,
        statistic="proportion",
        category=first.event.value,
        contrast=("reference", "focal") if before.reference else None,
    )
    result = comparison["alternatives"]["after"]
    for item, computed in ((before, comparison["baseline"]), (after, result)):
        estimate = item.difference if item.reference else item.focal.rate
        if computed["estimate"] is None or not isclose(
            computed["estimate"], estimate, rel_tol=1e-12, abs_tol=1e-14
        ):
            raise InvalidInputError("The member rows do not reproduce the saved estimate.")
    d = result["decomposition"]
    x, w = d["values_and_groups_then_weights"], d["weights_then_values_and_groups"]
    parts = None
    if d["status"] == "estimated":
        parts = ChangeParts(
            removed=d["remove_baseline_only_delta"],
            added=d["add_alternative_only_delta"],
            observations_first=x["first_delta"],
            weights_second=x["second_delta"],
            weights_first=w["first_delta"],
            observations_second=w["second_delta"],
            interaction=d["interaction_delta"],
        )
    return ContributionChange(
        unit=first.unit,
        target=first.target,
        keys=first.keys,
        before_table=(first.run_id, first.artifact_name),
        after_table=(last.run_id, last.artifact_name),
        shared=len(a.keys() & b.keys()),
        changes=list(_changes(a, b)),
        delta=result["delta"],
        parts=parts,
        limitation=None
        if parts
        else (
            "两版没有相同成员，只能比较两版结果。"
            if not a.keys() & b.keys()
            else "共同成员不足以在两种替换顺序下复算全部比较组，不能分开归因。"
        ),
    )
