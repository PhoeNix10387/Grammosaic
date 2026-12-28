"""Read language-side membership from frozen endpoints and simultaneous society edits."""

from collections import defaultdict

from grammosaic.data.exploration.formation import language_level_counts, language_object_level
from grammosaic.data.observation_units import LANGUAGE
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.common_samples import formation_rows
from grammosaic.research.pairing_projection import scenario_pairs
from grammosaic.research.sample_diagnosis import _check_columns, _code
from grammosaic.research.sample_filters import AuditPosition


def _population(service, study, sample, codes):
    """Use the union of the anchor catalogue's enumerated columns, including gaps."""
    source = sample["matching"]["language_source"]
    endpoints = {}
    originals = {}
    for column, definition in sample["columns"].items():
        if definition["unit"] != LANGUAGE:
            continue
        rows = {
            r["object_key"]: r
            for r in formation_rows(service, study, sample, "enumerated_population", column)
        }
        expected = next(
            (
                s["count"]
                for s in sample["formation"]["stages"]
                if s["stage"] == "enumerated_population" and s["column_id"] == column
            ),
            None,
        )
        if len(rows) != expected:
            raise ConflictError("冻结的语言对象名录不完整，无法核对配对。")
        for key, row in rows.items():
            if key.partition(":")[0] != source:
                continue
            endpoints.setdefault(column, {})[key] = row
            if key not in originals or language_object_level(row):
                originals[key] = row
    if codes:
        if any(choice.column_id not in endpoints for choice in codes):
            raise InvalidInputError("请使用配对参照库中的语言列筛选对象。")
        _check_columns(AuditPosition(codes=codes), sample["columns"], endpoints)
    return originals, endpoints


def _links(rows):
    """Do not infer assignments from joint members or from unpaired candidate rows."""
    by_language = defaultdict(dict)
    for row in rows:
        if row["actual_correspondence"]:
            by_language[row["language_key"]][row["society_key"]] = (
                None if row["common_usable"] is True else row["exclusions"]
            )
    return by_language


def _side(links):
    return {
        "society_keys": sorted(links),
        "joint_society_keys": sorted(key for key, causes in links.items() if causes is None),
        "unavailable": {key: causes for key, causes in links.items() if causes is not None},
    }


def _members(originals, columns, before, after, query):
    term = (query.search or "").casefold().strip()
    for key, original in sorted(originals.items()):
        if query.language_keys and key not in query.language_keys:
            continue
        name = original["label"] or key
        if term and term not in key.casefold() and term not in name.casefold():
            continue
        values = {
            column: _code(rows[key]["records"]) if key in rows else None
            for column, rows in columns.items()
        }
        if any(values[c.column_id] not in c.codes for c in query.codes or ()):
            continue
        previous, current = before.get(key, {}), after.get(key, {})
        lost = previous.keys() - current.keys()
        gained = current.keys() - previous.keys()
        # Losing joint support can overlap either kind of assignment loss.
        groups = {"paired" if current else "unpaired"}
        if current:
            groups.add("joint" if None in current.values() else "paired_without_joint")
        if lost or gained:
            groups.add("changed")
        if lost:
            groups.add("lost_some" if current else "lost_last")
        if None in previous.values() and "joint" not in groups:
            groups.add("lost_joint")
        if query.language_group and query.language_group not in groups:
            continue
        yield {
            "language_key": key,
            "language_name": name,
            "language_object_level": language_object_level(original),
            "values": values,
            "exclusions": [
                exclusion
                for rows in columns.values()
                if key in rows
                for exclusion in rows[key]["exclusions"]
            ],
            "baseline": _side(previous),
            "selected": _side(current),
            "lost_society_keys": sorted(lost),
            "gained_society_keys": sorted(gained),
        }


def language_members(service, study, sample, query, changes):
    originals, columns = _population(service, study, sample, query.codes)
    # One candidate per society. A language can have many, or none. A retired
    # language need not have had an unpaired candidate in the original ledger.
    societies = [
        row
        for row in formation_rows(service, study, sample, "candidate_pairs")
        if row["society_key"] is not None
    ]
    expected = next(
        (
            s["society_count"]
            for s in sample["formation"]["stages"]
            if s["stage"] == "candidate_pairs"
        ),
        None,
    )
    if len(societies) != expected or len({r["society_key"] for r in societies}) != expected:
        raise ConflictError("冻结的社会配对记录不完整，无法核对语言名单。")
    before = _links(societies)
    after = (
        _links(scenario_pairs(societies, changes, sample["columns"], query.selected_scenario))
        if changes
        else before
    )
    rows = list(_members(originals, columns, before, after, query))
    stop = query.offset + query.limit
    return {
        "view": "languages",
        "sample_ref": sample["sample_ref"],
        "selected_scenario": query.selected_scenario,
        "matching": sample["matching"],
        "language_group": query.language_group,
        **query.model_dump(include={"codes", "language_keys", "search"}, exclude_none=True),
        "language_count": len(rows),
        "language_object_levels": language_level_counts(rows).get("language_object_levels", {}),
        "total": len(rows),
        "rows": rows[query.offset : stop],
        "offset": query.offset,
        "next_offset": stop if stop < len(rows) else None,
    }
