"""One global paper-nearest Area assignment and exact-code reference comparison."""

import argparse
from pathlib import Path

from grammosaic.config import ResourceConfig
from scripts.experiments.geographic_areas.australia_pilot import AUSTRALIA_RULE
from scripts.experiments.geographic_areas.evaluation_bundle import (
    content_hash,
    read_source_tables,
    write_evaluation,
)
from scripts.experiments.geographic_areas.global_evaluation import evaluate_global_areas


def evaluate(data_root: Path, *, seed: int = 0) -> dict:
    societies, dplace = read_source_tables(data_root, "dplace", ["societies.csv"])
    autotyp, identity = read_source_tables(data_root, "autotyp", ["Register", "Definitions/Areas"])
    if identity["identity"]["version"] != AUSTRALIA_RULE["reviewed_autotyp_version"]:
        raise ValueError("Review Area definitions before using another AUTOTYP snapshot")
    result = evaluate_global_areas(societies["societies.csv"], autotyp["Register"], seed=seed)
    result.update(
        sources={"dplace": dplace, "autotyp": identity},
        definitions=autotyp["Definitions/Areas"],
    )
    result["id"] = content_hash(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New session runtime directory")
    parser.add_argument("--seed", type=int, default=0, help="Seed for the single paper realization")
    parser.add_argument(
        "--data-root", type=Path, required=True, help="Root of the installed research-data release"
    )
    args = parser.parse_args()
    config = ResourceConfig()
    if not args.output.resolve().is_relative_to(config.runtime_root.resolve()):
        parser.error("Global Area output must be within this session's runtime")
    try:
        result = evaluate(args.data_root, seed=args.seed)
        write_evaluation(result, args.output)
    except (KeyError, ValueError, FileExistsError) as error:
        parser.error(str(error))
    for row in result["tables"]["collection_metrics"]:
        if row["method"] == "paper_nearest":
            print(
                f"{row['collection_id']}: {row['assigned']}/{row['targets']} assigned; "
                f"{row['agreements']}/{row['scored_objects']} reference agreements"
            )
    print(f"Saved {result['id']} to {args.output}")


if __name__ == "__main__":
    main()
