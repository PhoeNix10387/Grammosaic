"""Build row selections and column definitions from the prepared sources."""

from .selection import column_names
from .source_catalog import MEASUREMENT_SOURCES, PUBLIC_SOURCES, record_kind_metadata

SUPPLEMENTAL = set(PUBLIC_SOURCES).difference(MEASUREMENT_SOURCES)

LONG_COLUMNS = [
    "observation_id",
    "society_id",
    "variable_id",
    "value_raw",
    "code_id",
    "value_number",
    "number_error",
    "source_missing",
    "code_label",
    "dataset_id",
    "society_collection_id",
]


def node_columns(data):
    return [
        name
        for name in data.schema("nodes")["columns"]
        if name not in {"source_text", "sections"}
    ]


def _columns(data, table: str, selected, *, raw=False):
    schema = data.schema(table)
    definitions = {**schema["columns"], **schema.get("derived_columns", {})}
    names = data._columns(table, selected, raw=raw)
    return [
        {
            "field": name,
            **({"datatype": "integer"} if name == "_source_row" else definitions[name]),
        }
        for name in names
    ]


def source_rows(data, query):
    form = query["form"]
    selected = query["columns"]
    if form != "table" and (
        query["table"] is not None or query["filters"] is not None or query["raw"]
    ):
        raise ValueError(
            "table, filters and raw are for form=table; use variable/collection/society selection for long/wide"
        )
    if form != "wide" and query["representation"] != "auto":
        raise ValueError("representation applies to form=wide")
    if query["database"] in SUPPLEMENTAL:
        return _supplemental_rows(data, query)
    if any(
        query.get(key) is not None for key in ("node_id", "tree_id")
    ) or not query.get("include_ancestors", True):
        raise ValueError(
            "node_id, tree_id and include_ancestors apply only to source tree reads"
        )
    grambank = query["database"] in {"grambank", "wals"}
    selection = {
        key: query[key]
        for key in (
            ("variable_ids", "language_ids")
            if grambank
            else ("variable_ids", "collection_ids", "society_ids")
        )
    }
    if form == "wide":
        representation = query["representation"]
        if grambank:
            representation = (
                {
                    key: "code" if value == "auto" else value
                    for key, value in representation.items()
                }
                if isinstance(representation, dict)
                else "code"
                if representation == "auto"
                else representation
            )
        result = data.wide(**selection, representation=representation)
        identity = (
            ["language_id"] if grambank else ["society_id", "society_collection_id"]
        )
        available = [*identity, *[c["variable_id"] for c in result["columns"]]]
        names = available if selected is None else column_names(selected, available)
        fields = {name: {"datatype": "string"} for name in identity}
        fields.update({col["variable_id"]: col for col in result["columns"]})
        definitions = [{"field": name, **fields[name]} for name in names]
        rows = ({name: row[name] for name in names} for row in result["rows"])
        return (
            rows,
            definitions,
            {
                "issues": result["issues"],
                "population": "All selected WALS language objects; classification nodes excluded; missing values retained"
                if query["database"] == "wals"
                else "All selected published language objects (including dialect/family); missing values retained"
                if grambank
                else "All selected societies; missing values retained",
                **(
                    {
                        "raw_fields": [
                            col["variable_id"]
                            for col in result["columns"]
                            if col["representation"] == "raw"
                            and col["variable_id"] in names
                        ],
                        "raw_cells": any(
                            col["representation"] == "raw"
                            and col["variable_id"] in names
                            for col in result["columns"]
                        ),
                        "missingness": "JSON null counts are not complete missingness counts: raw wide retains source null markers (e.g. '?'); null denotes absent observations. Code/label nulls can include source unknown or unrepresentable values; use coverage/long and issues.",
                    }
                    if grambank
                    else {}
                ),
            },
        )
    if form == "long":
        defaults = (
            [
                "observation_id",
                "language_id",
                "variable_id",
                "value_raw",
                "code_id",
                "source_missing",
                "code_value",
                "code_label",
            ]
            if grambank
            else LONG_COLUMNS
        )
        if query["database"] == "wals":
            defaults = [
                "observation_id",
                "language_id",
                "variable_id",
                "value_raw",
                "code_id",
                "source_missing",
                "code_label",
                "code_description",
                "code_number",
            ]
        names = defaults if selected is None else selected
        rows = data.observations(**selection, columns=names)
        fields = {
            **data.schema("observations")["columns"],
            **data.schema("observations")["derived_columns"],
        }
        joins = {
            "code_label": "name",
            "code_description": "description",
            "code_order": "source_order",
        }
        if grambank:
            joins = {"code_value": "name", "code_label": "description"}
        if query["database"] == "wals":
            joins = {
                "code_label": "name",
                "code_description": "description",
                "code_number": "number",
            }
        for alias, field in joins.items():
            if field in data.schema("codes")["columns"]:
                fields[alias] = data.schema("codes")["columns"][field]
        fields.update(
            dataset_id={"datatype": "string"},
            society_collection_id={"datatype": "string"},
            _source_row={"datatype": "integer"},
        )
        definitions = [{"field": name, **fields[name]} for name in names]
        return rows, definitions, {}
    if form == "coverage":
        if selected is not None and "_source_row" in selected:
            raise ValueError(
                "_source_row is unavailable for form=coverage; "
                "use form=table with table=variable_coverage for stored rows"
            )
        if grambank:
            rows = data.coverage(**selection)
        elif selection["society_ids"] is not None:
            raise ValueError(
                "Coverage describes whole collections; use long/wide for a society subset"
            )
        if not grambank:
            rows = data.coverage(selection["variable_ids"], selection["collection_ids"])
        definitions = _columns(data, "variable_coverage", selected)
        names = [col["field"] for col in definitions]
        return ({name: row[name] for name in names} for row in rows), definitions, {}
    if form == "table":
        if any(value is not None for value in selection.values()):
            raise ValueError(
                "Use filters for form=table; variable/collection/society selection belongs to long/wide"
            )
        if query["table"] is None:
            raise ValueError("table is required for form=table")
        rows = data.table(query["table"], selected, query["filters"], raw=query["raw"])
        fields = _columns(data, query["table"], selected, raw=query["raw"])
        return rows, fields, record_kind_metadata(data.schema(query["table"]))
    raise ValueError("form must be long, wide, table or coverage")


def _supplemental_rows(data, query):
    database, form = data.database, query["form"]
    if any(
        query[key] is not None
        for key in ("variable_ids", "collection_ids", "society_ids")
    ):
        raise ValueError(
            f"{database} exposes source tables and classification, not measurement variable/collection selection"
        )
    if form in {"long", "wide", "coverage"}:
        raise ValueError(
            f"{database} has no measurement {form} view; use form=table or a supported source tree form"
        )
    if form == "table":
        if (
            any(
                query[key] is not None for key in ("language_ids", "node_id", "tree_id")
            )
            or not query["include_ancestors"]
        ):
            raise ValueError(
                "Use filters for form=table; tree/object selectors belong to tree forms"
            )
        if query["table"] is None:
            raise ValueError("table is required for form=table")
        return (
            data.table(
                query["table"], query["columns"], query["filters"], raw=query["raw"]
            ),
            _columns(data, query["table"], query["columns"], raw=query["raw"]),
            {},
        )
    if database in {"glottolog", "edge"}:
        names = query["columns"] if query["columns"] is not None else node_columns(data)
        definitions = _columns(data, "nodes", names)
    if database == "glottolog" and form in {"ancestry", "subtree"}:
        if (
            query["node_id"] is None
            or query["tree_id"] is not None
            or query["language_ids"] is not None
        ):
            raise ValueError(
                "Glottolog ancestry/subtree requires node_id (Glottocode) and no tree_id/language_ids"
            )
        if form == "ancestry":
            rows = data.ancestors(query["node_id"], columns=names)
        else:
            subtree = data.subtree(
                query["node_id"],
                include_ancestors=query["include_ancestors"],
                columns=names,
            )
            rows = subtree["nodes"]
        details = {
            "root_selection": query["node_id"],
            "population": "Source classification nodes; parent_id retains source ancestry; no branch lengths",
        }
        if form == "subtree":
            details.update(
                {
                    key: subtree[key]
                    for key in ("root_id", "selected_root_id", "source_root_id")
                }
            )
    elif database == "edge" and form == "tree":
        if (
            query["tree_id"] is None
            or query["node_id"] is not None
            or not query["include_ancestors"]
        ):
            raise ValueError(
                "EDGE tree requires tree_id; original global root paths are always retained"
            )
        catalog, rows = data.tree_nodes(
            query["tree_id"], language_ids=query["language_ids"], columns=names
        )
        details = {
            "tree": catalog,
            "population": "Original source tree nodes, including all selected tip-to-global-root paths; branch lengths and unary nodes retained",
        }
    else:
        raise ValueError(
            f"{database} does not support form={form}; use table, Glottolog ancestry/subtree or EDGE tree"
        )
    return rows, definitions, details
