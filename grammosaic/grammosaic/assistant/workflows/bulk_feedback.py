"""Model-facing directories for saved data collections."""

_OWNED_PAGES = {
    "data.wide_page": "rows",
    "inclusion.members": "members",
}
BULK_READS = {"data.connections", "analysis.contributions", "exploration.sample"} | _OWNED_PAGES.keys()
_INLINE_ROWS = 5
_PREVIEW_ROWS = 3
_TREE_COLLECTIONS = ("nodes", "edges", "leaves", "group_references", "independent_references")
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
    "data.wide_page": ("language_id", "society_id", "__common_usable", "__contribution_eligible"),
    "analysis.contributions": (
        "language_object_key",
        "society_object_key",
        "language_name",
        "society_name",
        "weight",
    ),
    "exploration.sample": ("language_key", "society_key", "qualification"),
    "inclusion.members": ("language_key", "language_name", "included", "spatial_group"),
}


def _rows_view(rows, reference, kind, *, offset=0):
    if len(rows) <= _INLINE_ROWS:
        return rows
    if kind == "profiles":
        # These rows form the menu for the next read. Sampling that menu can hide
        # an entire language source even when its profile is installed.
        fields = ("language_source", "collection_id", "matched_language_count", "matched_society_count")
        return {
            "count": len(rows), "offset": offset,
            "columns": ["language_source", "society_collection_id", *fields[2:]],
            "rows": [[row[key] for key in fields] for row in rows],
            "row_ref_template": reference + "/INDEX",
            "reading_note": "Each row names an installed matching profile. Counts cover the profile. "
                            "For joint coverage of particular measurements, read kind=coverage with "
                            "measurement_ids. INDEX is the zero-based row on this page.",
        }
    identities = _IDENTITIES.get(kind, ())
    return {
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


def _page(value, reference, field, kind):
    rows = value[field]
    if not isinstance(rows, list):
        return value
    return {
        **value,
        field: _rows_view(rows, reference + "/" + field, kind, offset=value.get("offset", 0)),
    }


def _tree(tree, reference):
    return {
        **tree,
        **{
            field: _rows_view(tree[field], reference + "/" + field, "tree")
            for field in _TREE_COLLECTIONS
            if isinstance(tree.get(field), list)
        },
    }


def _value_view(name, value, reference):
    if name in _OWNED_PAGES:
        page = value.get("value") or {}
        field = _OWNED_PAGES[name]
        if field in page:
            return {**value, "value": _page(page, reference + "/value", field, name)}
        return value
    if name == "exploration.sample":
        return _page(value, reference, "members", name) if isinstance(value.get("members"), list) else value
    if name == "analysis.contributions":
        return _page(value, reference, "rows", name) if "rows" in value else value
    if "items" in value:
        return _page(value, reference, "items", value["kind"])
    if value.get("kind") in {"classification", "phylogeny"} and isinstance(
        value.get("value"), dict
    ):
        return {**value, "value": _tree(value["value"], reference + "/value")}
    return value


def bulk_feedback(result):
    reference = result["result_ref"] + "#/data/value"
    data = result["data"]
    return {
        **result,
        "data": {**data, "value": _value_view(result["tool"], data["value"], reference)},
    }


def bulk_parent(name, original, pointer, selected, reference):
    """Project known collections while preserving exact row and field reads."""
    if pointer in {"/data", "/data/value"}:
        data = bulk_feedback(original)["data"]
        return data if pointer == "/data" else data["value"]
    value = original["data"]["value"]
    if name in _OWNED_PAGES:
        field = _OWNED_PAGES[name]
        if pointer == "/data/value/value" and isinstance(selected, dict) and field in selected:
            return _page(selected, reference, field, name)
        if pointer == "/data/value/value/" + field and isinstance(selected, list):
            return _rows_view(selected, reference, name, offset=value["value"]["offset"])
    elif name == "exploration.sample":
        if pointer == "/data/value/members" and isinstance(selected, list):
            return _rows_view(selected, reference, name, offset=value["offset"])
    elif name == "analysis.contributions":
        if pointer == "/data/value/rows" and isinstance(selected, list):
            return _rows_view(selected, reference, name, offset=value["offset"])
    elif pointer == "/data/value/items" and isinstance(selected, list):
        return _rows_view(selected, reference, value["kind"], offset=value.get("offset", 0))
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
