"""Agent-facing data operations over the same read-only Python reader."""

from __future__ import annotations

import csv
import json
import os
import sqlite3
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import discovery_tools, geographic_tools, pairing_tools
from . import reference_tools as associations
from .access import DuplicateObservationError, open_database

ASSOCIATIONS = {"language-references": associations, "geographic-areas": geographic_tools, "language-society": pairing_tools}

DATABASES = {
    "dplace",
    "grambank",
    "wals",
    "autotyp",
    "glottolog",
    "edge",
    "language-references",
    "geographic-areas",
    "language-society",
}
SUPPLEMENTAL = {"autotyp", "glottolog", "edge"}

ENCODING = {
    "decimal": "Exact decimal text in JSON; use Decimal(text) when needed.",
    "json": "Null, booleans, arrays and objects retain their JSON types.",
    "csv_null": "\\N",
    "csv_string": "A source string starting with backslash is prefixed with one more backslash.",
    "csv_boolean": "true or false",
    "csv_nested": "Lists and objects are JSON in the cell; use the column schema.",
}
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


def json_safe(value: Any) -> Any:
    """Preserve decimal precision at the JSON boundary without a catch-all repr."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_safe(item) for item in value]
    return value


def _page(offset: int, limit: int) -> None:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(
            "limit must be a positive integer; use full/export for complete data"
        )


def _source(data) -> dict:
    if getattr(data, "database", None) in ASSOCIATIONS:
        return ASSOCIATIONS[data.database].source(data)
    return {
        "database": data.database,
        "database_path": str(data.path),
        "snapshot_commit": data.metadata["source"].get("snapshot_commit"),
        **(
            {"version": data.metadata["source"]["provenance"]["version"]}
            if data.metadata["source"].get("provenance", {}).get("version")
            else {}
        ),
    }


def _grambank_dataset(data):
    return {
        "dataset_id": "grambank",
        "name": "Grambank",
        "language_count": data.connection.execute(
            "SELECT COUNT(*) FROM languages"
        ).fetchone()[0],
        "variable_count": data.connection.execute(
            "SELECT COUNT(*) FROM variables"
        ).fetchone()[0],
        "count_unit": "published language object (including dialect and family records)",
    }


def _wals_dataset(data):
    return {
        "dataset_id": "wals",
        "name": "WALS",
        "language_count": data.connection.execute(
            "SELECT COUNT(*) FROM languages WHERE record_kind='language'"
        ).fetchone()[0],
        "variable_count": data.connection.execute(
            "SELECT COUNT(*) FROM variables"
        ).fetchone()[0],
        "count_unit": "WALS language object; classification nodes excluded",
    }


def _supplemental_dataset(data):
    return {
        "dataset_id": data.database,
        "name": data.database.upper()
        if data.database in {"autotyp", "edge"}
        else "Glottolog",
        "table_counts": {
            name: data.connection.execute(
                'SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"'
            ).fetchone()[0]
            for name in data.metadata["tables"]
        },
        "scope": {
            "autotyp": "Source language register and geographic reference attributes; no measurements",
            "glottolog": "Source classification nodes and directory ancestry; no branch lengths",
            "edge": "Published summary trees with original root paths and branch lengths; not a posterior ensemble",
        }[data.database],
    }


def _node_columns(data):
    return [
        name
        for name in data.schema("nodes")["columns"]
        if name not in {"source_text", "sections"}
    ]


def _supplemental_catalog(data, kind):
    if kind == "datasets":
        return [_supplemental_dataset(data)]
    if kind == "tables":
        return [
            {"table": name, "source_table": data.schema(name).get("source_table")}
            for name in data.metadata["tables"]
        ]
    if kind == "attachments":
        return _attachments(data)
    if data.database == "autotyp":
        if kind == "languages":
            return list(
                data.languages(columns=["language_id", "name", "glottocode", "area"])
            )
        if kind == "areas":
            return data.areas()
    if data.database == "glottolog":
        if kind == "nodes":
            return list(data.nodes(columns=_node_columns(data)))
        if kind == "roots":
            return list(
                data.table(
                    "nodes", columns=_node_columns(data), filters={"parent_id": None}
                )
            )
    if data.database == "edge":
        if kind == "trees":
            return data.trees()
        if kind in {"taxa", "languages"}:
            return list(data.languages())
    raise ValueError(
        f"{data.database} does not support catalog kind={kind}; use datasets, tables, attachments or source-specific directories"
    )


def _attachments(data):
    items = []
    for name, relative in data.metadata["source"].get("attachments", {}).items():
        resolved = (data.path.parent / relative).resolve()
        kind = "directory" if resolved.is_dir() else "file"
        items.append(
            {
                "attachment_id": name,
                "path": str(resolved),
                "relative_path": relative,
                "kind": kind,
                "read": "List files, then read the desired local file"
                if kind == "directory"
                else "Read this local file as text",
            }
        )
    return items


def _next_query(query: dict, offset: int) -> dict:
    return {**query, "offset": offset}


def data_catalog(
    database="dplace",
    kind="datasets",
    query=None,
    dataset_id=None,
    society_collection_id=None,
    offset=0,
    limit=20,
    source=None,
    include_excluded=False,
    profile_id=None,
    side=None,
    variable_id=None,
    document_id=None,
    *,
    root=None,
    path=None,
):
    """Find datasets, variables, societies, attachments or tables; pages are explicit."""
    _page(offset, limit)
    if kind in {"measurements", "documents", "sections"}:
        return discovery_tools.catalog(database, kind, query=query, dataset_id=dataset_id,
            variable_id=variable_id, document_id=document_id, offset=offset, limit=limit,
            unsupported={"society_collection_id": society_collection_id, "source": source,
                "include_excluded": include_excluded, "profile_id": profile_id, "side": side}, root=root, path=path)
    if variable_id is not None or document_id is not None:
        raise ValueError("variable_id/document_id require a discovery catalog kind")
    request = dict(
        database=database,
        kind=kind,
        query=query,
        dataset_id=dataset_id,
        society_collection_id=society_collection_id,
        offset=offset,
        limit=limit,
    )
    if database == "language-society":
        return pairing_tools.catalog(kind, query, dataset_id, society_collection_id,
            offset, limit, source, include_excluded, profile_id=profile_id, side=side,
            root=root, path=path)
    if profile_id is not None or side is not None:
        raise ValueError("profile_id/side require database=language-society")
    if database in ASSOCIATIONS:
        return ASSOCIATIONS[database].catalog(
            kind,
            query,
            dataset_id,
            society_collection_id,
            offset,
            limit,
            source,
            include_excluded,
            root=root,
            path=path,
        )
    if source is not None or include_excluded:
        raise ValueError("source/include_excluded require an association database (include_excluded only for language-references)")
    if database not in DATABASES:
        raise ValueError("Choose dplace, grambank, wals, autotyp, glottolog or edge")
    with open_database(database, root=root, path=path) as data:
        if database in SUPPLEMENTAL:
            if dataset_id is not None or society_collection_id is not None:
                raise ValueError(f"{database} has no dataset/collection selectors")
            items = _supplemental_catalog(data, kind)
        elif database == "wals":
            if dataset_id is not None or society_collection_id is not None:
                raise ValueError("WALS has no dataset/collection selectors")
            if kind == "variables":
                items = data.variables(query)
            elif kind == "languages":
                items = list(
                    data.languages(columns=["language_id", "name", "glottocode"])
                )
            elif kind == "chapters":
                items = data.chapters(query)
            elif kind == "topics":
                items = list(data.table("topics"))
            elif kind == "datasets":
                items = [_wals_dataset(data)]
            elif kind == "attachments":
                items = _attachments(data)
            elif kind == "tables":
                items = [
                    {"table": name, "source_table": data.schema(name)["source_table"]}
                    for name in data.metadata["tables"]
                ]
            else:
                raise ValueError(
                    "WALS catalog kind must be datasets, variables, languages, chapters, topics, attachments or tables"
                )
        elif database == "grambank":
            if dataset_id is not None or society_collection_id is not None:
                raise ValueError("Grambank has no dataset/collection selectors")
            if kind == "variables":
                items = data.variables(query)
            elif kind == "languages":
                items = list(
                    data.languages(
                        columns=["language_id", "name", "glottocode", "level"]
                    )
                )
            elif kind == "datasets":
                items = [_grambank_dataset(data)]
            elif kind == "attachments":
                items = _attachments(data)
            elif kind == "tables":
                items = [
                    {"table": name, "source_table": data.schema(name)["source_table"]}
                    for name in data.metadata["tables"]
                ]
            else:
                raise ValueError(
                    "Grambank kind must be datasets, variables, languages, attachments or tables"
                )
        elif kind == "variables":
            values = data.variables(query, dataset_id, society_collection_id)
            fields = [
                "variable_id",
                "name",
                "dataset_id",
                "source_type",
                "unit",
                "category",
            ]
            items = [{key: row[key] for key in fields if key in row} for row in values]
        elif kind == "datasets":
            if society_collection_id is not None:
                raise ValueError("Use dataset_id to select a dataset catalog entry")
            values = data.datasets()
            if dataset_id is not None:
                values = [r for r in values if r["contribution_id"] == dataset_id]
            fields = ["contribution_id", "name", "society_count", "variable_count"]
            items = [{key: row[key] for key in fields} for row in values]
        elif kind == "societies":
            if dataset_id is not None:
                raise ValueError("Use society_collection_id for the society catalog")
            values = data.societies(
                collection_ids=None
                if society_collection_id is None
                else [society_collection_id],
                columns=["society_id", "name", "society_collection_id", "glottocode"],
            )
            items = list(values)
        elif kind == "attachments":
            if dataset_id is not None or society_collection_id is not None:
                raise ValueError(
                    "Attachment catalog has no dataset/collection filter; use data_read"
                )
            items = list(data.table("media"))
        elif kind == "tables":
            if dataset_id is not None or society_collection_id is not None:
                raise ValueError("Table catalog has no dataset/collection filter")
            items = [
                {"table": name, "source_table": data.schema(name)["source_table"]}
                for name in data.metadata["tables"]
            ]
        else:
            raise ValueError(
                "kind must be datasets, variables, societies, attachments or tables"
            )
        if query and kind != "variables":
            items = [
                row
                for row in items
                if query.casefold()
                in json.dumps(json_safe(row), ensure_ascii=False).casefold()
            ]
        total = len(items)
        next_offset = offset + limit if offset + limit < total else None
        return json_safe(
            {
                "ok": True,
                "items": items[offset : offset + limit],
                "total": total,
                "next_offset": next_offset,
                "query": request,
                "source": _source(data),
                "read_again": {
                    "tool": "data_catalog",
                    "arguments": _next_query(request, next_offset),
                }
                if next_offset is not None
                else None,
                "details": (
                    {
                        "tool": "data_read",
                        "database": database,
                        "form": "table",
                        "table": "media",
                        "filter_field": "media_id",
                    }
                    if kind == "attachments" and database == "dplace"
                    else {
                        "database": database,
                        "read": "Read the resolved local file path; for directories list files and read the desired file.",
                    }
                    if kind == "attachments"
                    else {
                        "tool": "data_describe",
                        "database": database,
                        "kind": {
                            "variables": "variable",
                            "datasets": "dataset",
                            "societies": "society",
                            "languages": "language",
                            "tables": "table",
                            "chapters": "chapter",
                            "topics": "topic",
                            "areas": "area",
                            "nodes": "node",
                            "roots": "node",
                            "trees": "tree",
                            "taxa": "language",
                        }[kind],
                        "identifier_field": {
                            "variables": "variable_id",
                            "datasets": "dataset_id"
                            if database != "dplace"
                            else "contribution_id",
                            "societies": "society_id",
                            "languages": "language_id",
                            "tables": "table",
                            "chapters": "chapter_id",
                            "topics": "topic_id",
                            "areas": "Area",
                            "nodes": "glottocode",
                            "roots": "glottocode",
                            "trees": "tree_id",
                            "taxa": "language_id",
                        }[kind],
                    }
                ),
            }
        )


def data_describe(
    database="dplace",
    kind="variable",
    identifier=None,
    *,
    include_excluded=False,
    profile_id=None,
    root=None,
    path=None,
):
    """Read complete definitions or source/table metadata, without shortening text."""
    if kind in {"measurement", "document", "section"}:
        if include_excluded or profile_id is not None:
            raise ValueError("include_excluded/profile_id do not apply to discovery")
        return discovery_tools.describe(database, kind, identifier, root=root, path=path)
    if database == "language-society":
        return pairing_tools.describe(kind, identifier, include_excluded,
            profile_id=profile_id, root=root, path=path)
    if profile_id is not None:
        raise ValueError("profile_id requires database=language-society")
    if database in ASSOCIATIONS:
        return ASSOCIATIONS[database].describe(
            kind, identifier, include_excluded, root=root, path=path
        )
    if include_excluded:
        raise ValueError("include_excluded requires database=language-references")
    if database not in DATABASES:
        raise ValueError("Choose dplace, grambank, wals, autotyp, glottolog or edge")
    with open_database(database, root=root, path=path) as data:
        if kind != "source" and not identifier:
            raise ValueError(
                "identifier is required for variable, dataset, society, language or table"
            )
        if database in SUPPLEMENTAL:
            if kind == "source":
                value = {
                    **data.metadata["source"],
                    "resolved_attachments": _attachments(data),
                }
            elif kind == "table":
                value = data.schema(identifier)
            elif kind == "dataset" and identifier == database:
                value = _supplemental_dataset(data)
            elif kind == "language" and database in {"autotyp", "edge"}:
                value = next(data.languages(language_ids=[identifier]), None)
            elif kind == "area" and database == "autotyp":
                value = next(data.table("areas", filters={"Area": identifier}), None)
            elif kind == "node" and database == "glottolog":
                value = data.node(identifier)
            elif kind == "tree" and database == "edge":
                value = next(data.table("trees", filters={"tree_id": identifier}), None)
            else:
                raise ValueError(
                    f"{database} does not support describe kind={kind}; use source/table or its source-specific objects"
                )
            if value is None:
                raise KeyError(f"Unknown {kind}: {identifier}")
        elif kind == "variable":
            value = data.describe(identifier)
        elif kind == "chapter" and database == "wals":
            value = data.chapter(identifier)
        elif kind == "topic" and database == "wals":
            value = next(data.table("topics", filters={"topic_id": identifier}), None)
            if value is None:
                raise KeyError(f"Unknown topic: {identifier}")
        elif kind == "dataset" and database == "wals":
            if identifier != "wals":
                raise KeyError(f"Unknown dataset: {identifier}")
            value = _wals_dataset(data)
        elif kind == "dataset" and database == "grambank":
            if identifier != "grambank":
                raise KeyError(f"Unknown dataset: {identifier}")
            value = _grambank_dataset(data)
        elif kind == "language" and database in {"grambank", "wals"}:
            value = next(data.languages(language_ids=[identifier]), None)
            if value is None:
                raise KeyError(f"Unknown language: {identifier}")
        elif kind in {"dataset", "society"}:
            table, field = (
                ("datasets", "contribution_id")
                if kind == "dataset"
                else ("societies", "society_id")
            )
            value = next(data.table(table, filters={field: identifier}), None)
            if value is None:
                raise KeyError(f"Unknown {kind}: {identifier}")
        elif kind == "table":
            value = data.schema(identifier)
        elif kind == "source":
            value = (
                {**data.metadata["source"], "resolved_attachments": _attachments(data)}
                if database in {"grambank", "wals"}
                else data.metadata["source"]
            )
        else:
            raise ValueError(
                "kind must be variable, dataset, society, language, table or source"
            )
        return json_safe(
            {"ok": True, "data": value, "source": _source(data), "encoding": ENCODING}
        )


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


def _data_rows(data, query):
    if query["form"] == "discovery":
        return discovery_tools.rows(data, query)
    if data.database in ASSOCIATIONS:
        return ASSOCIATIONS[data.database].rows(data, query)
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
        names = available if selected is None else selected
        if not names or set(names) - set(available):
            raise ValueError(f"Select columns from {available}")
        definitions = [
            {"field": name, "datatype": "string"} for name in names if name in identity
        ]
        definitions += [
            {"field": col["variable_id"], **col}
            for col in result["columns"]
            if col["variable_id"] in names
        ]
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
        return rows, _columns(data, query["table"], selected, raw=query["raw"]), {}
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
            data.node(query["node_id"])
            rows = data.ancestors(query["node_id"])
        else:
            subtree = data.subtree(
                query["node_id"], include_ancestors=query["include_ancestors"]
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
        result = data.tree(query["tree_id"], language_ids=query["language_ids"])
        rows = result["nodes"]
        details = {
            "tree": result["tree"],
            "population": "Original source tree nodes, including all selected tip-to-global-root paths; branch lengths and unary nodes retained",
        }
    else:
        raise ValueError(
            f"{database} does not support form={form}; use table, Glottolog ancestry/subtree or EDGE tree"
        )
    names = query["columns"] if query["columns"] is not None else _node_columns(data)
    definitions = _columns(data, "nodes", names)
    return ({name: row[name] for name in names} for row in rows), definitions, details


def _export_paths(data, output_path, root):
    if not output_path:
        raise ValueError(
            "output_path is required for export; choose a consumer work directory"
        )
    destination = Path(output_path).expanduser().absolute()
    metadata = destination.with_name(destination.name + ".metadata.json")
    protected = [data.path.parent, Path(__file__).resolve().parent.parent]
    if root is not None:
        protected.append(Path(root).expanduser().resolve())
    if data.database in ASSOCIATIONS:
        protected.extend(ASSOCIATIONS[data.database].protected_paths(data))
    else:
        source_path = (
            data.path.parent / data.metadata["source"]["metadata_path"]
        ).resolve()
        source_root = next(
            (
                parent
                for parent in source_path.parents
                if (parent / "pyproject.toml").is_file()
            ),
            source_path.parent,
        )
        protected.append(source_root)
        for key in ("upstream_path", "upstream"):
            relative = data.metadata["source"].get(key)
            if relative:
                protected.append((data.path.parent / relative).resolve())
        for relative in (
            data.metadata["source"].get("attachments", {}).values()
            if data.database in SUPPLEMENTAL
            else []
        ):
            attachment = (data.path.parent / relative).resolve()
            protected.append(attachment if attachment.is_dir() else attachment.parent)
    for target in (destination, metadata):
        if any(
            target.resolve().is_relative_to(parent.resolve()) for parent in protected
        ):
            raise ValueError(
                "Export outside source, prepared and research-data project directories"
            )
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Export target already exists: {target}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination, metadata


def _csv_cell(value):
    if value is None:
        return "\\N"
    if isinstance(value, (bool, list, dict)):
        return json.dumps(json_safe(value), ensure_ascii=False, allow_nan=False)
    text = str(value)
    return "\\" + text if text.startswith("\\") else text


def data_read(
    database="dplace",
    form="long",
    variable_ids=None,
    collection_ids=None,
    society_ids=None,
    table=None,
    columns=None,
    filters=None,
    representation="auto",
    raw=False,
    mode="overview",
    offset=0,
    limit=20,
    output_path=None,
    output_format="jsonl",
    language_ids=None,
    node_id=None,
    tree_id=None,
    include_ancestors=True,
    source=None,
    object_ids=None,
    reference_ids=None,
    include_excluded=False,
    profile_id=None,
    side=None,
    language_object_ids=None,
    society_object_ids=None,
    state=None,
    discovery_kind=None,
    variable_id=None,
    document_id=None,
    query=None,
    dataset_id=None,
    *,
    root=None,
    path=None,
):
    """Read an overview, explicit page, full selection or a code-readable export."""
    _page(offset, limit)
    if mode not in {"overview", "preview", "full", "export"}:
        raise ValueError("mode must be overview, preview, full or export")
    if mode != "preview" and offset:
        raise ValueError(
            "offset is for preview pages; full/export always contain the whole selection"
        )
    if mode != "export" and output_path is not None:
        raise ValueError("output_path requires mode=export")
    if output_format not in {"jsonl", "csv"}:
        raise ValueError("output_format must be jsonl or csv")
    search_query = query
    query = dict(
        database=database,
        profile_id=profile_id,
        side=side,
        language_object_ids=language_object_ids,
        society_object_ids=society_object_ids,
        state=state,
        source=source,
        object_ids=object_ids,
        reference_ids=reference_ids,
        include_excluded=include_excluded,
        form=form,
        variable_ids=variable_ids,
        collection_ids=collection_ids,
        society_ids=society_ids,
        language_ids=language_ids,
        node_id=node_id,
        tree_id=tree_id,
        include_ancestors=include_ancestors,
        table=table,
        columns=columns,
        filters=filters,
        representation=representation,
        raw=raw,
    )
    discovery_fields = dict(discovery_kind=discovery_kind, variable_id=variable_id,
        document_id=document_id, query=search_query, dataset_id=dataset_id)
    if form == "discovery":
        query.update(discovery_fields)
        discovery_tools.validate(query)
    elif any(value is not None for value in discovery_fields.values()):
        raise ValueError("discovery_kind/variable_id/document_id/query/dataset_id require form=discovery")
    if database != "language-society" and any(value is not None for value in
        (profile_id, side, language_object_ids, society_object_ids, state)):
        raise ValueError("profile_id/side/language_object_ids/society_object_ids/state require database=language-society")
    if database in {"grambank", "wals"} and (
        collection_ids is not None or society_ids is not None
    ):
        raise ValueError(
            "Grambank/WALS use language_ids, not collection_ids or society_ids"
        )
    if database == "dplace" and language_ids is not None:
        raise ValueError("D-PLACE uses society_ids, not language_ids")
    if database not in DATABASES:
        raise ValueError("Choose dplace, grambank, wals, autotyp, glottolog or edge")
    if database not in ASSOCIATIONS and (
        source is not None
        or object_ids is not None
        or reference_ids is not None
        or include_excluded
    ):
        raise ValueError(
            "source/object_ids/reference_ids/include_excluded require an association database (include_excluded only for language-references)"
        )
    opener = (
        discovery_tools.open_resource if form == "discovery" else
        ASSOCIATIONS[database].open_resource
        if database in ASSOCIATIONS
        else open_database
    )
    with opener(database, root=root, path=path) as data:
        if form == "discovery":
            query["mode"] = mode
        rows, definitions, details = _data_rows(data, query)
        result = {
            "ok": True,
            "columns": definitions,
            "query": query,
            "source": _source(data),
            "encoding": ENCODING,
            "read_again": {
                "tool": "data_read",
                "arguments": {**query, "mode": "preview", "offset": 0, "limit": limit},
            },
        }
        retained = []
        null_counts = Counter()
        row_count = 0
        source_missing_count = number_error_count = 0
        names = [col["field"] for col in definitions]
        temp_paths = []
        published = []
        stream = None
        try:
            if mode == "export":
                destination, sidecar = _export_paths(data, output_path, root)
                stream = tempfile.NamedTemporaryFile(
                    mode="w",
                    newline="",
                    encoding="utf-8",
                    dir=destination.parent,
                    delete=False,
                )
                temp_paths.append(Path(stream.name))
                writer = csv.writer(stream) if output_format == "csv" else None
                if writer:
                    writer.writerow(names)
            for row in rows:
                for name, value in row.items():
                    if value is None:
                        null_counts[name] += 1
                source_missing_count += int(bool(row.get("source_missing")))
                number_error_count += int(bool(row.get("number_error")))
                if mode == "full" or (
                    mode == "preview" and offset <= row_count < offset + limit
                ):
                    retained.append(row)
                elif mode == "export":
                    if writer:
                        writer.writerow([_csv_cell(row.get(name)) for name in names])
                    else:
                        stream.write(
                            json.dumps(
                                json_safe(row), ensure_ascii=False, allow_nan=False
                            )
                            + "\n"
                        )
                row_count += 1
            summary = {
                "count_unit": (
                    "WALS language object; classification nodes excluded"
                    if database == "wals"
                    else "published language object (including dialect and family records)"
                    if database == "grambank"
                    else "society"
                )
                if form == "wide"
                else "observation"
                if form == "long"
                else "table_row",
                "null_cells": {name: null_counts[name] for name in names},
                "raw_cells": raw,
                "missingness": (
                    "Nulls denote absent optional association metadata or no branch "
                    "for group/independent references, not missing measurements"
                )
                if database == "language-references"
                else "Source nulls are not decoded in raw table reads"
                if raw
                else "JSON null counts; source_missing identifies source-declared nulls when selected; use coverage to distinguish unknown and unrecorded objects"
                if database in {"grambank", "wals"}
                else "JSON null counts; source_missing and number_error distinguish causes when selected",
                **details,
            }
            if "source_missing" in names:
                summary["source_missing_rows"] = source_missing_count
            if "number_error" in names:
                summary["number_error_rows"] = number_error_count
            result.update(row_count=row_count, summary=summary)
            if mode in {"preview", "full"}:
                result["rows"] = retained
            if mode == "preview":
                result["next_offset"] = (
                    offset + limit if offset + limit < row_count else None
                )
                if result["next_offset"] is None:
                    result["read_again"] = None
                else:
                    result["read_again"]["arguments"]["offset"] = result["next_offset"]
            if mode in {"full", "export"}:
                result["read_again"] = None
            if mode == "export":
                stream.close()
                stream = None
                result["artifact"] = {
                    "path": str(destination),
                    "format": output_format,
                    "metadata_path": str(sidecar),
                }
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=destination.parent, delete=False
                ) as metadata_file:
                    temp_paths.append(Path(metadata_file.name))
                    json.dump(
                        json_safe(result),
                        metadata_file,
                        ensure_ascii=False,
                        indent=2,
                        allow_nan=False,
                    )
                # Hard links publish without replacing an existing consumer file.
                for temporary, target in zip(
                    temp_paths, (destination, sidecar), strict=True
                ):
                    os.link(temporary, target)
                    published.append(target)
            return json_safe(result)
        except BaseException:
            for target in published:
                target.unlink()
            raise
        finally:
            if stream is not None:
                stream.close()
            for temporary in temp_paths:
                temporary.unlink(missing_ok=True)


def call_tool(name: str, arguments: dict, *, root=None, path=None) -> dict:
    """Dispatch host tool calls, returning actionable expected errors only."""
    functions = {
        "data_catalog": data_catalog,
        "data_describe": data_describe,
        "data_read": data_read,
    }
    function = functions.get(name)
    if function is None:
        return {
            "ok": False,
            "error": {"code": "invalid_request", "message": f"Unknown tool {name}"},
        }
    if not isinstance(arguments, dict) or set(arguments) & {"root", "path"}:
        return {
            "ok": False,
            "error": {
                "code": "invalid_request",
                "message": "Pass a JSON argument object; root/path are host configuration",
            },
        }
    error = next(_VALIDATORS[name].iter_errors(arguments), None)
    if error is not None:
        location = ".".join(map(str, error.absolute_path)) or "arguments"
        return {
            "ok": False,
            "error": {
                "code": "invalid_request",
                "message": f"{location}: {error.message}",
            },
        }
    try:
        return function(**arguments, root=root, path=path)
    except DuplicateObservationError as error:
        return {
            "ok": False,
            "error": {
                "code": "duplicate_observations",
                "message": str(error),
                "conflicts": error.conflicts,
            },
            "read_again": {
                "tool": "data_read",
                "arguments": {
                    "database": arguments.get("database", "dplace"),
                    "form": "long",
                    **error.query,
                    "mode": "preview",
                },
            },
        }
    except (ValueError, KeyError) as error:
        return {
            "ok": False,
            "error": {"code": "invalid_request", "message": str(error)},
        }
    except FileExistsError as error:
        return {"ok": False, "error": {"code": "output_exists", "message": str(error)}}
    except OSError as error:
        return {"ok": False, "error": {"code": "io_error", "message": str(error)}}
    except sqlite3.OperationalError as error:
        if "unable to open database" not in str(error):
            raise
        return {
            "ok": False,
            "error": {
                "code": "unavailable",
                "message": "Prepared data could not be opened; check the host data path",
            },
        }


# Plain function definitions for native tool registration; no transport or agent loop.
_STRING = {"type": "string"}
_STRINGS = {"type": "array", "items": _STRING}
_NULL_STRING = {"type": ["string", "null"]}
_NULL_STRINGS = {"type": ["array", "null"], "items": _STRING}
_BASE = {"database": {"type": "string", "enum": sorted(DATABASES), "default": "dplace"}}
_PAGE = {
    "offset": {"type": "integer", "minimum": 0, "default": 0},
    "limit": {"type": "integer", "minimum": 1, "default": 20},
}
_QUERY_FIELDS = {
    "source": _NULL_STRING,
    "profile_id": _NULL_STRING,
    "side": {"type": ["string", "null"], "enum": ["language", "society", None]},
    "language_object_ids": _NULL_STRINGS,
    "society_object_ids": _NULL_STRINGS,
    "state": _NULL_STRING,
    "object_ids": _NULL_STRINGS,
    "reference_ids": _NULL_STRINGS,
    "include_excluded": {"type": "boolean", "default": False},
    "variable_ids": _NULL_STRINGS,
    "collection_ids": _NULL_STRINGS,
    "society_ids": _NULL_STRINGS,
    "language_ids": {
        **_NULL_STRINGS,
        "description": "Source IDs: Grambank published language object IDs (including dialect/family); WALS IDs such as eng (classification nodes excluded). Rejected for D-PLACE.",
    },
    "node_id": _NULL_STRING,
    "tree_id": _NULL_STRING,
    "include_ancestors": {"type": "boolean", "default": True},
    "table": _NULL_STRING,
    "columns": _NULL_STRINGS,
    "filters": {
        "type": ["object", "null"],
        "additionalProperties": {
            "anyOf": [
                {"type": ["string", "number", "boolean", "null"]},
                {
                    "type": "array",
                    "items": {"type": ["string", "number", "boolean", "null"]},
                },
            ]
        },
    },
    "representation": {
        "anyOf": [
            {"type": "string", "enum": ["auto", "number", "code", "label", "raw"]},
            {
                "type": "object",
                "additionalProperties": {
                    "enum": ["auto", "number", "code", "label", "raw"]
                },
            },
        ]
    },
    "raw": {"type": "boolean", "default": False},
}
TOOL_DEFINITIONS = [
    {
        "name": "data_catalog",
        "description": "Discovery kinds measurements/documents/sections support D-PLACE, Grambank and WALS only; variable_id/document_id select explicit relations. language-society catalogs datasets, profiles (source/society_collection_id), objects (profile_id required, side optional). Profiles pair one language source with one society collection; dataset is not collection. geographic-areas catalogs datasets, objects (source/society_collection_id filters) and original AUTOTYP areas. Counts are source objects, not independent languages or research samples. language-references is a derived association resource, not a source database: datasets summarizes it; objects catalogs eligible namespaced objects (source/collection filters, include_excluded opt-in). Discover D-PLACE datasets/variables/societies, Grambank datasets/variables/languages or WALS variables/languages/chapters/topics, source attachments and tables. Grambank rejects dataset/collection filters. Dataset identifies measurement origin; society_collection_id identifies the societies coded. Results are explicitly paged; use data_describe for complete definitions. AUTOTYP provides languages/areas; Glottolog nodes/roots; EDGE trees/taxa. All provide datasets/tables/attachments. Search is local text, not semantic search.",
        "parameters": {
            "type": "object",
            "properties": {
                **_BASE,
                **_PAGE,
                "kind": {
                    "enum": [
                        "measurements",
                        "documents",
                        "sections",
                        "profiles",
                        "datasets",
                        "variables",
                        "societies",
                        "languages",
                        "attachments",
                        "tables",
                        "chapters",
                        "topics",
                        "areas",
                        "nodes",
                        "roots",
                        "trees",
                        "taxa",
                        "objects",
                    ],
                    "default": "datasets",
                },
                "variable_id": _NULL_STRING,
                "document_id": _NULL_STRING,
                "query": _NULL_STRING,
                "dataset_id": _NULL_STRING,
                "society_collection_id": _NULL_STRING,
                "source": _NULL_STRING,
                "profile_id": _NULL_STRING,
                "side": _NULL_STRING,
                "include_excluded": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "data_describe",
        "description": "Discovery kinds measurement/document/section read complete source definitions and codes or document text; measurement excludes shared chapter bodies. language-society describes source, method, profile (identifier=profile ID), object or match (profile_id and identifier required; match identifier is society object ID). For geographic-areas, describe source, method, object (namespaced ID; complete assignment with selected reference and exact ties), area (original Area label), or reference (autotyp:LID). include_excluded does not apply. For language-references, describe source (compact versions), method (scientific rules), object (namespaced ID; exclusions opt-in), or reference (exact reference ID). Read complete D-PLACE, Grambank or WALS definitions, codes, coverage and metadata; language is Grambank/WALS; WALS chapter reads return complete Markdown text and original file locations; society is D-PLACE-only. Source coding and coverage do not decide a research sample. Read table schemas for supplementary fields. kind=source provides original metadata and attachment location. AUTOTYP language/area, Glottolog node and EDGE tree describe source-specific metadata; tree does not return topology. All six databases expose table/source.",
        "parameters": {
            "type": "object",
            "properties": {
                **_BASE,
                "kind": {
                    "enum": [
                        "measurement",
                        "document",
                        "section",
                        "variable",
                        "dataset",
                        "society",
                        "language",
                        "chapter",
                        "topic",
                        "area",
                        "node",
                        "tree",
                        "table",
                        "source",
                        "object",
                        "reference",
                        "profile",
                        "match",
                        "method",
                    ],
                    "default": "variable",
                },
                "identifier": _NULL_STRING,
                "profile_id": _NULL_STRING,
                "include_excluded": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "data_read",
        "description": "form=discovery requires discovery_kind=measurements/codes/documents/sections/links, supports explicit variable_id/document_id/query/dataset_id filters by kind, and preserves complete records in full/export. Overview omits records and codebooks. language-society forms: profiles (source/collection_ids), objects (profile_id, side/object_ids), matches (profile_id, language_object_ids/society_object_ids/state), candidates (profile_id, language_object_ids/society_object_ids). Every society decision is retained; counts distinguish original objects, paired societies and distinct selected languages. Pairing has no EDGE, Area or measurement selection dependency. Overview omits edges; preview/full/export and columns supported. geographic-areas forms: objects (source/object_ids/collection_ids), reference_points (reference_ids=autotyp:LID), areas; columns supported. Original source coordinates, original AUTOTYP Area priority, nearest original point owns Area, exact ties use coordinate-local seeded point sampling. No Glottolog coordinate fill or eligibility restrictions; unassigned objects remain. Overview provides status and Area counts without object/reference records; full/export preserves complete selection. language-references forms: objects (source/object_ids/collection_ids/include_excluded), references (reference_ids or object selection), lineage/edge_matches/related_tips (node_id=Glottocode), phylogeny (reference_ids or object selection). Phylogeny tagged node/reference JSON records preserve root paths, original labels and native Decimal lengths; parent_id defines edges; group/independent references have no branch. Describe method for scientific rules. Read source data or assemble a wide table. Default overview returns counts/schema and an exact follow-up query. preview returns a page; full returns all selected rows; export writes complete JSONL/CSV and metadata into a consumer directory for code. Long defaults to identity/value/coding fields; request columns or table reads for all supplementary fields. Wide retains all selected objects, including missing values; multiple observations require explicit selection/aggregation. No collection filter means all collections, not automatic matching. Numeric parsing errors remain explicit. Read original text for exact precision. Grambank and WALS use source language_ids and categorical code IDs; auto resolves to code, number is unsupported. Grambank retains published dialect/family objects; WALS excludes classification nodes. Raw wide preserves source ? markers, so JSON null counts alone do not measure missingness. raw applies only to table reads. AUTOTYP/Glottolog/EDGE support table reads, not measurement long/wide/coverage. Glottolog ancestry/subtree requires node_id=Glottocode; subtree includes ancestral context by default. EDGE tree requires tree_id and accepts original Translate token language_ids, retaining global root paths. Tree forms output nodes with parent IDs; default overview omits node records, full/export returns every selected node. Explicit columns can include complete source text.",
        "parameters": {
            "type": "object",
            "properties": {
                **_BASE,
                **_PAGE,
                **_QUERY_FIELDS,
                "discovery_kind": {"type": ["string", "null"], "enum": [None, "measurements", "codes", "documents", "sections", "links"]},
                "variable_id": _NULL_STRING,
                "document_id": _NULL_STRING,
                "query": _NULL_STRING,
                "dataset_id": _NULL_STRING,
                "form": {
                    "enum": [
                        "discovery",
                        "profiles",
                        "matches",
                        "candidates",
                        "objects",
                        "reference_points",
                        "areas",
                        "references",
                        "lineage",
                        "edge_matches",
                        "related_tips",
                        "phylogeny",
                        "long",
                        "wide",
                        "table",
                        "coverage",
                        "ancestry",
                        "subtree",
                        "tree",
                    ],
                    "default": "long",
                },
                "mode": {
                    "enum": ["overview", "preview", "full", "export"],
                    "default": "overview",
                },
                "output_path": _NULL_STRING,
                "output_format": {"enum": ["jsonl", "csv"], "default": "jsonl"},
            },
            "additionalProperties": False,
        },
    },
]

_VALIDATORS = {
    item["name"]: Draft202012Validator(item["parameters"]) for item in TOOL_DEFINITIONS
}
