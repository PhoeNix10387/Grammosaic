"""Reproduce the three-target comparison using the public auxiliary operators."""

import argparse
import json
from collections import Counter
from pathlib import Path

from research_methods.auxiliary_prediction import compare_auxiliary_predictions, score_auxiliary
from research_methods.holdouts import Holdout
from research_methods.method_references import method_references

from .conditional_prediction import check_forecasts, check_masks
from .social_background import FIXED, LANGUAGE, TARGETS, freeze, public_inputs

SPLITS = (
    Holdout(name="within", blocks=["language"], within=["family"]),
    Holdout(name="family", blocks=["family"]),
    Holdout(name="area", blocks=["area", "language"]),
)
SEEDS = (918071, 918093, 918117)
SCOPES = {"ea": "target", "all": "all"}


def compare(rows, candidates, *, target, design, isolation, seeds=SEEDS):
    """Compare candidates on identical outer masks and check the resulting forecasts."""
    design = design.model_copy(update={"purge_links": ["publications"]})
    inputs = list(public_inputs(rows, target, isolation=isolation))
    recorded = {}
    for arm in ("combined", "social"):
        nominations = {
            k: v for k, v in candidates.items() if arm == "combined" or k not in LANGUAGE
        }
        result = compare_auxiliary_predictions(
            inputs,
            target=target,
            event=target + "-1",
            nominations=nominations,
            required_predictors=[FIXED],
            outer=design.model_copy(update={"folds": 5}),
            inner=design.model_copy(update={"folds": 3}),
            seeds=seeds,
            isolation=isolation,
        )
        result["training_prevalence"] = check_forecasts(rows, result)
        recorded[arm] = result
    check_masks(recorded["combined"], recorded["social"])
    return recorded


def summary(result):
    folds = result["folds"]
    scores = [s for f in folds for s in f["selection"]["candidate_scores"]]
    return dict(
        overall=result["summary"],
        by_seed={
            seed: score_auxiliary(r for r in result["cases"] if r["seed"] == seed)
            for seed in result["design"]["seeds"]
        },
        training_prevalence=result["training_prevalence"],
        excluded=dict(Counter(r["reason"] for r in result["withheld"])),
        outer_folds=len(folds),
        folds_with_overlap=sum(bool(f["shared_works"]) for f in folds),
        held_with_overlap=sum(len(f["shared_works"]) for f in folds),
        selected=dict(Counter(f["selection"]["added"] or "none" for f in folds)),
        inner_candidates=len(scores),
        full_support=sum(s["strict_eligible"] for s in scores),
        better_on_supported=sum(
            s["paired_loss"] is not None and s["paired_loss"] < s["paired_baseline"] for s in scores
        ),
    )


def run(root, output, *, reference=None):
    dest = output / "masked"
    dest.mkdir(parents=True, exist_ok=False)
    rows, candidates = freeze(root, output, reference=reference)
    results = {}
    for target in TARGETS:
        for scope, isolation in SCOPES.items():
            for design in SPLITS:
                arms = compare(rows, candidates, target=target, design=design, isolation=isolation)
                key = f"{target}-{design.name}-{scope}"
                results[key] = {arm: summary(record) for arm, record in arms.items()}
                for arm, record in arms.items():
                    path = dest / f"{key}-{arm}.json"
                    path.write_text(json.dumps(record, allow_nan=False))
                total = results[key]["combined"]["overall"]
                print(key, total["scored"], total["paired_change"], flush=True)
    (dest / "summary.json").write_text(json.dumps(results, indent=2, allow_nan=False))
    refs = method_references(
        "blocked-validation", "prediction-leakage", "nested-selection", "probability-score"
    )
    (dest / "methods.json").write_text(json.dumps(refs, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Prepared research-data root with CLDF inputs")
    parser.add_argument("output", type=Path, help="Fresh isolated output directory")
    parser.add_argument("--reference", type=Path, help="Optional earlier frame.csv to verify")
    args = parser.parse_args()
    run(args.root, args.output, reference=args.reference)
