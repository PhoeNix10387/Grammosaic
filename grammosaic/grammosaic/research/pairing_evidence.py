"""Read source evidence alongside a fixed language–society assignment."""

from contextlib import ExitStack
from math import asin, cos, dist, radians, sin
from pathlib import Path

from research_data.access import open_database
from research_data.linking.geographic_areas import open_geographic_areas
from research_data.linking.language_society import EARTH_RADIUS_KM, open_language_society
from research_data.observation_context import society_context
from research_data.tool_response import json_safe, next_offset, validate_page

MAX_CANDIDATES_PER_PAGE = 100


def _matching_source(stack, root, inputs, source):
    expected = inputs.get(source, {}).get("source")
    path = root / "databases" / source / "prepared" / "data.sqlite"
    if not expected or not path.is_file():
        return None
    reader = stack.enter_context(open_database(source, path=path))
    if reader.metadata["source"] == expected:
        return reader
    return None


def _point(obj):
    try:
        latitude, longitude = (float(obj[field]) for field in ("latitude", "longitude"))
    except (TypeError, ValueError, OverflowError):
        return None
    if (
        abs(latitude) <= 90
        and abs(longitude) <= 180
        and not any(isinstance(obj[field], bool) for field in ("latitude", "longitude"))
    ):
        return obj["latitude"], obj["longitude"]
    return None


def _point_distance(first, second, earth_radius_km):
    if first is None or second is None:
        return None

    def sphere(point):
        lat, lon = map(radians, map(float, point))
        return cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat)

    return 2 * earth_radius_km * asin(min(1, dist(sphere(first), sphere(second)) / 2))


def _lineage(node):
    return [*node["ancestors"], node["glottocode"]] if node else []


def _classification(first, second):
    first_path, second_path = _lineage(first), _lineage(second)
    common = [left for left, right in zip(first_path, second_path, strict=False) if left == right]
    return {
        "authority": "glottolog",
        "status": (
            "unknown"
            if not first_path or not second_path
            else "shared_ancestor"
            if common
            else "different_classification_roots"
        ),
        "closest_common_glottocode": common[-1] if common else None,
        "classification_edge_distance": (
            len(first_path) + len(second_path) - 2 * len(common) if common else None
        ),
    }


def _area_assignments(stack, root, inputs, keys):
    """Never transfer a society's assigned region to the language, or vice versa."""
    path = Path(root) / "associations" / "geographic-areas" / "prepared" / "data.sqlite"
    if not path.is_file():
        return {}
    atlas = stack.enter_context(open_geographic_areas(path=path))
    sources = atlas.metadata["inputs"]
    matching_sources = {
        source for source in inputs.keys() & sources.keys()
        if inputs[source]["source"] == sources[source]["source"]
    }
    compatible = [key for key in keys if key.partition(":")[0] in matching_sources]
    return {
        row["object_id"]: {
            "authority": "geographic-areas",
            "reference": "autotyp",
            "rule": atlas.metadata["rule"],
            "coordinate_endpoint": row["object_id"],
            **{
                k: row.get(k)
                for k in (
                    "area",
                    "source_area",
                    "assignment_method",
                    "coordinate_status",
                    "reference_id",
                    "distance_km",
                    "tie_count",
                )
            },
        }
        for row in atlas.objects(object_ids=sorted(compatible))
    }


def _endpoint(obj, node, areas, *, time_value=None, time_field=None):
    point = _point(obj)
    return {
        **obj,
        "classification": {
            "authority": "glottolog",
            "level": node["level"] if node else None,
            "root_glottocode": node["root_id"] if node else None,
            "lineage_glottocodes": _lineage(node),
        },
        "place": {
            "authority": obj["source"],
            "status": "published_point" if point else "unknown",
            "latitude": point[0] if point else None,
            "longitude": point[1] if point else None,
        },
        "area_assignment": areas.get(obj["object_id"]),
        "time": {
            "authority": obj["source"],
            "status": "published_focal_year" if time_value is not None else "unknown",
            "field": time_field,
            "value": time_value,
        },
    }


def read_pairing_evidence(
    root: str | Path,
    profile_id: str,
    society_object_id: str,
    *,
    language_object_ids: list[str] | None = None,
    chosen_language_key: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict:
    """Page recorded candidates or inspect specified language objects in a profile.

    A requested language without a recorded edge is an unrecorded alternative.
    The fixed decision always comes from the association store. Classification
    edge counts are steps through the source hierarchy, without time calibration.
    """
    validate_page(offset, limit)
    if limit > MAX_CANDIDATES_PER_PAGE:
        raise ValueError(f"limit must be at most {MAX_CANDIDATES_PER_PAGE}")
    if language_object_ids is not None and (
        not isinstance(language_object_ids, list)
        or not all(isinstance(item, str) and item for item in language_object_ids)
        or len(language_object_ids) > MAX_CANDIDATES_PER_PAGE
    ):
        raise ValueError(f"Supply at most {MAX_CANDIDATES_PER_PAGE} language object IDs")

    root = Path(root)
    with ExitStack() as stack:
        data = stack.enter_context(open_language_society(root=root))
        fixed = data.assignment(profile_id, society_object_id)
        match, society = fixed["match"], fixed["society"]
        selected = fixed["selected_language"]
        recorded = {row["language_object_id"]: row for row in fixed["candidates"]}
        ids = list(recorded if language_object_ids is None else dict.fromkeys(language_object_ids))
        page = ids[offset : offset + limit]
        needed = list(page if language_object_ids is None else ids)
        if chosen_language_key is not None and chosen_language_key not in needed:
            needed.append(chosen_language_key)
        objects = {
            row["object_id"]: row
            for row in data.objects(profile_id, side="language", object_ids=needed)
        }
        chosen = objects[chosen_language_key] if chosen_language_key is not None else None
        inputs = data.metadata.get("inputs", {})
        glottolog = _matching_source(stack, root, inputs, "glottolog")
        dplace = _matching_source(stack, root, inputs, "dplace")
        codes = {
            row["glottocode"]
            for row in [society, *objects.values(), selected] if row
            if row["glottocode"]
        }
        nodes = (
            {
                node["glottocode"]: node
                # A source can cite a code absent from this Glottolog edition.
                # Resolve the published text without discarding the endpoint.
                for node in glottolog.table(
                    "nodes",
                    filters={"glottocode": sorted(codes)},
                    columns=["glottocode", "root_id", "ancestors", "level"],
                )
            }
            if glottolog and codes
            else {}
        )
        original = (
            next(
                dplace.table(
                    "societies",
                    columns=[*dplace.schema("societies")["columns"], "_source_row"],
                    filters={
                        "society_collection_id": society["collection_id"],
                        "society_id": society["source_id"],
                    },
                ),
                None,
            )
            if dplace
            else None
        )
        areas = _area_assignments(
            stack,
            root,
            inputs,
            {
                society["object_id"],
                *page,
                *([chosen_language_key] if chosen_language_key else []),
                *([selected["object_id"]] if selected else []),
            },
        )
        society_node = nodes.get(society["glottocode"])
        candidates = []
        for key in page:
            language = objects[key]
            node = nodes.get(language["glottocode"])
            candidate = recorded.get(key)
            distance = (
                candidate["distance_km"]
                if candidate
                else _point_distance(
                    _point(society),
                    _point(language),
                    data.metadata.get("earth_radius_km", EARTH_RADIUS_KM),
                )
            )
            candidates.append(
                {
                    "language": _endpoint(language, node, areas),
                    "recorded_candidate": candidate,
                    "fixed_adoption": match["language_object_id"] == key,
                    "classification": _classification(society_node, node),
                    "geography": {
                        "distance_km": distance,
                        "basis": (
                            "recorded_pairing_distance" if candidate else "original_source_points"
                        )
                        if distance is not None
                        else "unknown",
                    },
                }
            )
        return json_safe(
            {
                "profile_id": profile_id,
                "source": {
                    "database": "language-society",
                    "format": data.metadata["format"],
                    "alignment_rule": data.metadata.get("alignment_rule"),
                    "matching_rule": data.metadata.get("matching_rule"),
                    "inputs": {key: item["source"] for key, item in inputs.items()},
                },
                "society_record": {
                    **society_context(original),
                    **({"_source_row": original["_source_row"]} if original else {}),
                },
                "chosen_language": _endpoint(chosen, nodes.get(chosen["glottocode"]), areas)
                    if chosen else None,
                "society": _endpoint(
                    society,
                    society_node,
                    areas,
                    time_value=original.get("main_focal_year") if original else None,
                    time_field="main_focal_year",
                ),
                "fixed_assignment": match,
                "selected_language": (
                    _endpoint(selected, nodes.get(selected["glottocode"]), areas)
                    if selected
                    else None
                ),
                "candidates": candidates,
                "recorded_candidate_count": len(recorded),
                "total": len(ids),
                "next_offset": next_offset(offset, limit, len(ids)),
            }
        )
