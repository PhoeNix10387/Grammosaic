"""Agent-facing data operations over the same read-only Python reader."""

from __future__ import annotations

import json
import sqlite3

from jsonschema import Draft202012Validator

from . import discovery_tools, pairing_tools
from .access import DuplicateObservationError, open_database
from .read_response import read_response
from .selection import MAX_SOURCE_ROW
from .source_catalog import table_row_metadata
from .source_rows import source_rows
from .source_tools import (
    ASSOCIATIONS,
    DATABASES,
    catalog_details,
    catalog_items,
    describe_object,
    protected_source_paths,
    resource_source,
    row_summary,
)
from .tool_response import ENCODING, continuation, json_safe, next_offset, validate_page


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
    validate_page(offset, limit)
    if kind in {"measurements", "documents", "sections"}:
        return discovery_tools.catalog(
            database,
            kind,
            query=query,
            dataset_id=dataset_id,
            variable_id=variable_id,
            document_id=document_id,
            offset=offset,
            limit=limit,
            unsupported={
                "society_collection_id": society_collection_id,
                "source": source,
                "include_excluded": include_excluded,
                "profile_id": profile_id,
                "side": side,
            },
            root=root,
            path=path,
        )
    if variable_id is not None or document_id is not None:
        raise ValueError("variable_id/document_id require a discovery catalog kind")
    request = {
        "database": database,
        "kind": kind,
        "query": query,
        "dataset_id": dataset_id,
        "society_collection_id": society_collection_id,
        "offset": offset,
        "limit": limit,
    }
    if database == "language-society":
        return pairing_tools.catalog(
            kind,
            query,
            dataset_id,
            society_collection_id,
            offset,
            limit,
            source,
            include_excluded,
            profile_id=profile_id,
            side=side,
            root=root,
            path=path,
        )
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
        raise ValueError(
            "source/include_excluded require an association database (include_excluded only for language-references)"
        )
    if database not in DATABASES:
        raise ValueError("Choose one of: " + ", ".join(sorted(DATABASES)))
    with open_database(database, root=root, path=path) as data:
        items = catalog_items(data, kind, query, dataset_id, society_collection_id)
        if query and kind != "variables":
            items = [
                row
                for row in items
                if query.casefold()
                in json.dumps(json_safe(row), ensure_ascii=False).casefold()
            ]
        total = len(items)
        following_offset = next_offset(offset, limit, total)
        page = items[offset : offset + limit]
        if kind == "tables":
            # Keep explanatory text out of source table search and pagination.
            for item in page:
                table = item["table"]
                item.update(table_row_metadata(database, table, data.metadata["tables"][table]))
        return json_safe(
            {
                "ok": True,
                "items": page,
                "total": total,
                "next_offset": following_offset,
                "query": request,
                "source": resource_source(data),
                "read_again": continuation("data_catalog", request, following_offset),
                "details": catalog_details(database, kind),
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
        return discovery_tools.describe(
            database, kind, identifier, root=root, path=path
        )
    if database == "language-society":
        return pairing_tools.describe(
            kind,
            identifier,
            include_excluded,
            profile_id=profile_id,
            root=root,
            path=path,
        )
    if profile_id is not None:
        raise ValueError("profile_id requires database=language-society")
    if database in ASSOCIATIONS:
        return ASSOCIATIONS[database].describe(
            kind, identifier, include_excluded, root=root, path=path
        )
    if include_excluded:
        raise ValueError("include_excluded requires database=language-references")
    if database not in DATABASES:
        raise ValueError("Choose one of: " + ", ".join(sorted(DATABASES)))
    with open_database(database, root=root, path=path) as data:
        value = describe_object(data, kind, identifier)
        return json_safe(
            {
                "ok": True,
                "data": value,
                "source": resource_source(data),
                "encoding": ENCODING,
            }
        )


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
    validate_page(offset, limit)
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
    query = {
        "database": database,
        "profile_id": profile_id,
        "side": side,
        "language_object_ids": language_object_ids,
        "society_object_ids": society_object_ids,
        "state": state,
        "source": source,
        "object_ids": object_ids,
        "reference_ids": reference_ids,
        "include_excluded": include_excluded,
        "form": form,
        "variable_ids": variable_ids,
        "collection_ids": collection_ids,
        "society_ids": society_ids,
        "language_ids": language_ids,
        "node_id": node_id,
        "tree_id": tree_id,
        "include_ancestors": include_ancestors,
        "table": table,
        "columns": columns,
        "filters": filters,
        "representation": representation,
        "raw": raw,
    }
    discovery_fields = {
        "discovery_kind": discovery_kind,
        "variable_id": variable_id,
        "document_id": document_id,
        "query": search_query,
        "dataset_id": dataset_id,
    }
    if form == "discovery":
        query.update(discovery_fields)
        discovery_tools.validate(query)
    elif any(value is not None for value in discovery_fields.values()):
        raise ValueError(
            "discovery_kind/variable_id/document_id/query/dataset_id require form=discovery"
        )
    if database != "language-society" and any(
        value is not None
        for value in (profile_id, side, language_object_ids, society_object_ids, state)
    ):
        raise ValueError(
            "profile_id/side/language_object_ids/society_object_ids/state require database=language-society"
        )
    if database in {"grambank", "wals"} and (
        collection_ids is not None or society_ids is not None
    ):
        raise ValueError(
            "Grambank/WALS use language_ids, not collection_ids or society_ids"
        )
    if database == "dplace" and language_ids is not None:
        raise ValueError("D-PLACE uses society_ids, not language_ids")
    if database not in DATABASES:
        raise ValueError("Choose one of: " + ", ".join(sorted(DATABASES)))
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
        discovery_tools.open_resource
        if form == "discovery"
        else ASSOCIATIONS[database].open_resource
        if database in ASSOCIATIONS
        else open_database
    )
    with opener(database, root=root, path=path) as data:
        if form == "discovery":
            query["mode"] = mode
            rows, definitions, details = discovery_tools.rows(data, query)
        elif database in ASSOCIATIONS:
            rows, definitions, details = ASSOCIATIONS[database].rows(data, query)
        else:
            rows, definitions, details = source_rows(data, query)
        return read_response(
            rows,
            definitions,
            details,
            query,
            resource_source(data),
            row_summary(data, query),
            mode=mode,
            offset=offset,
            limit=limit,
            output_path=output_path,
            output_format=output_format,
            protected_paths=protected_source_paths(data, root=root, path=path),
        )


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
_SOURCE_ROW = {"type": "integer", "minimum": 1, "maximum": MAX_SOURCE_ROW}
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
    "columns": {
        "type": ["array", "null"],
        "items": {"type": "string", "minLength": 1},
        "minItems": 1,
        "uniqueItems": True,
        "description": "Distinct field names in output order. Omit for default fields. Discovery returns complete records.",
    },
    "filters": {
        "type": ["object", "null"],
        "properties": {
            "_source_row": {
                "anyOf": [_SOURCE_ROW, {"type": "array", "items": _SOURCE_ROW}],
                "description": "One-based original row numbers. Use integers only.",
            }
        },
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
                "discovery_kind": {
                    "type": ["string", "null"],
                    "enum": [
                        None,
                        "measurements",
                        "codes",
                        "documents",
                        "sections",
                        "links",
                    ],
                },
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
