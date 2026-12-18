"""Compare Australia society coordinates with exact-code AUTOTYP references.

Read-only sources; new research tables in the session runtime. No wide adoption.
"""

import argparse
from pathlib import Path

from grammosaic.config import ResourceConfig
from scripts.experiments.geographic_areas.australia_pilot import (
    AUSTRALIA_RULE,
    evaluate_australia_societies,
)
from scripts.experiments.geographic_areas.evaluation_bundle import (
    content_hash,
    read_source_tables,
    write_evaluation,
)


def evaluate(data_root: Path) -> dict:
    societies, dplace = read_source_tables(data_root, "dplace", ["societies.csv"])
    autotyp, identity = read_source_tables(data_root, "autotyp", ["Register", "Definitions/Areas"])
    if identity["identity"]["version"] != AUSTRALIA_RULE["reviewed_autotyp_version"]:
        raise ValueError("Review the Australia boundary before using another AUTOTYP snapshot")
    definitions = [
        row for row in autotyp["Definitions/Areas"] if row["Area"] in {"N Australia", "S Australia"}
    ]
    if len(definitions) != 2 or any("18" not in row["Definition"] for row in definitions):
        raise ValueError("Australia pilot requires the reviewed 18S source definitions")
    result = evaluate_australia_societies(societies["societies.csv"], autotyp["Register"])
    result.update(
        {
            "version": "area-spatial-evaluation-v1",
            "sources": {"dplace": dplace, "autotyp": identity},
            "definitions": definitions,
            "limitations": [
                "Reference agreement uses noisy exact original code labels, "
                "not independently verified truth.",
                "Collection reports are separate; "
                "cross-collection records are not independent samples.",
                "Source region selects the pilot; "
                "the envelope is not an Australia coastline polygon.",
                "Register point checks use source labels to select scope "
                "and are only internal diagnostics.",
                "No parameters fitted, no uncertainty band adopted, no global quality claim.",
                "Combined evidence states do not assign the production wide-table Area.",
            ],
        }
    )
    result["id"] = content_hash(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New session runtime directory")
    parser.add_argument(
        "--data-root", type=Path, required=True, help="Root of the installed research-data release"
    )
    args = parser.parse_args()
    config = ResourceConfig()
    if not args.output.resolve().is_relative_to(config.runtime_root.resolve()):
        parser.error("Pilot output must be within this session's runtime")
    try:
        result = evaluate(args.data_root)
        write_evaluation(result, args.output)
    except (FileExistsError, KeyError, ValueError) as error:
        parser.error(str(error))
    for report in result["collections"]:
        scored = report["source_adopted"]
        print(
            f"{report['collection_id']}: {report['pilot_societies']} pilot societies, "
            f"{scored['agreements']}/{scored['scored_objects']} reference agreements"
        )
    print(f"Saved {result['id']} to {args.output}")


if __name__ == "__main__":
    main()
