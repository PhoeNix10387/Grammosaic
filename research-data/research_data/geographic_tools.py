"""Geographic Area adapter for the existing research data tools."""

from collections import Counter

from . import reference_tools
from .linking.geographic_areas import SOURCES, open_geographic_areas

FORMS = ("objects", "reference_points", "areas")
METHOD = {
    "method": "geographic_area_association",
    "rules": [
        "Each namespaced source object retains its original coordinates; no Glottolog "
        "coordinate imputation or Glottocode merging is performed.",
        "Published AUTOTYP Area is retained even without valid coordinates. Otherwise the "
        "nearest original AUTOTYP point with a published Area supplies that point's own Area.",
        "Spherical distance is an approximate JSON number in km; original coordinates remain "
        "exact decimal text. Exact distance ties choose a reference point, not an Area or "
        "Glottocode: LID-sorted candidates are sampled with a fixed seed and "
        "canonical-coordinate-local random generator. Inferred assignments at equal "
        "coordinates share a choice; published AUTOTYP Areas remain unchanged.",
        "Objects without usable coordinates and without published Area remain present with "
        "null Area and an explicit assignment status. No scientific eligibility or "
        "research-sample restriction is applied.",
        "Counts refer to original source objects, not independent languages or a research "
        "sample. Different source objects can share coordinates, Glottocodes or Areas.",
    ],
}


def open_resource(database=None, *, root=None, path=None):
    data = open_geographic_areas(root=root, path=path)
    data.database = "geographic-areas"
    return data


def source(data):
    return {
        "database": "geographic-areas",
        "resource_kind": "association",
        "database_path": str(data.path),
        "format": data.metadata["format"],
        "seed": data.metadata["seed"],
        "rule": data.metadata["rule"],
        "inputs": {
            name: {
                "snapshot_commit": item["source"].get("snapshot_commit"),
                "version": item["source"].get("version")
                or item["source"].get("provenance", {}).get("version"),
            }
            for name, item in data.metadata["inputs"].items()
        },
    }


protected_paths = reference_tools.protected_paths


def _source_filter(value):
    if value is not None and value not in SOURCES:
        raise ValueError("source must be dplace, grambank, wals or autotyp")


def catalog(
    kind, query, dataset_id, collection, offset, limit, source_filter, excluded, **location
):
    from .tools import json_safe

    if dataset_id is not None or excluded:
        raise ValueError("dataset_id/include_excluded do not apply to geographic-areas")
    _source_filter(source_filter)
    with open_resource(**location) as data:
        if kind != "objects" and (source_filter is not None or collection is not None):
            raise ValueError("source/society_collection_id apply only to kind=objects")
        if kind == "datasets":
            items = [
                dict(
                    dataset_id="geographic-areas",
                    resource_kind="association",
                    forms=list(FORMS),
                    **data.summary(),
                )
            ]
        elif kind == "objects":
            items = list(data.objects(source_filter, collection_ids=collection))
        elif kind == "areas":
            items = [{"Area": row["Area"]} for row in data.areas()]
        else:
            raise ValueError("geographic-areas catalog supports datasets, objects or areas")
        if query:
            import json

            items = [
                r
                for r in items
                if query.casefold() in json.dumps(json_safe(r), ensure_ascii=False).casefold()
            ]
        request = dict(
            database="geographic-areas",
            kind=kind,
            query=query,
            source=source_filter,
            society_collection_id=collection,
            offset=offset,
            limit=limit,
        )
        total = len(items)
        next_offset = offset + limit if offset + limit < total else None
        return json_safe(
            dict(
                ok=True,
                items=items[offset : offset + limit],
                total=total,
                next_offset=next_offset,
                read_again={"tool": "data_catalog", "arguments": {**request, "offset": next_offset}}
                if next_offset is not None
                else None,
                details={
                    "tool": "data_describe",
                    "database": "geographic-areas",
                    "kind": {"objects": "object", "areas": "area"}.get(kind, "method"),
                    **(
                        {"identifier_field": "object_id"}
                        if kind == "objects"
                        else {"identifier_field": "Area"}
                        if kind == "areas"
                        else {}
                    ),
                },
                source=source(data),
                query=request,
            )
        )


def describe(kind, identifier, excluded, **location):
    from .tools import ENCODING, json_safe

    if excluded:
        raise ValueError("include_excluded does not apply to geographic-areas")
    with open_resource(**location) as data:
        if kind in {"source", "method"}:
            if identifier is not None:
                raise ValueError("source/method do not take an identifier")
            value = (
                {
                    **source(data),
                    "read_method": {
                        "tool": "data_describe",
                        "arguments": {"database": "geographic-areas", "kind": "method"},
                    },
                }
                if kind == "source"
                else {
                    **METHOD,
                    "seed": data.metadata["seed"],
                    "rule": data.metadata["rule"],
                    "earth_radius_km": data.metadata["earth_radius_km"],
                }
            )
        elif kind in {"object", "reference", "area"}:
            if not identifier:
                raise ValueError(
                    "identifier is required: namespaced object ID, autotyp:LID reference ID, "
                    "or original Area label"
                )
            if kind == "object":
                value = data.assignment(identifier)
            elif kind == "reference":
                value = next(data.reference_points([identifier]))
            else:
                value = next((r for r in data.areas() if r["Area"] == identifier), None)
                if value is None:
                    raise KeyError(f"Unknown Area: {identifier}")
        else:
            raise ValueError(
                "geographic-areas describe supports source, method, object, area or reference"
            )
        return json_safe(dict(ok=True, data=value, source=source(data), encoding=ENCODING))


def rows(data, query):
    form = query["form"]
    if form not in FORMS:
        raise ValueError("geographic-areas form must be " + ", ".join(FORMS))
    for field in (
        "variable_ids",
        "society_ids",
        "language_ids",
        "table",
        "filters",
        "tree_id",
        "node_id",
    ):
        if query[field] is not None:
            raise ValueError(f"{field} does not apply to geographic-areas")
    if (
        query["include_excluded"]
        or query["raw"]
        or query["representation"] != "auto"
        or not query["include_ancestors"]
    ):
        raise ValueError(
            "include_excluded/raw/representation/include_ancestors do not apply to geographic-areas"
        )
    _source_filter(query["source"])
    object_selection = any(query[k] is not None for k in ("source", "object_ids", "collection_ids"))
    if form != "objects" and object_selection:
        raise ValueError("source/object_ids/collection_ids apply only to form=objects")
    if form != "reference_points" and query["reference_ids"] is not None:
        raise ValueError("reference_ids applies only to form=reference_points")
    if query["object_ids"] is not None:
        unknown = set(query["object_ids"]) - {r["object_id"] for r in data.objects()}
        if unknown:
            raise KeyError(f"Unknown namespaced object IDs: {sorted(unknown)}")
    result = (
        list(data.objects(query["source"], query["object_ids"], query["collection_ids"]))
        if form == "objects"
        else list(data.reference_points(query["reference_ids"]))
        if form == "reference_points"
        else data.areas()
    )
    details = {
        "count_unit": {
            "objects": "source object",
            "reference_points": "original AUTOTYP reference point",
            "areas": "published AUTOTYP Area",
        }[form],
        "method": METHOD["method"],
        "missingness": "Null Area means no assignment; source objects are retained "
        "independently of language identity or research-sample selection.",
    }
    if form == "objects":
        details.update(
            assigned_count=sum(r["area"] is not None for r in result),
            unassigned_count=sum(r["area"] is None for r in result),
            assignment_method_counts=dict(Counter(r["assignment_method"] for r in result)),
            coordinate_status_counts=dict(Counter(r["coordinate_status"] for r in result)),
            area_counts=dict(Counter(r["area"] for r in result if r["area"] is not None)),
        )
    base = {
        "objects": "object_id source source_id collection_id name glottocode latitude longitude "
        "source_area area assignment_method coordinate_status reference_id distance_km tie_count",
        "reference_points": "reference_id source_id name glottocode latitude longitude area",
        "areas": "Area Definition",
    }
    fields = list(dict.fromkeys([*base[form].split(), *(k for r in result for k in r)]))
    selected = query["columns"]
    if selected is not None:
        unknown = set(selected) - set(fields)
        if unknown:
            raise ValueError(f"Unknown geographic-areas columns: {sorted(unknown)}")
        fields = list(dict.fromkeys(selected))
    columns = [
        {
            "field": k,
            "datatype": "decimal"
            if k in {"latitude", "longitude"}
            else "number"
            if k == "distance_km"
            else "integer"
            if k == "tie_count"
            else "string",
        }
        for k in fields
    ]
    return ({k: r.get(k) for k in fields} for r in result), columns, details
