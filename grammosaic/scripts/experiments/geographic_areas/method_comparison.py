"""Same-object comparisons of exact-code, boundary and paper-style Area methods."""

from collections import Counter, defaultdict

from grammosaic.data.samples.readable_types import scalar_type
from grammosaic.data.samples.readable_utils import key
from scripts.experiments.geographic_areas.australia_pilot import area_reference
from scripts.experiments.geographic_areas.paper_nearest import (
    EARTH_RADIUS_KM,
    NEAREST_RULE_VERSION,
    PaperNearestArea,
)

NEAREST_METHODS = ("paper_nearest", "paper_nearest_excluding_target_code")
METHODS = ("exact_glottocode", "latitude_boundary", *NEAREST_METHODS)


def _targets(baseline, register):
    by_code = defaultdict(list)
    for row in register:
        if row.get("Glottocode"):
            by_code[row["Glottocode"]].append(row)
    targets = []
    for row in baseline["tables"]["locations"]:
        if not row["in_pilot"]:
            continue
        targets.append(
            {
                "target_id": key(
                    "area_comparison",
                    baseline["id"],
                    row["collection_id"],
                    row["society_id"],
                    row["point_role"],
                ),
                "scope": "society",
                "collection_id": row["collection_id"],
                "object_id": str(row["society_id"]),
                "object_id_type": scalar_type(row["society_id"]),
                "source_ordinal": row["society_ordinal"],
                "object_name": row["society_name"],
                "point_role": row["point_role"],
                "glottocode": row["glottocode"],
                "latitude": row["latitude"],
                "longitude": row["longitude"],
                "reference_area": row["reference_area"],
                "reference_state": row["reference_state"],
                "reference_origin": "exact_original_society_code_unanimous",
                "boundary_area": row["spatial_area"],
                "boundary_state": row["spatial_state"],
                "boundary_distance_degrees": row["distance_to_boundary_degrees"],
                "exact_area": row["reference_area"],
                "exact_state": row["reference_state"],
            }
        )
    for row in baseline["tables"]["register_points"]:
        exact = area_reference(row["glottocode"], by_code.get(row["glottocode"], []))
        targets.append(
            {
                "target_id": key(
                    "area_comparison", baseline["id"], "Register", row["register_ordinal"]
                ),
                "scope": "register_diagnostic",
                "collection_id": None,
                "object_id": str(row["register_lid"]),
                "object_id_type": scalar_type(row["register_lid"]),
                "source_ordinal": row["register_ordinal"],
                "object_name": row["register_language"],
                "point_role": "source_representative",
                "glottocode": row["glottocode"],
                "latitude": row["latitude"],
                "longitude": row["longitude"],
                "reference_area": row["reference_area"],
                "reference_state": row["reference_state"],
                "reference_origin": "original_register_row",
                "boundary_area": row["spatial_area"],
                "boundary_state": row["spatial_state"],
                "boundary_distance_degrees": row["distance_to_boundary_degrees"],
                "exact_area": exact["reference_area"],
                "exact_state": exact["reference_state"],
            }
        )
    return targets


def _prediction(target, method, area, state, seed):
    reference = target["reference_area"]
    scored = reference is not None and area is not None
    return {
        "target_id": target["target_id"],
        "scope": target["scope"],
        "collection_id": target["collection_id"],
        "object_id": target["object_id"],
        "object_id_type": target["object_id_type"],
        "point_role": target["point_role"],
        "glottocode": target["glottocode"],
        "method": method,
        "seed": seed,
        "reference_area": reference,
        "prediction_area": area,
        "prediction_state": state,
        "comparison_state": ("agree" if reference == area else "disagree")
        if scored
        else "reference_unavailable"
        if reference is None
        else "prediction_unavailable",
    }


def _metrics(rows, group, method, seed):
    scored = [row for row in rows if row["comparison_state"] in {"agree", "disagree"}]
    assigned = sum(row["prediction_area"] is not None for row in rows)
    agreements = sum(row["comparison_state"] == "agree" for row in scored)
    return {
        "scope": group[0],
        "collection_id": group[1],
        "point_role": group[2],
        "method": method,
        "seed": seed,
        "objects": len(rows),
        "unique_glottocodes": len({row["glottocode"] for row in rows if row["glottocode"]}),
        "assigned": assigned,
        "coverage": assigned / len(rows) if rows else None,
        "reference_objects": sum(row["reference_area"] is not None for row in rows),
        "scored_objects": len(scored),
        "agreements": agreements,
        "disagreements": len(scored) - agreements,
        "reference_agreement_rate": agreements / len(scored) if scored else None,
    }


def compare_area_methods(baseline: dict, register: list[dict], *, seeds: list[int]) -> dict:
    """Record all seed realizations without merging native society collections.

    The first supplied seed is the frozen primary realization. The other seeds
    inspect sampling sensitivity; they are not repetitions of independent data.
    """
    if not seeds or len(seeds) != len(set(seeds)) or any(type(seed) is not int for seed in seeds):
        raise ValueError("Supply distinct integer seeds with a primary seed first")
    targets = _targets(baseline, register)
    groups = [
        ("society", collection["collection_id"], role)
        for collection in baseline["collections"]
        for role in ("source_adopted", "original_place")
    ]
    groups.append(("register_diagnostic", None, "source_representative"))
    deterministic = []
    for target in targets:
        deterministic.extend(
            [
                _prediction(
                    target, "exact_glottocode", target["exact_area"], target["exact_state"], None
                ),
                _prediction(
                    target,
                    "latitude_boundary",
                    target["boundary_area"],
                    target["boundary_state"],
                    None,
                ),
            ]
        )
    primary, neighbors, selected = [], [], []
    frequencies = Counter()
    donor_codes = defaultdict(set)
    runs = []
    candidate_rows = []
    for seed in seeds:
        for method in NEAREST_METHODS:
            sampler = PaperNearestArea(register, seed=seed)
            predictions = sampler.predict(targets, exclude_target_code=method == NEAREST_METHODS[1])
            rows = []
            for target, prediction in zip(targets, predictions, strict=True):
                rows.append(
                    _prediction(
                        target,
                        method,
                        prediction["prediction_area"],
                        prediction["prediction_state"],
                        seed,
                    )
                )
                frequencies[
                    (
                        target["target_id"],
                        method,
                        prediction["prediction_area"],
                        prediction["prediction_state"],
                    )
                ] += 1
                if prediction["donor_glottocode"] is not None:
                    donor_codes[(target["target_id"], method)].add(prediction["donor_glottocode"])
                if seed == seeds[0]:
                    neighbors.append(
                        {"target_id": target["target_id"], "method": method, **prediction}
                    )
                    if prediction["donor_glottocode"]:
                        candidate_rows.extend(
                            {
                                "target_id": target["target_id"],
                                "method": method,
                                "seed": seed,
                                "donor_glottocode": prediction["donor_glottocode"],
                                "candidate_area": area,
                                "selected": area == prediction["prediction_area"],
                            }
                            for area in sampler.areas[prediction["donor_glottocode"]]
                        )
            by_group = defaultdict(list)
            for row in rows:
                by_group[(row["scope"], row["collection_id"], row["point_role"])].append(row)
            runs.extend(_metrics(by_group[group], group, method, seed) for group in groups)
            if seed == seeds[0]:
                primary.extend(rows)
                if method == NEAREST_METHODS[0]:
                    selected = sampler.representatives
    all_primary = deterministic + primary
    by_group_method = defaultdict(list)
    for row in all_primary:
        by_group_method[
            (row["scope"], row["collection_id"], row["point_role"], row["method"])
        ].append(row)
    metrics = [
        _metrics(
            by_group_method[(*group, method)],
            group,
            method,
            seeds[0] if method in NEAREST_METHODS else None,
        )
        for group in groups
        for method in METHODS
    ]
    frequency_rows = []
    for target in targets:
        for method in NEAREST_METHODS:
            for (target_id, candidate_method, area, state), count in frequencies.items():
                if (target_id, candidate_method) != (target["target_id"], method):
                    continue
                frequency_rows.append(
                    {
                        "target_id": target_id,
                        "scope": target["scope"],
                        "collection_id": target["collection_id"],
                        "object_id": target["object_id"],
                        "object_id_type": target["object_id_type"],
                        "point_role": target["point_role"],
                        "method": method,
                        "prediction_area": area,
                        "prediction_state": state,
                        "runs": count,
                        "fraction": count / len(seeds),
                        "different_donor_codes": len(donor_codes[(target_id, method)]),
                    }
                )
    sensitivity = []
    for group in groups:
        for method in NEAREST_METHODS:
            reports = [
                row
                for row in runs
                if (row["scope"], row["collection_id"], row["point_role"], row["method"])
                == (*group, method)
            ]
            rates = [
                row["reference_agreement_rate"]
                for row in reports
                if row["reference_agreement_rate"] is not None
            ]
            sensitivity.append(
                {
                    "scope": group[0],
                    "collection_id": group[1],
                    "point_role": group[2],
                    "method": method,
                    "runs": len(seeds),
                    "agreements_min": min(row["agreements"] for row in reports),
                    "agreements_max": max(row["agreements"] for row in reports),
                    "reference_agreement_rate_min": min(rates, default=None),
                    "reference_agreement_rate_max": max(rates, default=None),
                }
            )
    return {
        "version": "area-method-comparison-v1",
        "base_evaluation_id": baseline["id"],
        "sources": baseline["sources"],
        "definitions": baseline["definitions"],
        "rules": {
            "nearest_version": NEAREST_RULE_VERSION,
            "boundary": baseline["rule"],
            "reference_pool": "global fixed AUTOTYP Register; all code+Area groups sampled",
            "paper_commit": "3abede874ed1ad57751ca01f7e0094a7df159675",
            "distance": "great-circle unit-vector dot product and acos, matching fields convention",
            "earth_radius_km": EARTH_RADIUS_KM,
            "rng": "Python random.Random; two uniform stages; not the R random stream",
            "seeds": seeds,
            "primary_seed": seeds[0],
            "point_guard": (
                "after sampling: exclude absent code/Area or invalid point; never resample"
            ),
            "holdout": "remove all representatives with the target original Glottocode",
            "collection_policy": "separate native society collections, no pooled model sample",
            "threshold_policy": "no fitted boundary or distance/uncertainty threshold",
        },
        "tables": {
            "targets": targets,
            "predictions": all_primary,
            "nearest_neighbors": neighbors,
            "donor_area_candidates": candidate_rows,
            "selected_references": selected,
            "method_metrics": metrics,
            "seed_metrics": runs,
            "prediction_frequencies": frequency_rows,
            "sampling_sensitivity": sensitivity,
        },
    }
