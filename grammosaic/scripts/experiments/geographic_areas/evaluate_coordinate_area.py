"""Evaluate a reviewed global coordinate draft against a frozen global bundle.

No nearest sampling is called: exact references and nearest results are reused.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from grammosaic.config import ResourceConfig
from scripts.experiments.geographic_areas.coordinate_boundaries import (
    BOUNDARY_VERSION,
    CoordinateAreaDraft,
)
from scripts.experiments.geographic_areas.evaluation_bundle import (
    content_hash,
    read_global_evaluation,
    write_evaluation,
)
from scripts.experiments.geographic_areas.global_evaluation import (
    _metrics,
    _prediction,
)


def evaluate(baseline: dict, draft: dict) -> dict:
    engine = CoordinateAreaDraft(draft)
    if draft["source"]["fixed_commit"] != baseline["sources"]["autotyp"]["identity"]["version"]:
        raise ValueError("Map and Register fixed versions differ")
    targets = baseline["tables"]["targets"]
    ids = {target["target_id"] for target in targets}
    if len(ids) != len(targets):
        raise ValueError("Repeated frozen target")
    cached = [
        row.copy()
        for row in baseline["tables"]["predictions"]
        if row["method"] in {"exact_glottocode", "paper_nearest"}
    ]
    if Counter((r["target_id"], r["method"]) for r in cached) != Counter(
        (identifier, method)
        for identifier in ids
        for method in ("exact_glottocode", "paper_nearest")
    ):
        raise ValueError("Frozen exact/nearest predictions must cover targets exactly once")
    locations, candidates, predictions = [], [], cached
    for target in targets:
        fact = engine.predict(target["latitude"], target["longitude"])
        rows = fact.pop("candidates")
        locations.append({"target_id": target["target_id"], **fact})
        candidates.extend({"target_id": target["target_id"], **row} for row in rows)
        predictions.extend(
            [
                _prediction(
                    target, "draft_coordinate_center", fact["central_area"], fact["central_state"]
                ),
                _prediction(
                    target,
                    "draft_coordinate_screened",
                    fact["prediction_area"],
                    fact["prediction_state"],
                ),
            ]
        )
    groups = sorted({row["collection_id"] for row in targets})
    natives = {
        row["collection_id"]: row["native_societies"]
        for row in baseline["tables"]["collection_metrics"]
    }
    methods = (
        "exact_glottocode",
        "paper_nearest",
        "draft_coordinate_center",
        "draft_coordinate_screened",
    )
    metrics = [
        _metrics(
            [r for r in predictions if r["collection_id"] == group and r["method"] == method],
            group,
            method,
            natives[group],
        )
        for group in groups
        for method in methods
    ]
    by_target = {identifier: {} for identifier in ids}
    for row in predictions:
        by_target[row["target_id"]][row["method"]] = row
    comparison_rows = []
    for target, location in zip(targets, locations, strict=True):
        nearest = by_target[target["target_id"]]["paper_nearest"]
        comparison_rows.append(
            {
                "target_id": target["target_id"],
                "collection_id": target["collection_id"],
                "society_id": target["society_id"],
                "society_name": target["society_name"],
                "glottocode": target["glottocode"],
                "latitude": target["latitude"],
                "longitude": target["longitude"],
                "reference_area": target["reference_area"],
                "reference_state": target["reference_state"],
                "nearest_area": nearest["prediction_area"],
                "central_area": location["central_area"],
                "central_state": location["central_state"],
                "screened_area": location["prediction_area"],
                "screened_state": location["prediction_state"],
                "candidate_count": location["candidate_count"],
                "central_reference_comparison": by_target[target["target_id"]][
                    "draft_coordinate_center"
                ]["comparison_state"],
                "screened_reference_comparison": by_target[target["target_id"]][
                    "draft_coordinate_screened"
                ]["comparison_state"],
            }
        )
    paired_metrics = []
    for group in groups:
        for method in ("draft_coordinate_center", "draft_coordinate_screened"):
            paired = [
                methods_by_target
                for methods_by_target in by_target.values()
                if methods_by_target[method]["collection_id"] == group
                and methods_by_target[method]["comparison_state"] in {"agree", "disagree"}
                and methods_by_target["paper_nearest"]["prediction_area"] is not None
            ]
            paired_metrics.append(
                {
                    "collection_id": group,
                    "boundary_method": method,
                    "shared_reference_objects": len(paired),
                    "boundary_agreements": sum(
                        row[method]["comparison_state"] == "agree" for row in paired
                    ),
                    "nearest_agreements": sum(
                        row["paper_nearest"]["comparison_state"] == "agree" for row in paired
                    ),
                }
            )
    confusion = Counter(
        (r["collection_id"], r["method"], r["reference_area"], r["prediction_area"])
        for r in predictions
        if r["comparison_state"] in {"agree", "disagree"}
    )
    geometry = []
    for area in draft["areas"]:
        for polygon_index, ring in enumerate(area["polygons_px"], 1):
            for vertex_index, (x, y) in enumerate(ring, 1):
                lat, lon = engine.unproject(x, y)
                geometry.append(
                    {
                        "area": area["area"],
                        "polygon_index": polygon_index,
                        "vertex_index": vertex_index,
                        "pixel_x": x,
                        "pixel_y": y,
                        "latitude": lat,
                        "longitude_unwrapped": lon,
                        "longitude": (lon + 180) % 360 - 180,
                        "evidence": area["evidence"],
                        "unresolved_interior": area["unresolved_interior"],
                        "minimum_latitude": area["latitude_domain"]["minimum"]
                        if area["latitude_domain"]
                        else None,
                        "maximum_latitude": area["latitude_domain"]["maximum"]
                        if area["latitude_domain"]
                        else None,
                    }
                )
    result = {
        "version": BOUNDARY_VERSION,
        "baseline_id": baseline["id"],
        "sources": baseline["sources"],
        "draft_sha256": content_hash(draft),
        "draft": draft,
        "rules": {
            "targets": "unchanged frozen original society objects and adopted coordinates",
            "nearest": "reuse frozen single paper realization; no sampler or RNG invoked",
            "geometry": "provisional fixed-map outline digitization, Australia literal 18S cut",
            "center": "only one containing non-occluded outline; diagnostic, no margin screening",
            "screened": "unique interior beyond frame/outline margin; no unresolved division",
            "margin_px": engine.band,
            "reference": "unchanged original code labels; noisy, not independent ground truth",
            "production": "no adopted Area, no wide table change or publication",
        },
        "tables": {
            "targets": targets,
            "exclusions": baseline["tables"]["exclusions"],
            "reference_candidates": baseline["tables"]["reference_candidates"],
            "nearest_neighbors": baseline["tables"]["nearest_neighbors"],
            "boundary_locations": locations,
            "boundary_candidates": candidates,
            "boundary_comparisons": comparison_rows,
            "geometry_vertices": geometry,
            "predictions": predictions,
            "collection_metrics": metrics,
            "paired_metrics": paired_metrics,
            "confusion": [
                {
                    "collection_id": g,
                    "method": m,
                    "reference_area": r,
                    "prediction_area": p,
                    "objects": n,
                }
                for (g, m, r, p), n in sorted(confusion.items())
            ],
        },
    }
    result["id"] = content_hash(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--data-root", type=Path, required=True, help="Root of the installed research-data release"
    )
    args = parser.parse_args()
    config = ResourceConfig()
    if not args.output.resolve().is_relative_to(config.runtime_root.resolve()):
        parser.error("Output must be in this session runtime")
    try:
        baseline = read_global_evaluation(args.baseline)
        draft = json.loads(args.draft.read_text())
        source_map = (
            args.data_root / "databases/autotyp/original/snapshot-a8f294f4810e/upstream/figures/areas.jpg"
        )
        if hashlib.sha256(source_map.read_bytes()).hexdigest() != draft["source"]["sha256"]:
            raise ValueError("Fixed map checksum mismatch")
        result = evaluate(baseline, draft)
        write_evaluation(result, args.output)
    except (ValueError, KeyError, FileExistsError) as error:
        parser.error(str(error))
    for row in result["tables"]["collection_metrics"]:
        if row["method"].startswith("draft_coordinate"):
            print(
                f"{row['collection_id']} {row['method']}: "
                f"{row['assigned']}/{row['targets']}; "
                f"{row['agreements']}/{row['scored_objects']} agreements"
            )
    print(f"Saved {result['id']} to {args.output}")


if __name__ == "__main__":
    main()
