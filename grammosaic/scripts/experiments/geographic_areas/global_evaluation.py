"""One global paper-nearest realization, with exact references and readable facts."""

from collections import Counter, defaultdict

from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.readable_types import scalar_type
from grammosaic.data.samples.readable_utils import key
from scripts.experiments.geographic_areas.australia_pilot import (
    AUSTRALIA_RULE,
    area_reference,
    australia_location,
)
from scripts.experiments.geographic_areas.evaluation_bundle import GLOBAL_AREA_VERSION
from scripts.experiments.geographic_areas.paper_nearest import (
    EARTH_RADIUS_KM,
    NEAREST_RULE_VERSION,
    PaperNearestArea,
)

METHODS = ("exact_glottocode", "paper_nearest", "reviewed_coordinate_boundary")


def _targets(societies, register):
    index = defaultdict(list)
    for ordinal, row in enumerate(register, 1):
        if row.get("Glottocode"):
            index[row["Glottocode"]].append((ordinal, row))
    targets, references, exclusions = [], [], []
    native_counts = Counter()
    seen = set()
    for ordinal, row in enumerate(societies, 1):
        collection = row.get("Contribution_ID")
        if row.get("type") != "society":
            continue
        if not collection or not row.get("ID"):
            raise ValueError("Native societies require source ID and collection")
        identity = (collection, row["ID"])
        if identity in seen:
            raise ValueError("Repeated native society identity")
        seen.add(identity)
        native_counts[collection] += 1
        locator = {
            "collection_id": collection,
            "society_id": str(row["ID"]),
            "society_id_type": scalar_type(row["ID"]),
            "society_ordinal": ordinal,
            "society_name": row.get("Name"),
        }
        code = row.get("Glottocode")
        if not code:
            exclusions.append({**locator, "reason": "missing_original_glottocode"})
            continue
        matches = index.get(code, [])
        reference = area_reference(code, [match for _, match in matches])
        point, state = valid_area_point(row.get("Latitude"), row.get("Longitude"))
        target_id = key("global_area", GLOBAL_AREA_VERSION, collection, row["ID"])
        targets.append(
            {
                "target_id": target_id,
                **locator,
                "glottocode": code,
                "source_region": row.get("region"),
                "point_role": "source_adopted",
                "latitude_field": "Latitude",
                "longitude_field": "Longitude",
                "source_latitude": row.get("Latitude"),
                "source_latitude_type": scalar_type(row.get("Latitude")),
                "source_longitude": row.get("Longitude"),
                "source_longitude_type": scalar_type(row.get("Longitude")),
                "latitude": point[0] if point else None,
                "longitude": point[1] if point else None,
                "point_state": state,
                **reference,
            }
        )
        references.extend(
            {
                "target_id": target_id,
                **locator,
                "target_glottocode": code,
                "register_ordinal": source_ordinal,
                "register_lid": match.get("LID"),
                "register_language": match.get("Language"),
                "area": match.get("Area"),
                "latitude": match.get("Latitude"),
                "longitude": match.get("Longitude"),
            }
            for source_ordinal, match in matches
        )
    return targets, references, exclusions, native_counts


def _prediction(target, method, area, state):
    reference = target["reference_area"]
    comparison = (
        ("agree" if area == reference else "disagree")
        if reference is not None and area is not None
        else "reference_unavailable"
        if reference is None
        else "prediction_unavailable"
    )
    return {
        "target_id": target["target_id"],
        "collection_id": target["collection_id"],
        "society_id": target["society_id"],
        "glottocode": target["glottocode"],
        "method": method,
        "reference_area": reference,
        "prediction_area": area,
        "prediction_state": state,
        "comparison_state": comparison,
    }


def _metrics(rows, collection, method, native_count):
    scored = [row for row in rows if row["comparison_state"] in {"agree", "disagree"}]
    agreements = sum(row["comparison_state"] == "agree" for row in scored)
    assigned = sum(row["prediction_area"] is not None for row in rows)
    return {
        "collection_id": collection,
        "method": method,
        "native_societies": native_count,
        "missing_code_exclusions": native_count - len(rows),
        "targets": len(rows),
        "unique_glottocodes": len({row["glottocode"] for row in rows}),
        "assigned": assigned,
        "coverage": assigned / len(rows) if rows else None,
        "reference_objects": sum(row["reference_area"] is not None for row in rows),
        "scored_objects": len(scored),
        "agreements": agreements,
        "disagreements": len(scored) - agreements,
        "reference_agreement_rate": agreements / len(scored) if scored else None,
    }


def evaluate_global_areas(societies: list[dict], register: list[dict], *, seed: int) -> dict:
    """One native-object prediction each; no repeated seeds, holdout or extra points.

    The two random draws belong to the paper method itself. Geometry comparison
    uses the existing reviewed Australia rule only, never fabricated global Areas.
    """
    targets, references, exclusions, native_counts = _targets(societies, register)
    sampler = PaperNearestArea(register, seed=seed)
    nearest = sampler.predict(targets)
    predictions, neighbors, candidates = [], [], []
    for target, prediction in zip(targets, nearest, strict=True):
        boundary = australia_location(
            target["source_region"], target["latitude"], target["longitude"]
        )
        boundary_state = (
            "rule_unavailable"
            if boundary["spatial_state"] == "outside_pilot"
            else boundary["spatial_state"]
        )
        predictions.extend(
            [
                _prediction(
                    target, "exact_glottocode", target["reference_area"], target["reference_state"]
                ),
                _prediction(
                    target,
                    "paper_nearest",
                    prediction["prediction_area"],
                    prediction["prediction_state"],
                ),
                _prediction(
                    target,
                    "reviewed_coordinate_boundary",
                    boundary["spatial_area"],
                    boundary_state,
                ),
            ]
        )
        neighbors.append({"target_id": target["target_id"], **prediction})
        if prediction["donor_glottocode"]:
            candidates.extend(
                {
                    "target_id": target["target_id"],
                    "donor_glottocode": prediction["donor_glottocode"],
                    "candidate_area": area,
                    "selected": area == prediction["prediction_area"],
                }
                for area in sampler.areas[prediction["donor_glottocode"]]
            )
    groups = defaultdict(list)
    for row in predictions:
        groups[row["collection_id"], row["method"]].append(row)
    metrics = [
        _metrics(groups[collection, method], collection, method, native_counts[collection])
        for collection in sorted(native_counts)
        for method in METHODS
    ]
    confusion = Counter(
        (row["collection_id"], row["method"], row["reference_area"], row["prediction_area"])
        for row in predictions
        if row["comparison_state"] in {"agree", "disagree"}
    )
    return {
        "version": GLOBAL_AREA_VERSION,
        "rules": {
            "target_scope": "global native societies from each D-PLACE collection",
            "eligibility": "original nonempty Glottocode; no source-code repair",
            "point_role": "published Latitude/Longitude; no original-point fallback",
            "target_order": "source societies.csv ordinal, preserving native collection identity",
            "collection_policy": "separate reports; not a merged modeling sample",
            "nearest_method": NEAREST_RULE_VERSION,
            "paper_commit": "3abede874ed1ad57751ca01f7e0094a7df159675",
            "first_draw": "one uniform original representative per code+Area group",
            "second_draw": "one uniform distinct known Area for the nearest donor code",
            "reference_pool": "global fixed Register, no Area prefilter",
            "donor_guard": "missing code/Area or invalid point excluded after sampling; no retry",
            "seed": seed,
            "realizations": 1,
            "rng": "local Python Random; not the R random stream",
            "earth_radius_km": EARTH_RADIUS_KM,
            "boundary": AUSTRALIA_RULE.copy(),
            "other_boundaries": "rule_unavailable; no reviewed global 24-Area polygons",
        },
        "limitations": [
            "Exact references are noisy source coding, not independent society-location truth.",
            "Exact self-agreement is constructed; nearest may use same-code donors.",
            "A single realization does not evaluate random sensitivity or probability calibration.",
            "Code Area sampling can disagree with the closest representative point's own Area.",
            "Collection/native record counts are not independent model sample sizes.",
            "Coordinate boundary comparison remains restricted to the reviewed Australia rule.",
            "Predictions are research evidence; production wide-table Area remains pending.",
        ],
        "tables": {
            "targets": targets,
            "reference_candidates": references,
            "exclusions": exclusions,
            "predictions": predictions,
            "nearest_neighbors": neighbors,
            "donor_area_candidates": candidates,
            "selected_references": sampler.representatives,
            "collection_metrics": metrics,
            "confusion": [
                {
                    "collection_id": collection,
                    "method": method,
                    "reference_area": reference,
                    "prediction_area": area,
                    "objects": count,
                }
                for (collection, method, reference, area), count in sorted(confusion.items())
            ],
        },
    }
