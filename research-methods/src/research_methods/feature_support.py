"""Track feature-specific and joint eligibility on one candidate frame."""

from collections.abc import Callable, Mapping

from .contributions import _allocated_rows, _positions
from .sampling import frame_records


def feature_partitions(
    rows, *, features: Mapping[str, Callable[[Mapping], str | None]], positions=None
):
    """Partition original row positions by explicit feature-specific exclusion rules.

    Each rule receives one record and returns None for eligibility or a nonempty
    reason for exclusion. Evaluate every rule even if another feature excludes
    this row. No value, weight, group support or observation identity is inferred.
    Pass a frame or the full output of allocate_contributions. Restrictions
    apply before rule evaluation and preserve original zero-based positions.
    """
    if (
        not isinstance(features, Mapping)
        or not features
        or any(
            not isinstance(name, str) or not name.strip() or not callable(rule)
            for name, rule in features.items()
        )
    ):
        raise ValueError("Supply named feature exclusion rules")
    if isinstance(rows, Mapping):
        records, scope = _allocated_rows(rows, positions)
        selected = scope["selected_rows"]
    else:
        records = frame_records(rows)
        selected = _positions(positions, range(len(records)))

    common, exclusions = [], []
    partitions = {name: dict(eligible=[], outside_common=[]) for name in features}
    for i in selected:
        reasons = {}
        for name, rule in features.items():
            reason = rule(records[i])
            if reason is None:
                partitions[name]["eligible"].append(i)
            elif isinstance(reason, str) and reason.strip():
                reasons[name] = reason
            else:
                raise ValueError(f"Expected None or a nonempty reason for {name!r} at row {i}")
        if reasons:
            exclusions.append(dict(row=i, reasons=reasons))
            for name in features:
                if name not in reasons:
                    partitions[name]["outside_common"].append(i)
        else:
            common.append(i)
    return dict(selected_rows=selected, common=common, features=partitions, exclusions=exclusions)
