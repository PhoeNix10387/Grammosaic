"""Compare source-code Area references with an explicitly scoped location pilot.

This module returns evidence and candidates, never an adopted wide-table Area.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy

from grammosaic.data.samples.coordinates import valid_area_point
from scripts.experiments.geographic_areas.evaluation_bundle import scalar_type

AUSTRALIA_RULE = {
    "version": "australia-area-pilot-v1",
    "reviewed_autotyp_version": "a8f294f4810ed882ae6dbffa4e5490e3bafa041e",
    "scope_field": "region",
    "scope_value": "Australia",
    "boundary_latitude": -18.0,
    "envelope": {"south": -45.0, "north": -9.0, "west": 110.0, "east": 155.0},
    "envelope_role": "coarse validity guard, not an Australia coastline polygon",
    "boundary_policy": "two candidates on the line; no single prediction",
    "near_boundary_policy": "report distance; no uncertainty band adopted",
    "label_method": "exact original society Glottocode; all matches complete and unanimous",
}


def area_reference(glottocode: str | None, register_matches: list[dict]) -> dict:
    """Collapse identical labels, preserving ambiguity and incomplete matches.

    Register identity/coordinates may differ even when its Area labels agree.
    """
    if any(row.get("Glottocode") != glottocode for row in register_matches):
        raise ValueError("Reference matches must use the exact original target Glottocode")
    known = sorted({row["Area"] for row in register_matches if row.get("Area")})
    missing = sum(row.get("Area") in (None, "") for row in register_matches)
    if not glottocode:
        state = "missing_code"
    elif not register_matches:
        state = "not_matched"
    elif not known:
        state = "source_area_missing"
    elif missing:
        state = "partial_area_missing"
    elif len(known) > 1:
        state = "ambiguous"
    else:
        state = "unique"
    return {
        "reference_state": state,
        "reference_area": known[0] if state == "unique" else None,
        "register_match_count": len(register_matches),
        "known_area_count": len(known),
        "missing_area_count": missing,
    }


def australia_location(region, latitude, longitude) -> dict:
    """Classify a society location only within the independently selected pilot.

    Both cells must be finite valid coordinates. The coarse envelope prevents
    obvious out-of-domain points, but does not resolve coast/island membership.
    """
    point, point_state = valid_area_point(latitude, longitude)
    area = None
    distance = None
    if region != AUSTRALIA_RULE["scope_value"]:
        state = "outside_pilot"
    elif point is None:
        state = "point_" + point_state
    else:
        lat, lon = point
        envelope = AUSTRALIA_RULE["envelope"]
        if not (
            envelope["south"] <= lat <= envelope["north"]
            and envelope["west"] <= lon <= envelope["east"]
        ):
            state = "outside_pilot_envelope"
        else:
            distance = abs(lat - AUSTRALIA_RULE["boundary_latitude"])
            state = "boundary" if distance == 0 else "single"
            if state == "single":
                area = "N Australia" if lat > AUSTRALIA_RULE["boundary_latitude"] else "S Australia"
    return {
        "point_state": point_state,
        "latitude": point[0] if point else None,
        "longitude": point[1] if point else None,
        "spatial_state": state,
        "spatial_area": area,
        "distance_to_boundary_degrees": distance,
    }


def compare_area_evidence(reference: dict, spatial: dict, matches: list[dict]) -> dict:
    """Report agreement/support/conflict without choosing an authoritative Area."""
    ref, loc = reference["reference_area"], spatial["spatial_area"]
    if ref is not None and loc is not None:
        comparison = "agree" if ref == loc else "disagree"
        combination = "agreement" if ref == loc else "conflict"
    else:
        comparison = "reference_unavailable" if ref is None else "spatial_unresolved"
        if loc is not None:
            known = {row["Area"] for row in matches if row.get("Area")}
            combination = (
                "spatial_supports_candidate"
                if loc in known
                else "candidate_conflict"
                if known
                else "spatial_only"
            )
        elif ref is not None:
            combination = "record_only"
        elif reference["known_area_count"]:
            combination = "record_candidates_only"
        else:
            combination = "unresolved"
    return {"comparison_state": comparison, "combined_evidence_state": combination}


def _counts(rows, field):
    return dict(sorted(Counter(row[field] for row in rows).items()))


def _quality(rows):
    scored = [row for row in rows if row["comparison_state"] in {"agree", "disagree"}]
    agreements = sum(row["comparison_state"] == "agree" for row in scored)
    confusion = Counter((row["reference_area"], row["spatial_area"]) for row in scored)
    grouped = defaultdict(list)
    for row in rows:
        if row.get("glottocode"):
            grouped[row["glottocode"]].append(row)
    return {
        "objects": len(rows),
        "unique_glottocodes": len(grouped),
        "reference_states": _counts(rows, "reference_state"),
        "spatial_states": _counts(rows, "spatial_state"),
        "combined_evidence_states": _counts(rows, "combined_evidence_state"),
        "scored_objects": len(scored),
        "agreements": agreements,
        "disagreements": len(scored) - agreements,
        "reference_agreement_rate": agreements / len(scored) if scored else None,
        "confusion": [
            {"reference_area": ref, "spatial_area": loc, "objects": count}
            for (ref, loc), count in sorted(confusion.items())
        ],
        "code_groups_with_scored_objects": sum(
            any(row["comparison_state"] in {"agree", "disagree"} for row in group)
            for group in grouped.values()
        ),
        "code_groups_with_disagreement": sum(
            any(row["comparison_state"] == "disagree" for row in group)
            for group in grouped.values()
        ),
        "code_groups_with_unscored_objects": sum(
            any(row["comparison_state"] not in {"agree", "disagree"} for row in group)
            for group in grouped.values()
        ),
        "minimum_boundary_distance_degrees": min(
            (
                row["distance_to_boundary_degrees"]
                for row in rows
                if row["distance_to_boundary_degrees"] is not None
            ),
            default=None,
        ),
        "diagnostic_distance_bands": [
            {
                "within_degrees_inclusive": band,
                "objects": sum(
                    row["distance_to_boundary_degrees"] is not None
                    and row["distance_to_boundary_degrees"] <= band
                    for row in rows
                ),
                "scored_objects": sum(
                    row["distance_to_boundary_degrees"] <= band for row in scored
                ),
                "disagreements": sum(
                    row["distance_to_boundary_degrees"] <= band
                    and row["comparison_state"] == "disagree"
                    for row in scored
                ),
            }
            for band in (0, 0.25, 0.5, 1, 2, 3)
        ],
    }


def evaluate_australia_societies(societies: list[dict], register: list[dict]) -> dict:
    """Evaluate each native collection separately; never expand by matches.

    Inputs are source records. Table hashes/versions are bound by the CLI writer.
    Out-of-pilot records remain visible, including source-label scope exceptions.
    """
    index = defaultdict(list)
    for ordinal, row in enumerate(register, 1):
        if row.get("Glottocode"):
            index[row["Glottocode"]].append((ordinal, row))
    objects, locations, references, candidates = [], [], [], []
    seen = set()
    for ordinal, row in enumerate(societies, 1):
        collection = row.get("Contribution_ID")
        if row.get("type") != "society":
            continue
        if not collection or not row.get("ID"):
            raise ValueError("Native societies require source ID and collection")
        object_key = (collection, row["ID"])
        if object_key in seen:
            raise ValueError("Repeated native society identity")
        seen.add(object_key)
        code = row.get("Glottocode")
        matches = index.get(code, [])
        matched_rows = [match for _, match in matches]
        base = {
            "collection_id": collection,
            "society_id": row["ID"],
            "society_ordinal": ordinal,
            "society_name": row.get("Name"),
            "glottocode": code,
            "source_region": row.get("region"),
            "in_pilot": row.get("region") == AUSTRALIA_RULE["scope_value"],
            **area_reference(code, matched_rows),
        }
        objects.append(base)
        for source_ordinal, match in matches:
            references.append(
                {
                    "collection_id": collection,
                    "society_id": row["ID"],
                    "glottocode": code,
                    "register_ordinal": source_ordinal,
                    "register_lid": match.get("LID"),
                    "register_language": match.get("Language"),
                    "area": match.get("Area"),
                    "latitude": match.get("Latitude"),
                    "longitude": match.get("Longitude"),
                }
            )
        for role, lat_field, lon_field in (
            ("source_adopted", "Latitude", "Longitude"),
            ("original_place", "origLat", "origLong"),
        ):
            lat, lon = row.get(lat_field), row.get(lon_field)
            spatial = australia_location(row.get("region"), lat, lon)
            location = {
                **base,
                "point_role": role,
                "latitude_field": lat_field,
                "longitude_field": lon_field,
                "source_latitude": lat,
                "source_latitude_type": scalar_type(lat),
                "source_longitude": lon,
                "source_longitude_type": scalar_type(lon),
                **spatial,
                **compare_area_evidence(base, spatial, matched_rows),
            }
            locations.append(location)
            areas = (
                [spatial["spatial_area"]]
                if spatial["spatial_state"] == "single"
                else ["N Australia", "S Australia"]
                if spatial["spatial_state"] == "boundary"
                else []
            )
            candidates.extend(
                {
                    "collection_id": collection,
                    "society_id": row["ID"],
                    "point_role": role,
                    "area": area,
                    "spatial_state": spatial["spatial_state"],
                    "rule_version": AUSTRALIA_RULE["version"],
                }
                for area in areas
            )
    summaries = []
    for collection in sorted({row["collection_id"] for row in objects}):
        native = [row for row in objects if row["collection_id"] == collection]
        pilot = [row for row in locations if row["collection_id"] == collection and row["in_pilot"]]
        by_role = {
            role: [row for row in pilot if row["point_role"] == role]
            for role in ("source_adopted", "original_place")
        }
        paired = list(zip(by_role["source_adopted"], by_role["original_place"], strict=True))
        comparable = [(a, b) for a, b in paired if a["spatial_area"] and b["spatial_area"]]
        summaries.append(
            {
                "collection_id": collection,
                "native_societies": len(native),
                "pilot_societies": len(by_role["source_adopted"]),
                "source_adopted": _quality(by_role["source_adopted"]),
                "original_place": _quality(by_role["original_place"]),
                "point_sensitivity": {
                    "both_single": len(comparable),
                    "same_side": sum(a["spatial_area"] == b["spatial_area"] for a, b in comparable),
                    "changed_side": sum(
                        a["spatial_area"] != b["spatial_area"] for a, b in comparable
                    ),
                },
                "australia_reference_outside_source_scope": sum(
                    not row["in_pilot"] and row["reference_area"] in {"N Australia", "S Australia"}
                    for row in native
                ),
            }
        )
    reference_points = []
    for ordinal, row in enumerate(register, 1):
        if row.get("Area") not in {"N Australia", "S Australia"}:
            continue
        spatial = australia_location("Australia", row.get("Latitude"), row.get("Longitude"))
        base = {
            "register_ordinal": ordinal,
            "register_lid": row.get("LID"),
            "register_language": row.get("Language"),
            "glottocode": row.get("Glottocode"),
            **area_reference(row.get("Glottocode"), [row]),
        }
        reference_points.append({**base, **spatial, **compare_area_evidence(base, spatial, [row])})
    code_inventory = []
    grouped = defaultdict(list)
    for row in objects:
        if row["in_pilot"] and row["glottocode"]:
            grouped[row["glottocode"]].append(row)
    for code, group in sorted(grouped.items()):
        code_inventory.append(
            {
                "glottocode": code,
                "native_society_objects": len(group),
                "collections": len({row["collection_id"] for row in group}),
                "reference_state": group[0]["reference_state"],
                "reference_area": group[0]["reference_area"],
            }
        )
    collection_metrics = []
    for summary in summaries:
        for role in ("source_adopted", "original_place"):
            quality = summary[role]
            collection_metrics.append(
                {
                    "collection_id": summary["collection_id"],
                    "point_role": role,
                    "native_societies": summary["native_societies"],
                    "pilot_societies": summary["pilot_societies"],
                    "unique_glottocodes": quality["unique_glottocodes"],
                    "scored_objects": quality["scored_objects"],
                    "agreements": quality["agreements"],
                    "disagreements": quality["disagreements"],
                    "reference_agreement_rate": quality["reference_agreement_rate"],
                    "single_spatial_objects": quality["spatial_states"].get("single", 0),
                    "boundary_objects": quality["spatial_states"].get("boundary", 0),
                    "reference_not_matched": quality["reference_states"].get("not_matched", 0),
                }
            )
    return {
        "rule": deepcopy(AUSTRALIA_RULE),
        "collections": summaries,
        "register_point_diagnostic": _quality(reference_points),
        "tables": {
            "societies": objects,
            "locations": locations,
            "reference_candidates": references,
            "spatial_candidates": candidates,
            "register_points": reference_points,
            "code_inventory": code_inventory,
            "collection_metrics": collection_metrics,
        },
    }
