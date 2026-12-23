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


def direct_support(rows, audit):
    support = observed_sides(
        [r["arm"] for r in rows], [_origin(r, audit) for r in rows], contrast=audit.contrast.codes
    )
    positions = support.pop("positions")
    return {**support, "comparable_rows": len(positions)}


def evidence_concentration(rows, audit, *, details):
    """Study the contrast and outcome together. Source counts include no inferred matches."""
    eligible = [r for r in rows if _origin(r, audit) is not None]
    sources = []
    origins = []
    partial = set()
    for row in eligible:
        trace = work_trace(
            record
            for col in dict.fromkeys([audit.contrast.column_id, audit.outcome])
            if col
            for record in row["original"]["materials"][col]["records"]
        )
        if trace.status == "partial":
            partial.add(_origin(row, audit))
        sources.append(trace.keys)
        origins.append(_origin(row, audit))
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
