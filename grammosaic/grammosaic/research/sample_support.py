"""Observed endpoints, source overlap and direct support for a frozen comparison."""

from research_methods.contrast_support import concentration, observed_sides, work_overlap

from .source_review import work_trace


def _origin(row, audit):
    if audit.outcome is None:
        return row["language_key"] or row["society_key"]
    if row["outcome"] is None:
        return None
    (record,) = row["original"]["materials"][audit.outcome]["records"]
    return record["id"]


def outcome_variation(rows, audit):
    """A repeated pairing contributes another row, not another outcome observation."""
    observations, values = set(), set()
    observed_rows = 0
    for row in rows:
        if (origin := _origin(row, audit)) is not None:
            observed_rows += 1
            observations.add(origin)
            values.add(row["outcome"])
    n = len(observations)
    return {
        "observed_rows": observed_rows,
        "observed": n,
        "different_values": len(values),
        "variation": "unknown"
        if n == 0
        else "single_observation"
        if n == 1
        else "constant_observed"
        if len(values) == 1
        else "observed_difference",
    }


def direct_support(rows, audit):
    support = observed_sides(
        [r["arm"] for r in rows], [_origin(r, audit) for r in rows], contrast=audit.contrast.codes
    )
    positions = support.pop("positions")
    return {**support, "comparable_rows": len(positions)}


def evidence_concentration(rows, audit, *, details):
    """Study the contrast and outcome together. Source counts include no inferred matches."""
    eligible, sources, origins = [], [], []
    partial = set()
    for row in rows:
        origin = _origin(row, audit)
        if origin is None:
            continue
        eligible.append(row)
        trace = work_trace(
            record
            for col in dict.fromkeys([audit.contrast.column_id, audit.outcome])
            if col
            for record in row["original"]["materials"][col]["records"]
        )
        if trace.status == "partial":
            partial.add(origin)
        sources.append(trace.keys)
        origins.append(origin)
    result = work_overlap(sources, origins)
    result["partial_at_least_once"] = len(partial)
    records = result.pop("details")
    if details:
        records = [
            dict(
                work=dict(source=s, version=v, key=k),
                observations=d["observations"],
                members=[eligible[i]["id"] for i in d["rows"]],
            )
            for d in records
            for s, v, k in (d["work"],)
        ]
    return {
        "frame_rows": len(eligible),
        "row_concentration": {
            field: concentration(r[field] for r in eligible)
            for field in ("language_key", "family", "language_area", "society_area")
            if any(r.get(field) for r in eligible)
        },
        "works": result,
    }, records if details else []
