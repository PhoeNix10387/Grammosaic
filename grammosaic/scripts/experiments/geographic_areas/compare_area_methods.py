"""Compare exact-code, latitude boundary and paper nearest Areas in own runtime."""

import argparse
from pathlib import Path

from grammosaic.config import ResourceConfig
from grammosaic.data.sources.database import SourceDatabase
from scripts.experiments.geographic_areas.evaluate_area_pilot import evaluate
from scripts.experiments.geographic_areas.evaluation_bundle import content_hash, write_evaluation
from scripts.experiments.geographic_areas.method_comparison import compare_area_methods


def evaluate_comparison(data_root: Path, *, seeds: list[int]) -> dict:
    baseline = evaluate(data_root)
    register = list(SourceDatabase(data_root / "databases/prepared/autotyp").records("Register"))
    if (
        content_hash(register)
        != baseline["sources"]["autotyp"]["tables"]["Register"]["content_sha256"]
    ):
        raise ValueError("Register changed between baseline and nearest-method reads")
    result = compare_area_methods(baseline, register, seeds=seeds)
    result["id"] = content_hash(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New session runtime directory")
    parser.add_argument("--seed", type=int, default=0, help="Primary reproducible realization")
    parser.add_argument(
        "--seed-count", type=int, default=100, help="Consecutive sampling-sensitivity seeds"
    )
    parser.add_argument(
        "--data-root", type=Path, required=True, help="Root of the historical source snapshot"
    )
    args = parser.parse_args()
    config = ResourceConfig()
    if not args.output.resolve().is_relative_to(config.runtime_root.resolve()):
        parser.error("Comparison output must be within this session's runtime")
    if args.seed_count < 1:
        parser.error("seed-count must be positive")
    try:
        result = evaluate_comparison(
            args.data_root, seeds=list(range(args.seed, args.seed + args.seed_count))
        )
        write_evaluation(result, args.output)
    except (KeyError, ValueError, FileExistsError) as error:
        parser.error(str(error))
    for row in result["tables"]["method_metrics"]:
        if row["scope"] == "society" and row["point_role"] == "source_adopted":
            print(
                f"{row['collection_id']} {row['method']}: "
                f"{row['assigned']}/{row['objects']} assigned; "
                f"{row['agreements']}/{row['scored_objects']} reference agreements"
            )
    print(f"Saved {result['id']} to {args.output}")


if __name__ == "__main__":
    main()
