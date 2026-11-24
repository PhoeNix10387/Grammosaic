"""Reconstruct a historical Area catalog from the legacy source snapshot."""

import argparse
import json
from collections import Counter
from pathlib import Path

from grammosaic.config import ResourceConfig
from grammosaic.data.samples.area_catalog import CATALOG_VERSION, catalog_id
from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.preparation import _object_facts
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import key, object_key
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.variables.structured import _column
from scripts.experiments.geographic_areas.evaluation_bundle import (
    read_global_evaluation,
    read_source_tables,
    write_evaluation,
)
from scripts.experiments.geographic_areas.paper_nearest import (
    AREA_METHOD,
    EARTH_RADIUS_KM,
    NEAREST_RULE_VERSION,
    PAPER_CITATION,
    PAPER_CODE_COMMIT,
    PAPER_CODE_URL,
    PAPER_DOI,
    PaperNearestArea,
)


def build(data_root: Path, *, society_baseline: dict | None = None) -> dict:
    """One frozen realization over whole native catalogs; no variable selection."""
    tables, schemas, sources, catalogs = {}, {}, {}, {}
    for source in ("dplace", "grambank", "wals"):
        native = SourceDatabase(data_root / "databases/prepared" / source).tables()
        matches = [
            (name, schema)
            for name, schema in native.items()
            if str(schema.get("dc:conformsTo", "")).split("#")[-1] == "LanguageTable"
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one native LanguageTable: {source}")
        tables[source], schemas[source] = matches[0]
    for source, table in tables.items():
        records, sources[source] = read_source_tables(data_root, source, [table])
        catalogs[source] = records[table]
    material, sources["autotyp"] = read_source_tables(
        data_root, "autotyp", ["Register", "Definitions/Areas"]
    )
    register = material["Register"]
    sampler = PaperNearestArea(register, seed=0)
    reused = {}
    if society_baseline is not None:
        for source in ("dplace", "autotyp"):
            if society_baseline["sources"][source] != sources[source]:
                # The baseline may contain the same source plus additional tables.
                old = society_baseline["sources"][source]
                current = sources[source]
                if old["identity"] != current["identity"] or any(
                    old["tables"].get(t) != h for t, h in current["tables"].items()
                ):
                    raise ValueError("Frozen society baseline source changed")
        if (
            society_baseline["rules"]["seed"] != 0
            or society_baseline["tables"]["selected_references"] != sampler.representatives
        ):
            raise ValueError("Frozen representative realization differs")
        by_target = {t["target_id"]: t for t in society_baseline["tables"]["targets"]}
        for prediction in society_baseline["tables"]["nearest_neighbors"]:
            target = by_target[prediction["target_id"]]
            donor = prediction["donor_glottocode"]
            # Replay recorded draws only to resume the already-frozen RNG stream.
            # No nearest distance or assigned label is recomputed for these objects.
            if donor and sampler.rng.choice(sampler.areas[donor]) != prediction["prediction_area"]:
                raise ValueError("Frozen second-draw stream differs")
            reused[target["society_id"]] = {k: v for k, v in prediction.items() if k != "target_id"}
    targets = []
    for source, table in tables.items():
        identity = SourceIdentity.model_validate(sources[source]["identity"])
        for ordinal, native in enumerate(catalogs[source], 1):
            if source == "dplace" and native.get("type") != "society":
                continue
            schema = schemas[source]
            native_id = native.get(_column(schema, "id")["name"])
            if native_id in (None, ""):
                raise ValueError("Catalog native object lacks source ID")
            native_id = str(native_id)
            code_field = _column(schema, "glottocode", required=False)
            code = native.get(code_field["name"] if code_field else "Glottocode")
            geography, _ = _object_facts(schema, native)
            point, state = valid_area_point(geography["latitude"], geography["longitude"])
            obj_key = object_key(source, identity, table, native_id)
            targets.append(
                {
                    "assignment_id": key(
                        "area_catalog_assignment",
                        sources[source]["identity"],
                        source,
                        table,
                        native_id,
                        NEAREST_RULE_VERSION,
                        0,
                    ),
                    "object_key": obj_key,
                    "target_role": "society" if source == "dplace" else "language",
                    "target_source": source,
                    "target_table": table,
                    "target_object_id": native_id,
                    "target_glottocode": str(code) if code not in (None, "") else None,
                    "target_point_role": "native_adopted",
                    "target_point_state": state,
                    "target_latitude": point[0] if point else None,
                    "target_longitude": point[1] if point else None,
                    "source_ordinal": ordinal,
                    "native_name": native.get("Name"),
                    "society_collection_id": native.get("Contribution_ID")
                    if source == "dplace"
                    else None,
                    "raw_latitude": geography["latitude"],
                    "raw_longitude": geography["longitude"],
                }
            )
    locators = [(t["target_source"], t["target_object_id"]) for t in targets]
    if len(locators) != len(set(locators)):
        raise ValueError("Repeated native source-catalog identity")
    pending = [
        t
        for t in targets
        if not (t["target_source"] == "dplace" and t["target_object_id"] in reused)
    ]

    def is_prefix(t):
        return t["target_source"] == "dplace" and t["target_glottocode"]

    if society_baseline is not None:
        if set(reused) != {t["target_object_id"] for t in targets if is_prefix(t)}:
            raise ValueError("Frozen society prefix does not cover current coded societies")
    else:
        pending = [t for t in pending if is_prefix(t)] + [t for t in pending if not is_prefix(t)]
    inputs = [
        {
            "glottocode": t["target_glottocode"],
            "latitude": t["raw_latitude"],
            "longitude": t["raw_longitude"],
        }
        for t in pending
    ]
    # Missing-code entries remain catalog rows, but are not eligible for assignment.
    eligible = [i for i, t in enumerate(pending) if t["target_glottocode"]]
    predictions = dict(zip(eligible, sampler.predict([inputs[i] for i in eligible]), strict=True))
    empty = PaperNearestArea([], seed=0).predict([{}])[0]
    pending_predictions = {
        (t["target_source"], t["target_object_id"]): predictions.get(
            i, {**empty, "prediction_state": "missing_original_glottocode"}
        )
        for i, t in enumerate(pending)
    }
    assignments, target_facts, candidates = [], [], []
    fields = {
        "source_ordinal",
        "native_name",
        "society_collection_id",
        "raw_latitude",
        "raw_longitude",
    }
    for target in targets:
        cached = target["target_source"] == "dplace" and target["target_object_id"] in reused
        prediction = (
            reused[target["target_object_id"]]
            if cached
            else pending_predictions[target["target_source"], target["target_object_id"]]
        )
        row = {
            **{k: v for k, v in target.items() if k not in fields},
            "method": AREA_METHOD,
            **prediction,
            "assignment_state": "assigned"
            if prediction["prediction_state"] == "single"
            else prediction["prediction_state"],
            "paper_doi": PAPER_DOI,
        }
        assignments.append(row)
        target_facts.append(
            {
                "assignment_id": target["assignment_id"],
                "target_source": target["target_source"],
                "target_table": target["target_table"],
                "target_object_id": target["target_object_id"],
                "source_ordinal": target["source_ordinal"],
                "native_name": target["native_name"],
                "society_collection_id": target["society_collection_id"],
                "reused_frozen_society_assignment": cached,
            }
        )
        candidates.extend(
            {
                "assignment_id": target["assignment_id"],
                "donor_glottocode": prediction["donor_glottocode"],
                "candidate_area": area,
                "selected": area == prediction["prediction_area"],
            }
            for area in sampler.areas.get(prediction["donor_glottocode"], [])
        )
    counts = Counter((r["target_source"], r["assignment_state"]) for r in assignments)
    result = {
        "version": CATALOG_VERSION,
        "sources": sources,
        "rules": {
            "method": AREA_METHOD,
            "rule_version": NEAREST_RULE_VERSION,
            "seed": 0,
            "realizations": 1,
            "paper_citation": PAPER_CITATION,
            "paper_doi": PAPER_DOI,
            "paper_code_commit": PAPER_CODE_COMMIT,
            "paper_code_url": PAPER_CODE_URL,
            "register_content_id": key(register),
            "earth_radius_km": EARTH_RADIUS_KM,
            "target_scope": (
                "all native D-PLACE societies and all Grambank/WALS language-directory objects"
            ),
            "target_policy": "society native point; language native point on language-only rows",
            "target_order": (
                "coded active societies first; remaining D-PLACE, Grambank, WALS source order"
            ),
            "first_draw": "uniform original representative per code+Area group",
            "second_draw": "uniform distinct known Area of nearest donor code",
            "rng": (
                "Python Random seed0; frozen society draws replayed to resume; "
                "not original R stream"
            ),
            "adaptation": "paper uses Glottolog points; catalog uses native source points",
            "missing_codes": "retained catalog status row with no assigned Area; no repair",
            "source_guards": "donor missing code/Area/invalid point excluded after draw; no retry",
            "sample_scope": "catalog coverage is not preparation eligibility or model membership",
            "reused_society_baseline_id": society_baseline["id"] if society_baseline else None,
        },
        "tables": {
            "assignments": assignments,
            "targets": target_facts,
            "representatives": sampler.representatives,
            "donor_candidates": candidates,
            "coverage": [
                {"source": s, "state": state, "objects": n}
                for (s, state), n in sorted(counts.items())
            ],
        },
    }
    result["id"] = catalog_id(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--society-baseline",
        type=Path,
        help="Reuse previously frozen single global society realization",
    )
    parser.add_argument(
        "--select", action="store_true", help="Select this catalog in own session current.json"
    )
    parser.add_argument(
        "--data-root", type=Path, required=True, help="Root of the historical source snapshot"
    )
    args = parser.parse_args()
    config = ResourceConfig()
    if not args.output.resolve().is_relative_to(config.runtime_root.resolve()):
        parser.error("Catalog output must be within this session runtime")
    baseline = read_global_evaluation(args.society_baseline) if args.society_baseline else None
    result = build(args.data_root, society_baseline=baseline)
    write_evaluation(result, args.output)
    if args.select:
        selection = config.runtime_root / "data/area-baseline/current.json"
        selection.parent.mkdir(parents=True, exist_ok=True)
        pointer = {
            "version": CATALOG_VERSION,
            "id": result["id"],
            "directory": str(args.output.resolve()),
        }
        temporary = selection.with_suffix(".tmp")
        temporary.write_text(json.dumps(pointer) + "\n")
        temporary.replace(selection)
    print(f"Saved {len(result['tables']['assignments'])} native-object assignments; {result['id']}")
    for row in result["tables"]["coverage"]:
        print(row)


if __name__ == "__main__":
    main()
