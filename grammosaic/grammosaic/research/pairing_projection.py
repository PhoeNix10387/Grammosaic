"""A saved correspondence changes endpoints, never the original social observation."""

from grammosaic.data.observation_units import SOCIETY
from grammosaic.errors import InvalidInputError


def trial_candidate(row,change,columns,ref=None):
    """Use the original ledger position, also for incomplete or withheld links."""
    if row["language_key"] != change["before_language_key"]:
        raise InvalidInputError("Pairing trial and frozen assignment disagree.")
    language = change["after_language_key"]
    after = change["after"]
    availability = after.get("endpoint_availability", {})
    materials, exclusions = {}, []
    for col, definition in columns.items():
        if definition["unit"] == SOCIETY:
            materials[col] = row["materials"][col]
            exclusions.extend(e for e in row["exclusions"] if e["column_id"] == col)
            continue
        endpoint = availability.get(col, {})
        keys = endpoint.get("object_keys", [])
        if original := endpoint.get("object_key"):
            keys = [original]
        materials[col] = dict(object_keys=keys, records=endpoint.get("records", []))
        if (status := endpoint.get("status")) and status != "usable":
            exclusions.append(dict(column_id=col, reason=status))
    if not language:
        exclusions.append(dict(column_id=None, reason=after["status"]))
    return dict(
        id=row["id"], label=row["label"], common_usable=after["member"] is not None,
        language_key=language,
        society_key=change["society_key"],
        actual_correspondence=bool(language),
        fixed_match=None,
        scenario_ref=ref,
        assignment_status=after.get("assignment_status", after["status"]),
        materials=materials,
        exclusions=exclusions,
    )


def scenario_pairs(candidates, changes, columns, ref):
    """Keep the frozen original population. A trial can change its links, never its truths."""
    edits = {row["society_key"]: row for row in changes}
    for row in candidates:
        change = edits.pop(row["society_key"], None)
        if not change:
            yield row
            continue
        yield trial_candidate(row,change,columns,ref)
    if edits:
        raise InvalidInputError("A pairing trial is outside its frozen population.")


