"""Model-facing directories for saved data collections."""

import json

BULK_READS = {
    "exploration.pairing",
    "exploration.diagnose",
    "data.connections",
    "exploration.sample",
}
INLINE_ROWS = 5
_PREVIEW_ROWS = 3
_TREE_COLLECTIONS = ("nodes", "edges", "leaves", "group_references", "independent_references")
_OBSERVATION_COLLECTIONS = ("observations", "matches", "works")
_IDENTITIES = {
    "matching": ("society_object_id", "language_object_id", "state", "qualification"),
    "candidates": (
        "candidate_id",
        "society_object_id",
        "language_object_id",
        "relationship",
        "eligible",
        "selected",
        "reason",
    ),
    "objects": ("object_id", "name", "source", "source_id", "glottocode", "collection_id"),
    "object_features": ("object_id", "measurement_id", "name", "usable"),
    "works": ("source", "key", "status"),
    "observations": ("object_key", "column_id", "observation_id", "raw_code", "status"),
    "matches": ("object_key", "column_id", "observation_id", "raw_code", "status"),
    "classification": ("glottocode", "name", "level", "child_count", "descendant_count"),
    "tree": (
        "glottocode",
        "name",
        "display_name",
        "node_id",
        "parent_id",
        "child_id",
        "reference_id",
        "synthetic",
    ),
    "exploration.pairing": (
        "society_key",
        "society_name",
        "language_key",
        "language_name",
        "language_object_level",
        "common_usable",
        "actual_correspondence",
        "group",
        "before_language_key",
        "after_language_key",
        "before_included",
        "after_included",
        "dimension",
        "changed",
        "status",
        "run_id",
    ),
    "exploration.diagnose": (
        "id",
        "label",
        "language_object_level",
        "connection",
        "unavailable",
        "condition",
        "group",
        "base_units",
        "units",
        "observed",
        "observed_rows",
        "variation",
        "arms",
        "support",
    ),
    "exploration.sample": (
        "language_key", "language_object_level", "society_key", "object_key", "qualification",
        "parent_index", "side", "event", "share_denominator",
    ),
}


def _rows_view(rows, reference, kind, *, offset=0):
    if len(rows) <= INLINE_ROWS:
        if kind == "object_features":
            return [_observation_view(item, f"{reference}/{i}") for i, item in enumerate(rows)]
        return rows
    if kind == "profiles":
        # These rows form the menu for the next read. Sampling that menu can hide
        # an entire language source even when its profile is installed.
        fields = (
            "language_source",
            "collection_id",
            "matched_language_count",
            "matched_society_count",
        )
        return {
            "count": len(rows),
            "offset": offset,
            "rows_ref": reference,
            "columns": ["language_source", "society_collection_id", *fields[2:]],
            "rows": [[row[key] for key in fields] for row in rows],
            "row_ref_template": reference + "/INDEX",
            "reading_note": (
                "Each row names an installed matching profile. Counts cover the profile. "
                "For joint coverage of particular measurements, read kind=coverage with "
                "measurement_ids. INDEX is the zero-based row on this page."
            ),
        }
    return _directory(rows, reference, kind, offset)


def _directory(rows, reference, kind, offset):
    identities = _IDENTITIES.get(kind, ())
    directory = {
        "count": len(rows),
        "offset": offset,
        "fields": list(dict.fromkeys(key for row in rows for key in row)),
        "row_ref_template": reference + "/INDEX",
        "preview": [
            {
                "index": index,
                "row_ref": f"{reference}/{index}",
                **{key: row[key] for key in identities if key in row},
            }
            for index, row in enumerate(rows[:_PREVIEW_ROWS])
        ],
        "complete_page_for_code": {
            "tool": "code.execute",
            "arguments": {"input_refs": [{"name": "saved_data", "reference": reference}]},
        },
        "reading_note": (
            "For an exact saved row use row_ref with evidence.result, or replace INDEX "
            "with a zero-based index below count. Its source-query position is offset plus index. "
            "Append a field as a JSON pointer token to read only that field."
        ),
    }
    if page := _identity_page(rows, kind):
        directory.pop("preview")
        directory["page_identities"] = page
        directory["reading_note"] = (
            "All identities on this page, in saved order. For more fields use evidence.result "
            "with INDEX replaced by the zero-based row on this page."
        )
        if "site_index" in page["columns"]:
            directory["reading_note"] += " site_index is the position for audit.site_indices."
        if any(r.get("language_key") and r.get("language_object_level") != "language"
               for r in rows):
            directory["reading_note"] += (
                " This page includes language entries at other or unknown levels. "
                "Distinct language keys count entries, not necessarily distinct languages."
            )
    return directory


def _identity_page(rows, kind):
    """Keep the two sides of a small selection usable without re-reading every row."""
    from .tabular_feedback import COMPLETE_TABLE_ROWS, compact_table

    if len(rows) > COMPLETE_TABLE_ROWS:
        return
    if kind == "exploration.diagnose" and "site_index" in rows[0]:
        # Labels can repeat. Preserve both endpoints and the original position.
        keys = (
            "site_index", "label", "language_key", "language_object_level", "society_key",
            "family_name", "connection", "unavailable", "usable",
        )
        columns = [key for key in keys if all(key in row for row in rows)]
        table = [[row[key] for key in columns] for row in rows]
    elif kind == "exploration.pairing" and all(
        isinstance(row.get("selected"), dict) and "joint_society_keys" in row["selected"]
        for row in rows
    ):
        # An assignment and a jointly observed pair answer different questions.
        keys = ("language_key", "language_name", "language_object_level")
        sides = ["selected"]
        if any(row.get("baseline") != row["selected"] for row in rows):
            sides.insert(0, "baseline")
        paths = [(s, k) for s in sides for k in ("society_keys", "joint_society_keys")]
        columns = list(keys) + [f"{side}.{field}" for side, field in paths]
        table = [
            [row.get(k) for k in keys]
            + [(row.get(side) or {}).get(field) for side, field in paths]
            for row in rows
        ]
    else:
        return
    if compact_table(table):
        return {"columns": columns, "rows": table}


def _page(value, reference, field, kind):
    rows = value[field]
    if not isinstance(rows, list):
        return value
    location = reference + "/" + field
    # Works are deduplicated on this page. They do not share the observation offset.
    offset = 0 if field == "works" else value.get("offset", 0)
    view = _rows_view(rows, location, kind, offset=offset)
    return {**value, field: view, **({field + "_ref": location} if isinstance(view, list) else {})}


def _coding_notes(rows, works):
    """Return whole short comments with page indices into the saved observations and works."""
    bibliography = {
        (work["source"], work["version"], work["key"]): index
        for index, work in enumerate(works)
    }
    notes = []
    omitted = []
    by_work = {}
    remaining = 12_000
    for index, row in enumerate(rows):
        source = row.get("source") or {}
        refs = [
            bibliography[key]
            for work in row.get("source_works", [])
            if (key := (source.get("source"), source.get("version"), work)) in bibliography
        ]
        for ref in dict.fromkeys(refs):
            by_work.setdefault(ref, []).append(index)
        comment = (row.get("source_notes") or {}).get("comment")
        if comment is None or not str(comment).strip():
            continue
        entry = [
            index, row.get("column_id"), row.get("object_key"), row.get("observation_id"),
            row.get("raw_code"), refs, comment,
        ]
        size = len(json.dumps(entry, ensure_ascii=False).encode())
        if size > remaining or size > 2000:
            omitted.append(index)
        else:
            notes.append(entry)
            remaining -= size
    shared = [[ref, ids] for ref, ids in by_work.items() if len(ids) > 1]
    return {
        "columns": [
            "index", "column_id", "object_key", "observation_id", "raw_code", "work_indices",
            "comment",
        ],
        "rows": notes,
        "omitted_indices": omitted,
        "shared_on_page": [[ref, ids[:20]] for ref, ids in shared[:100]],
        "shared_preview_limited": len(shared) > 100 or any(len(ids) > 20 for _, ids in shared),
        "reading_note": (
            "Indices address this page. shared_on_page pairs work index with observation indices "
            "for direct citations. Read omitted comments at "
            "INDEX/source_notes/comment and locators at INDEX/source_citations. "
            "A bibliographic record does not verify the passage."
        ),
    }


def _observation_view(value, reference):
    observations = value.get("observations")
    works = value.get("works") or []
    selected = value.get("scope") in {"selected_cell", "source_records_before_joint_selection"}
    for field in _OBSERVATION_COLLECTIONS:
        rows = value.get(field)
        if not isinstance(rows, list):
            continue
        if len(rows) > INLINE_ROWS or (
            selected and len(json.dumps(rows, ensure_ascii=False).encode()) > 12_000
        ):
            offset = 0 if field == "works" else value.get("offset", 0)
            directory = _directory(rows, reference + "/" + field, field, offset)
            value = {**value, field: directory}
    if selected and isinstance(observations, list) and isinstance(value["observations"], dict):
        value["observations"]["coding_notes"] = _coding_notes(observations, works)
    return value


def _tree(tree, reference):
    view = tree
    for field in _TREE_COLLECTIONS:
        if isinstance(tree.get(field), list):
            view = _page(view, reference, field, "tree")
    return view


_IMPACT_COLLECTIONS = {"inputs", "runs", "mounts", "results", "pair_changes", "reweighted"}


def _impact_view(value, reference, field="", offset=0):
    if isinstance(value, dict):
        return {
            key: _impact_view(item, f"{reference}/{key}", key)
            if key in _IMPACT_COLLECTIONS
            else item
            for key, item in value.items()
        }
    if isinstance(value, list) and field in _IMPACT_COLLECTIONS:
        if len(value) > INLINE_ROWS:
            return _rows_view(value, reference, "exploration.pairing", offset=offset)
        return [_impact_view(row, f"{reference}/{i}") for i, row in enumerate(value)]
    return value


def _value_view(name, value, reference):
    if name == "exploration.pairing":
        for field in ("inputs", "runs"):
            if field in value:
                return {
                    **value,
                    field: _impact_view(
                        value[field], f"{reference}/{field}", field, value["offset"]
                    ),
                }
        for field in ("items", "rows", "candidates"):
            if isinstance(value.get(field), list):
                return _page(value, reference, field, name)
        return value
    if name == "exploration.sample":
        if isinstance(value.get("observation_evidence"), dict):
            return {
                **value,
                "observation_evidence": _observation_view(
                    value["observation_evidence"], reference + "/observation_evidence"
                ),
            }
        if isinstance(value.get("formation_rows"), list):
            return _page(value, reference, "formation_rows", name)
        if not isinstance(value.get("members"), list):
            return value
        view = _page(value, reference, "members", name)
        if value.get("member_indices") and isinstance(view["members"], dict):
            for key, label in (("member_indices", "member_index"), ("in_cell", "in_cell")):
                if entries := view.pop(key, None):
                    view[key + "_ref"] = reference + "/" + key
                    for row in view["members"]["preview"]:
                        row[label] = entries[row["index"]]
            view["members"]["reading_note"] += (
                " member_index addresses the full sample. The offset is within this selection."
            )
        return view
    if name == "exploration.diagnose":
        return _page(value, reference, "rows", name) if "rows" in value else value
    if "items" in value:
        if value["kind"] == "object_features":
            value = _observation_view(value, reference)
        return _page(value, reference, "items", value["kind"])
    if value.get("kind") in {"classification", "phylogeny"} and isinstance(
        value.get("value"), dict
    ):
        return {**value, "value": _tree(value["value"], reference + "/value")}
    return value


def observation_targets(tool, value, reference):
    """Only issue addresses for actual observations in the visible, unabridged rows."""
    if tool == "data.connections" and value.get("kind") == "observation":
        record = value.get("observation") or {}
        if record.get("observation_id"):
            yield {
                "observation_id": record["observation_id"],
                "target": {"kind": "observation", "id": reference + "#/data/value/observation"},
            }
        return
    if tool == "data.connections" and value.get("kind") == "object_features":
        items = value.get("items")
        if not isinstance(items, list):
            return
        groups = (
            (f"items/{i}/observations", item.get("observations"))
            for i, item in enumerate(items)
        )
    elif tool == "exploration.sample":
        evidence = value.get("observation_evidence") or {}
        groups = [("observation_evidence/observations", evidence.get("observations"))]
    else:
        return
    for path, rows in groups:
        if not isinstance(rows, list):
            continue
        for j, row in enumerate(rows):
            if not isinstance(row, dict) or not row.get("observation_id"):
                continue
            yield {
                "observation_id": row["observation_id"],
                "target": {"kind": "observation", "id": f"{reference}#/data/value/{path}/{j}"},
            }


def bulk_feedback(result):
    reference = result["result_ref"] + "#/data/value"
    data = result["data"]
    from .object_facts import cell_actions

    sample = data["value"] if result["tool"] == "exploration.sample" else {}
    actions = cell_actions(sample, reference)
    if "members_read" in actions and "members" in (cell := sample.get("selected_cell") or {}):
        actions["observations_read"] = {
            "tool": "exploration.sample",
            "arguments": {
                **actions["members_read"]["arguments"],
                "view": "observations",
                "limit": min(1000, max(1, cell["members"] * 2)),
            },
        }
    return {
        **result,
        **actions,
        "data": {**data, "value": _value_view(result["tool"], data["value"], reference)},
    }


def bulk_parent(name, original, pointer, selected, reference):
    """Project known collections while preserving exact row and field reads."""
    if pointer in {"/data", "/data/value"}:
        data = bulk_feedback(original)["data"]
        return data if pointer == "/data" else data["value"]
    value = original["data"]["value"]
    if name == "exploration.pairing":
        if pointer.startswith(("/data/value/inputs", "/data/value/runs")):
            field = pointer.rsplit("/", 1)[-1]
            offset = value.get("offset", 0) if field in {"inputs", "runs"} else 0
            return _impact_view(selected, reference, field, offset)
        if pointer in {
            "/data/value/items",
            "/data/value/rows",
            "/data/value/candidates",
        } and isinstance(selected, list):
            return _rows_view(selected, reference, name, offset=value.get("offset", 0))
    elif name == "exploration.sample":
        if pointer == "/data/value/observation_evidence" and isinstance(selected, dict):
            return _observation_view(selected, reference)
        parent, _, field = pointer.rpartition("/")
        if (
            parent == "/data/value/observation_evidence"
            and field in _OBSERVATION_COLLECTIONS
            and isinstance(selected, list)
        ):
            return _observation_view(
                value["observation_evidence"], reference.rsplit("/", 1)[0]
            )[field]
        if pointer in {"/data/value/members", "/data/value/formation_rows"} and isinstance(
            selected, list
        ):
            return _rows_view(selected, reference, name, offset=value["offset"])
    elif name == "exploration.diagnose":
        if pointer == "/data/value/rows" and isinstance(selected, list):
            return _rows_view(selected, reference, name, offset=value["offset"])
    elif pointer == "/data/value/works" and isinstance(selected, list):
        return _rows_view(selected, reference, "works")
    elif pointer == "/data/value/items" and isinstance(selected, list):
        return _rows_view(selected, reference, value["kind"], offset=value.get("offset", 0))
    elif value.get("kind") == "object_features":
        match pointer.split("/"):
            case ["", "data", "value", "items", index] if index.isdecimal():
                return _observation_view(selected, reference)
            case ["", "data", "value", "items", index, "observations"] if index.isdecimal():
                return _rows_view(selected, reference, "observations")
    elif value.get("kind") in {"classification", "phylogeny"}:
        if pointer == "/data/value/value" and isinstance(selected, dict):
            return _tree(selected, reference)
        parent, _, field = pointer.rpartition("/")
        if (
            parent == "/data/value/value"
            and field in _TREE_COLLECTIONS
            and isinstance(selected, list)
        ):
            return _rows_view(selected, reference, "tree")
    return selected
