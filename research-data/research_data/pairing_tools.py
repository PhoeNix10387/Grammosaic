"""Language–society pairing adapter for the three existing research tools."""

import json
from collections import Counter

from . import reference_tools
from .linking.language_society import open_language_society

FORMS = ("profiles", "objects", "matches", "candidates")
METHOD = {
    "method": "language_society_pairing",
    "rules": [
        (
            "Each profile pairs one original language source with one D-PLACE society "
            "collection; measurement datasets are not society collections."
        ),
        (
            "Original namespaced objects remain distinct. Every society retains a decision, "
            "including unmatched societies; paired societies and distinct selected language "
            "objects are different counts."
        ),
        (
            "Glottolog primary codes align original identities; exact code matches outrank "
            "language-to-dialect candidates. Nearest usable original points resolve "
            "multiple candidates; equal distances use a society-local seeded random choice. "
            "Unresolved coordinates remain explicit. Pairing uses original language "
            "identity and original geographic points. Candidate records retain point "
            "distances and selection decisions. EDGE, geographic Area and measurement "
            "values do not determine selection."
        ),
        (
            "Tie draws are seeded independently from the namespaced society object "
            "identity. Changing that identity can change an equal-distance winner; old "
            "selections are never forced into a new store."
        ),
        (
            "Profiles are computational associations, not independent languages or a "
            "scientifically selected research sample."
        ),
    ],
}


def open_resource(database=None, *, root=None, path=None):
    data = open_language_society(root=root, path=path)
    data.database = "language-society"
    return data


protected_paths = reference_tools.protected_paths


def source(data):
    return {
        "database": "language-society",
        "resource_kind": "association",
        "database_path": str(data.path),
        **{
            key: data.metadata[key]
            for key in (
                "format",
                "seed",
                "alignment_rule",
                "matching_rule",
                "identity_rule",
                "tie_seed_rule",
            )
            if key in data.metadata
        },
        "inputs": {
            name: {key: item.get("source", {}).get(key) for key in ("snapshot_commit", "version")}
            for name, item in data.metadata.get("inputs", {}).items()
        },
    }


def _required_profile(profile_id):
    if not profile_id:
        raise ValueError(
            "profile_id is required for language-society objects, matches and candidates"
        )


def catalog(
    kind,
    query,
    dataset_id,
    collection,
    offset,
    limit,
    source_filter,
    excluded,
    *,
    profile_id=None,
    side=None,
    **location,
):
    from .tools import json_safe

    if dataset_id is not None or excluded:
        raise ValueError("dataset_id/include_excluded do not apply to language-society")
    if kind != "profiles" and (source_filter is not None or collection is not None):
        raise ValueError("source/society_collection_id apply only to kind=profiles")
    if kind != "objects" and (profile_id is not None or side is not None):
        raise ValueError("profile_id/side apply only to kind=objects")
    if side not in (None, "language", "society"):
        raise ValueError("side must be language or society")
    with open_resource(**location) as data:
        if kind == "datasets":
            items = [
                dict(
                    dataset_id="language-society",
                    resource_kind="association",
                    forms=list(FORMS),
                    **data.summary(),
                )
            ]
        elif kind == "profiles":
            items = list(
                data.profiles(
                    language_source=source_filter,
                    collection_ids=None if collection is None else [collection],
                )
            )
        elif kind == "objects":
            _required_profile(profile_id)
            items = list(data.objects(profile_id, side=side))
        else:
            raise ValueError("language-society catalog supports datasets, profiles or objects")
        if query:
            items = [
                r
                for r in items
                if query.casefold() in json.dumps(json_safe(r), ensure_ascii=False).casefold()
            ]
        request = {
            "database": "language-society",
            "kind": kind,
            "query": query,
            "source": source_filter,
            "society_collection_id": collection,
            "profile_id": profile_id,
            "side": side,
            "offset": offset,
            "limit": limit,
        }
        next_offset = offset + limit if offset + limit < len(items) else None
        return json_safe(
            {
                "ok": True,
                "items": items[offset : offset + limit],
                "total": len(items),
                "next_offset": next_offset,
                "read_again": {
                    "tool": "data_catalog",
                    "arguments": {**request, "offset": next_offset},
                }
                if next_offset is not None
                else None,
                "details": {
                    "tool": "data_describe",
                    "database": "language-society",
                    "kind": {"profiles": "profile", "objects": "object"}.get(kind, "method"),
                    **(
                        {"identifier_field": "profile_id"}
                        if kind == "profiles"
                        else {"identifier_field": "object_id", "profile_id": profile_id}
                        if kind == "objects"
                        else {}
                    ),
                },
                "source": source(data),
                "query": request,
            }
        )


def describe(kind, identifier, excluded, *, profile_id=None, **location):
    from .tools import ENCODING, json_safe

    if excluded:
        raise ValueError("include_excluded does not apply to language-society")
    if kind not in {"object", "match"} and profile_id is not None:
        raise ValueError("profile_id applies only to kind=object or match; profile uses identifier")
    with open_resource(**location) as data:
        if kind in {"method", "source"}:
            if identifier is not None:
                raise ValueError("method/source do not take an identifier")
            value = (
                {
                    **METHOD,
                    **{
                        key: data.metadata[key]
                        for key in (
                            "seed",
                            "alignment_rule",
                            "matching_rule",
                            "identity_rule",
                            "tie_seed_rule",
                            "earth_radius_km",
                            "distance_tolerance_km",
                        )
                        if key in data.metadata
                    },
                }
                if kind == "method"
                else source(data)
            )
        elif kind == "profile":
            if not identifier:
                raise ValueError("identifier is required for profile")
            value = next((r for r in data.profiles() if r["profile_id"] == identifier), None)
            if value is None:
                raise KeyError(f"Unknown profile: {identifier}")
        elif kind in {"object", "match"}:
            _required_profile(profile_id)
            if not identifier:
                raise ValueError("identifier is required for object/match")
            value = (
                data.assignment(profile_id, identifier)
                if kind == "match"
                else next(
                    (r for r in data.objects(profile_id) if r["object_id"] == identifier),
                    None,
                )
            )
            if value is None:
                raise KeyError(f"Unknown object: {identifier}")
        else:
            raise ValueError(
                "language-society describe supports source, method, profile, object or match"
            )
        return json_safe({"ok": True, "data": value, "source": source(data), "encoding": ENCODING})


def rows(data, query):
    form = query["form"]
    if form not in FORMS:
        raise ValueError("language-society form must be " + ", ".join(FORMS))
    allowed = {
        "profiles": {"source", "collection_ids"},
        "objects": {"profile_id", "side", "object_ids"},
        "matches": {"profile_id", "language_object_ids", "society_object_ids", "state"},
        "candidates": {"profile_id", "language_object_ids", "society_object_ids"},
    }[form]
    for field in (
        "source",
        "collection_ids",
        "profile_id",
        "side",
        "object_ids",
        "language_object_ids",
        "society_object_ids",
        "state",
        "reference_ids",
        "variable_ids",
        "society_ids",
        "language_ids",
        "table",
        "filters",
        "tree_id",
        "node_id",
    ):
        if field not in allowed and query.get(field) is not None:
            raise ValueError(f"{field} does not apply to language-society form={form}")
    if (
        query["include_excluded"]
        or query["raw"]
        or query["representation"] != "auto"
        or not query["include_ancestors"]
    ):
        raise ValueError(
            "include_excluded/raw/representation/include_ancestors do not apply to language-society"
        )
    if form == "profiles":
        result = list(
            data.profiles(language_source=query["source"], collection_ids=query["collection_ids"])
        )
    else:
        _required_profile(query["profile_id"])
        if form == "objects":
            if query["side"] not in (None, "language", "society"):
                raise ValueError("side must be language or society")
            result = list(data.objects(query["profile_id"], side=query["side"]))
            if query["object_ids"] is not None:
                unknown = set(query["object_ids"]) - {r["object_id"] for r in result}
                if unknown:
                    raise KeyError(f"Unknown object IDs for profile/side: {sorted(unknown)}")
                result = [r for r in result if r["object_id"] in query["object_ids"]]
        else:
            filters = {key: query[key] for key in ("language_object_ids", "society_object_ids")}
            if form == "matches":
                filters["state"] = query["state"]
            result = list(getattr(data, form)(query["profile_id"], **filters))
    details = {
        "count_unit": {
            "profiles": "language-source and society-collection profile",
            "objects": "original source object",
            "matches": "society decision",
            "candidates": "candidate language–society edge",
        }[form],
        "method": METHOD["method"],
        "missingness": (
            "Unmatched societies retain explicit decisions; null selected language is not "
            "an excluded society."
        ),
    }
    if form == "objects":
        details["source_counts"] = dict(Counter(r["source"] for r in result))
        details["original_society_count"] = sum(r["source"] == "dplace" for r in result)
        details["original_language_count"] = sum(r["source"] != "dplace" for r in result)
        details["exclusion_reason_counts"] = dict(
            Counter(r.get("exclusion_reason") for r in result if r.get("exclusion_reason"))
        )
    if form == "candidates":
        details["selected_candidate_count"] = sum(bool(r.get("selected")) for r in result)
        details["relationship_counts"] = dict(Counter(r.get("relationship") for r in result))
    if form == "matches":
        details["state_counts"] = dict(Counter(r.get("state") for r in result))
        selected = [
            r.get("language_object_id") or r.get("selected_language_object_id") for r in result
        ]
        details["paired_society_count"] = sum(x is not None for x in selected)
        details["distinct_selected_language_count"] = len({x for x in selected if x is not None})
    bases = {
        "profiles": (
            "profile_id language_source collection_id original_language_count "
            "eligible_language_count society_count matched_society_count "
            "matched_language_count state_counts"
        ),
        "objects": (
            "object_id source source_id collection_id name glottocode glottolog_level "
            "latitude longitude xd_id eligible exclusion_reason language_level_glottocodes"
        ),
        "matches": (
            "profile_id society_object_id language_object_id state selected_candidate_id "
            "qualification distance_km tie_count"
        ),
        "candidates": (
            "candidate_id profile_id society_object_id language_object_id relationship "
            "eligible distance_km selected reason"
        ),
    }
    fields = list(dict.fromkeys([*bases[form].split(), *(key for row in result for key in row)]))
    if query["columns"] is not None:
        unknown = set(query["columns"]) - set(fields)
        if unknown:
            raise ValueError(f"Unknown language-society columns: {sorted(unknown)}")
        fields = list(dict.fromkeys(query["columns"]))
    columns = [
        {
            "field": key,
            "datatype": "number"
            if key.endswith("distance_km")
            else "boolean"
            if key in {"eligible", "selected"}
            else "integer"
            if key.endswith("_count")
            else "object"
            if key == "state_counts"
            else "array"
            if key == "language_level_glottocodes"
            else "decimal"
            if key in {"latitude", "longitude"}
            else "string",
        }
        for key in fields
    ]
    return ({key: row.get(key) for key in fields} for row in result), columns, details
