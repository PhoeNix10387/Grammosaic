"""Compare declared features by exact record keys. No guessed semantic correspondences."""

from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import Field

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.knowledge import store, tables
from grammosaic.research.knowledge.identity import KeyAlignment, read_pair
from grammosaic.research.knowledge.models import Index, Text
from grammosaic.storage.workspace import StudyKnowledgeRow


class Alignment(Model):
    left: Text
    right: Text
    relation: Literal["unresolved", "comparable", "different"] = Field(
        default="unresolved",
        description="Your reading of the definitions, independent of equal names or values.",
    )
    reason: Text | None = None


class CompareReadings(Model):
    left: Text = Field(description="First exact edition id.")
    right: Text = Field(
        description="Second exact edition id, possibly the same table with other fields."
    )
    key_alignment: KeyAlignment | None = Field(
        default=None, description="Required for record comparisons across independent key spaces."
    )
    fields: list[Alignment] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Corresponding fields by meaning. Omit to inspect definitions and same-name raw "
            "differences."
        ),
    )
    view: Literal[
        "changes", "all", "common", "left_only", "right_only", "joint_changes", "summary"
    ] = "changes"
    offset: Index = 0
    limit: int = Field(default=12, ge=1, le=150)


def pairs(session, owner, study, query):
    rows = [tables.accessible(session, owner, study, i) for i in (query.left, query.right)]
    private = [r.id for r in rows if not isinstance(r, StudyKnowledgeRow)]
    return rows, private


def display(row):
    v = row.payload
    result = store.summary(row).model_dump(mode="json", exclude_none=True)
    result.update({
        key: v[key] for key in ("statement", "unresolved", "protocol", "relations") if v.get(key)
    })
    if table := v.get("table"):
        result["table"] = {
            key: table[key]
            for key in ("key", "unit", "fields", "unknown", "labels", "sha256", "criterion")
            if key in table
        }
    return result


def cell(row, field, unavailable):
    return {
        "field": field,
        "meaning": row["fields"][field],
        "undetermined": row["unknown"].get(field, []),
        "empty_string_is_category": not unavailable(field, ""),
    }


def unchecked(query, left, right):
    if query.fields:
        for f in query.fields:
            if f.left not in left["fields"] or f.right not in right["fields"]:
                raise InvalidInputError("部分指定字段不存在，请按两版各自的表头选择。")
        return query.fields
    return [
        Alignment(left=k, right=k)
        for k in left["fields"]
        if k in right["fields"] and k not in left["key"] and k not in right["key"]
    ]


def compare_tables(query, rows, sides, status):
    (a, old, old_index), (b, new, new_index) = sides
    cols = unchecked(query, a, b)
    if status == "unresolved":
        return {"alignment": "unresolved_identity", "records": []}
    old_unknown, new_unknown = tables.undetermined_codes(a), tables.undetermined_codes(b)
    details = []
    counters = [Counter() for _ in cols]
    joint = Counter()
    start = query.offset
    matched = 0
    keys = old_index.keys() | new_index.keys()
    shared = old_index.keys() & new_index.keys()
    for key in sorted(keys):
        i, j = old_index.get(key), new_index.get(key)
        role = "left_only" if j is None else "right_only" if i is None else "common"
        changed = []
        if role == "common":
            for rank, spec in enumerate(cols):
                x, y = old[i][spec.left], new[j][spec.right]
                missing_left = old_unknown(spec.left, x)
                missing_right = new_unknown(spec.right, y)
                count = counters[rank]
                count["raw_equal" if x == y else "raw_different"] += 1
                count[
                    "both_undetermined"
                    if missing_left and missing_right
                    else "left_undetermined"
                    if missing_left
                    else "right_undetermined"
                    if missing_right
                    else "both_observed"
                ] += 1
                if x != y or missing_left != missing_right:
                    changed.append(rank)
            joint[tuple(changed)] += 1
        mode = query.view
        if mode == "summary" or not (
            mode == "all"
            or mode == role
            or mode == "changes"
            and (role != "common" or changed)
            or mode == "joint_changes"
            and len(changed) == len(cols)
            and changed
        ):
            continue
        matched += 1
        if not start < matched <= start + query.limit:
            continue
        result = {"key": list(key[1:]), "membership": role, "changed_fields": changed}
        for side, row, index, records, info in (
            ("left", rows[0], i, old, a),
            ("right", rows[1], j, new, b),
        ):
            if index is None:
                continue
            record = {
                "index": index,
                "key": [records[index][k] for k in info["key"]],
                "values": {
                    getattr(spec, side): records[index][getattr(spec, side)] for spec in cols
                },
            }
            if isinstance(row, StudyKnowledgeRow):
                record["target"] = {"kind": "knowledge", "id": row.id, "row_indices": [index]}
            result[side] = record
        details.append(result)
    checks = []
    for spec, count in zip(cols, counters, strict=True):
        checks.append(
            dict(
                left=cell(a, spec.left, old_unknown),
                right=cell(b, spec.right, new_unknown),
                relation=spec.relation,
                reason=spec.reason,
                **{
                    k: count[k]
                    for k in (
                        "raw_equal",
                        "raw_different",
                        "both_observed",
                        "both_undetermined",
                        "left_undetermined",
                        "right_undetermined",
                    )
                },
            )
        )
    return dict(
        alignment="by_explicit_pairs" if status == "mapped" else "by_declared_keys_in_order",
        membership=dict(
            common=len(shared), left_only=len(old) - len(shared), right_only=len(new) - len(shared)
        ),
        fields=checks,
        raw_change_patterns=[
            {"changed_fields": list(indices), "count": count}
            for indices, count in sorted(joint.items())
        ],
        records=details,
        matched=matched,
        next_offset=start + query.limit if start + query.limit < matched else None,
    )


def compare(service, owner, study, query, *, assistant=False):
    from grammosaic.research.knowledge.scope import compare_sources

    with service.database.session() as session:
        service.require_owner(session, owner, study)
        rows, private = pairs(session, owner, study, query)
        result = {
            "left": display(rows[0]),
            "right": display(rows[1]),
            "collection": "personal" if private else "study",
            "sources": compare_sources(*rows),
        }
        if all(r.payload.get("table") for r in rows):
            sides, identity = read_pair(session, rows, query.key_alignment)
            for name, (info, _, _) in zip(("left", "right"), sides, strict=True):
                result[name]["table"].update(
                    key_namespace=info["key_namespace"], key_meanings=info["key_meanings"]
                )
            result.update(identity, unit_labels_equal=sides[0][0]["unit"] == sides[1][0]["unit"])
            result.update(compare_tables(query, rows, sides, identity["identity"]["status"]))
        else:
            if query.fields or query.key_alignment:
                raise InvalidInputError("只有两边都有编码表时才能比较选定字段。")
            result["alignment"] = "readings_only"
        if assistant:
            from grammosaic.research.knowledge.access import track

            track(session, study, private, assistant)
        return result
