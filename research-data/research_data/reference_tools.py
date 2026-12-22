"""Compact association adapters for the existing three data tools."""

from pathlib import Path

from .access import association_root
from .linking.language_references import open_language_references
from .source_catalog import OBJECT_SOURCES
from .tool_response import ENCODING, continuation, json_safe, next_offset

FORMS = (
    "objects",
    "references",
    "lineage",
    "edge_matches",
    "related_tips",
    "phylogeny",
)
METHOD = {
    "method": "language_reference_association",
    "rules": [
        "Source object IDs are namespaced; Glottocodes identify Glottolog languoids, "
        "while EDGE node IDs identify tree nodes. Neither is an interchangeable identity.",
        "D-PLACE uses each society's primary Glottocode. Its supplemental language-level "
        "list is preserved, never expanded into multiple society observations or used "
        "to guess a missing primary code.",
        "Glottolog dialects without their own EDGE leaf inherit their parent language "
        "reference and therefore have the same phylogenetic effect; this approximation "
        "ignores unresolved within-language divergence.",
        "For other missing leaves, candidates are original EDGE tips in the nearest "
        "represented Glottolog ancestor scope. Graft at their EDGE MRCA with the mean "
        "full candidate path length from that attachment. For one candidate, attach at "
        "its parent and retain the same terminal length. Different missing codes have "
        "separate terminal branches; identical codes share a reference.",
        "Original EDGE root paths, labels and native branch lengths remain intact; "
        "grafted nodes are explicit. No branch normalization or model fitting is performed.",
        "Group and independent references have no phylogenetic branch. Default analytic "
        "eligibility excludes missing/unresolved Glottocodes and Grambank cent2060, "
        "east2449, ocea1241, poly1242. This is separate from variable-specific "
        "complete-case selection.",
    ],
}


def open_resource(database=None, *, root=None, path=None):
    data = open_language_references(root=root, path=path)
    data.database = "language-references"
    return data


def source(data):
    return {
        "database": "language-references",
        "resource_kind": "association",
        "database_path": str(data.path),
        "format": data.metadata["format"],
        "tree_id": data.metadata["tree_id"],
        "inputs": {
            name: {
                "snapshot_commit": item["source"].get("snapshot_commit"),
                "version": item["source"].get("version")
                or item["source"].get("provenance", {}).get("version"),
            }
            for name, item in data.metadata["inputs"].items()
        },
    }


def protected_paths(data):
    # Metadata identifies the original build. Protect the current installation
    # even when an external consumer supplies the association file directly.
    root = association_root(data.path, data.database)
    paths = [] if root is None else [root]
    for name, item in data.metadata["inputs"].items():
        locations = {Path(item["path"]).resolve().parent}
        if root is not None:
            locations.add((root / "databases" / name / "prepared" / "data.sqlite").resolve().parent)
        for parent in locations:
            paths.append(parent)
            for key in ("metadata_path", "upstream", "upstream_path"):
                value = item["source"].get(key)
                if value:
                    target = (parent / value).resolve()
                    paths.append(target if target.is_dir() else target.parent)
            for value in item["source"].get("attachments", {}).values():
                target = (parent / value).resolve()
                paths.append(target if target.is_dir() else target.parent)
    if data.metadata.get("root"):
        paths.append(Path(data.metadata["root"]))
    return paths


def catalog(
    kind,
    query,
    dataset_id,
    collection,
    offset,
    limit,
    source_filter,
    excluded,
    **location,
):
    if dataset_id is not None:
        raise ValueError(
            "language-references has no dataset_id; "
            "use source and society_collection_id for objects"
        )
    with open_resource(**location) as data:
        if source_filter is not None and source_filter not in OBJECT_SOURCES:
            raise ValueError("source must be one of " + ", ".join(OBJECT_SOURCES))
        if kind == "datasets":
            if source_filter is not None or collection is not None or excluded:
                raise ValueError(
                    "source/collection/include_excluded require kind=objects"
                )
            items = [
                dict(
                    dataset_id="language-references",
                    resource_kind="association",
                    forms=list(FORMS),
                    **data.summary(),
                )
            ]
        elif kind == "objects":
            items = list(
                data.objects(
                    source_filter, collection_ids=collection, include_excluded=excluded
                )
            )
        else:
            raise ValueError("language-references catalog supports datasets or objects")
        if query:
            import json

            items = [
                r
                for r in items
                if query.casefold() in json.dumps(r, ensure_ascii=False).casefold()
            ]
        total = len(items)
        request = {
            "database": "language-references",
            "kind": kind,
            "query": query,
            "source": source_filter,
            "society_collection_id": collection,
            "include_excluded": excluded,
            "offset": offset,
            "limit": limit,
        }
        following_offset = next_offset(offset, limit, total)
        return json_safe(
            {
                "ok": True,
                "items": items[offset : offset + limit],
                "total": total,
                "next_offset": following_offset,
                "read_again": continuation("data_catalog", request, following_offset),
                "details": {
                    "tool": "data_describe",
                    "database": "language-references",
                    "kind": "object",
                    "identifier_field": "object_id",
                }
                if kind == "objects"
                else {
                    "tool": "data_describe",
                    "database": "language-references",
                    "kind": "method",
                },
                "source": source(data),
                "query": {
                    "database": "language-references",
                    "kind": kind,
                    "query": query,
                    "source": source_filter,
                    "society_collection_id": collection,
                    "include_excluded": excluded,
                    "offset": offset,
                    "limit": limit,
                },
            }
        )


def describe(kind, identifier, excluded, **location):
    with open_resource(**location) as data:
        if excluded and kind != "object":
            raise ValueError("include_excluded applies only to kind=object")
        if kind in {"source", "method"}:
            if identifier is not None:
                raise ValueError("source/method do not take an identifier")
            value = (
                {
                    **source(data),
                    "method": METHOD["method"],
                    "scientific_rules": (
                        "Native EDGE root paths and lengths; dialects inherit parent language; "
                        "missing leaves use mean candidate-path grafts; group/independent "
                        "references have no branch. No normalization or fitting."
                    ),
                    "read_method": {
                        "tool": "data_describe",
                        "arguments": {
                            "database": "language-references",
                            "kind": "method",
                        },
                    },
                }
                if kind == "source"
                else METHOD
            )
        elif kind in {"object", "reference"}:
            if not identifier:
                raise ValueError(
                    "identifier is required (namespaced object ID or exact reference ID)"
                )
            value = (
                next(
                    data.objects(object_ids=[identifier], include_excluded=excluded),
                    None,
                )
                if kind == "object"
                else next(data.references([identifier]), None)
            )
            if value is None:
                raise KeyError(
                    f"Unknown or excluded object: {identifier}; "
                    "use include_excluded=true to audit exclusions"
                )
        else:
            raise ValueError(
                "language-references describe supports source, method, object or reference"
            )
        return json_safe(
            {"ok": True, "data": value, "source": source(data), "encoding": ENCODING}
        )


def rows(data, query):
    form = query["form"]
    if form not in FORMS:
        raise ValueError("language-references form must be " + ", ".join(FORMS))
    for field in (
        "variable_ids",
        "society_ids",
        "language_ids",
        "table",
        "filters",
        "tree_id",
        "columns",
    ):
        if query[field] is not None:
            raise ValueError(
                f"{field} is unsupported for language-references; "
                "use source/object_ids/reference_ids, collection_ids, or node_id"
            )
    if (
        query["raw"]
        or query["representation"] != "auto"
        or not query["include_ancestors"]
    ):
        raise ValueError(
            "raw/representation/include_ancestors do not apply to language-references"
        )
    if query["source"] is not None and query["source"] not in OBJECT_SOURCES:
        raise ValueError("source must be one of " + ", ".join(OBJECT_SOURCES))
    if query["object_ids"] is not None:
        known = {r["object_id"] for r in data.objects(include_excluded=True)}
        unknown = set(query["object_ids"]) - known
        if unknown:
            raise KeyError(f"Unknown namespaced object IDs: {sorted(unknown)}")
    object_selection = (
        any(query[k] is not None for k in ("source", "object_ids", "collection_ids"))
        or query["include_excluded"]
    )
    refs = query["reference_ids"]
    details = {
        "count_unit": {
            "objects": "source object",
            "references": "phylogenetic reference",
            "lineage": "Glottolog classification node",
            "edge_matches": "original EDGE leaf",
            "related_tips": "candidate EDGE leaf",
            "phylogeny": "tagged node or reference",
        }[form],
        "method": "language_reference_association",
    }
    if form in {"lineage", "edge_matches", "related_tips"}:
        if not query["node_id"] or object_selection or refs is not None:
            raise ValueError(
                f"{form} requires node_id=Glottocode and rejects object/reference selectors"
            )
        data.lineage(query["node_id"])
        result = list(getattr(data, form)(query["node_id"]))
    else:
        if query["node_id"] is not None:
            raise ValueError("node_id applies to lineage, edge_matches or related_tips")
        if form == "objects":
            if refs is not None:
                raise ValueError(
                    "reference_ids applies to references or phylogeny; objects use object_ids"
                )
            result = list(
                data.objects(
                    query["source"],
                    query["object_ids"],
                    query["collection_ids"],
                    query["include_excluded"],
                )
            )
        else:
            if object_selection and refs is not None:
                raise ValueError("Choose reference_ids or object selectors, not both")
            if object_selection:
                refs = sorted(
                    {
                        r["reference_id"]
                        for r in data.objects(
                            query["source"],
                            query["object_ids"],
                            query["collection_ids"],
                            query["include_excluded"],
                        )
                        if r["reference_id"] is not None
                    }
                )
            if form == "phylogeny" and refs is None:
                refs = sorted({r["reference_id"] for r in data.objects()})
            selected = list(data.references(refs))
            if form == "references":
                result = selected
            else:
                tree = data.phylogeny(refs)
                result = [
                    {
                        "record_type": "node",
                        "record": {**node, "synthetic": node.get("synthetic", False)},
                    }
                    for node in tree["nodes"]
                ]
                result.extend(
                    {"record_type": "reference", "record": ref} for ref in selected
                )
                details.update(
                    count_unit="tagged node or reference",
                    tree_id=data.metadata["tree_id"],
                    root_id=tree["tree"]["root_id"],
                    selected_node_count=tree["selected_node_count"],
                    selected_leaf_count=tree["selected_leaf_count"],
                    selected_reference_count=len(selected),
                    branch_lengths="native EDGE units; unnormalized",
                )
    if form == "phylogeny":
        columns = [
            {"field": "record_type", "datatype": "string"},
            {"field": "record", "datatype": "json"},
        ]
    else:
        base_fields = {
            "objects": (
                "object_id source source_id collection_id name glottocode source_level "
                "glottolog_level glottolog_name glottolog_root_id eligible exclusion_reason "
                "reference_id match_kind inherited_from language_level_glottocodes"
            ),
            "references": (
                "reference_id glottocode kind node_id parent_id branch_length "
                "candidate_scope_glottocode inherited_from method attachment_rule candidate_count"
            ),
            "lineage": "glottocode name level parent_id root_id ancestors",
            "edge_matches": "tree_id node_id language_id source_label glottocode",
            "related_tips": (
                "tree_id node_id language_id source_label glottocode distance_to_attachment"
            ),
        }
        fields = list(
            dict.fromkeys(
                [*base_fields[form].split(), *(key for row in result for key in row)]
            )
        )
        columns = [
            {
                "field": key,
                "datatype": "json"
                if key in {"ancestors", "language_level_glottocodes"}
                or any(isinstance(r.get(key), (dict, list)) for r in result)
                else "decimal"
                if key in {"branch_length", "distance_to_attachment"}
                else "boolean"
                if key == "eligible"
                else "integer"
                if key == "candidate_count"
                else "string",
            }
            for key in fields
        ]
    return iter(result), columns, details
