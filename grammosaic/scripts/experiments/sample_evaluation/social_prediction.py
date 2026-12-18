"""Independent outer masks with source purging and inner-only donor selection."""

import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

from research_methods.holdouts import Holdout, split_records
from research_methods.imputation import donor_distribution, fit_donor_model
from research_methods.method_references import method_references

from .social_background import FIXED, LANGUAGE, SOCIAL, TARGETS, public_inputs

SPLITS = (
    Holdout(name="within", blocks=["language"], within=["family"]),
    Holdout(name="family", blocks=["family"]),
    Holdout(name="area", blocks=["area", "language"]),
)
SEEDS = (918071, 918093, 918117)


def predictions(train, requests, inner, seed):
    """The computation receives no true outcomes at test, nor original test IDs."""
    models = {}
    recipes = {}
    for name, extra in (("fixed", ()), ("social", SOCIAL), ("combined", (*SOCIAL, *LANGUAGE))):
        model = fit_donor_model(
            train,
            target_kind="binary",
            predictor_kinds=dict.fromkeys([FIXED, *extra], "categorical"),
            required_predictors=[FIXED],
            selection="training_ranked" if extra else "prespecified",
            selection_design=inner if extra else None,
            selection_seed=seed,
        )
        models[name] = model
        recipes[name] = model.selection
        assert model.observed_training_ids == {r["unit_id"] for r in train}
    global_rate = mean(r["target"] for r in train) if train else None

    def forecast(row):
        assert set(row) == {"unit_id", "predictors"}
        values = {"global": global_rate}
        for key, m in models.items():
            reading = donor_distribution(m, row)
            values[key] = (
                mean(d["value"] for d in reading["donors"])
                if reading["status"] == "supported"
                else None
            )
            values[key + "_reason"] = reading["reason"]
        return values

    return [forecast(r) for r in requests], recipes


def masked(rows, spec, seed):
    outer = spec.model_copy(update=dict(purge_links=["publications"], folds=5))
    inner = outer.model_copy(update=dict(folds=3))
    split = split_records(rows, unit="unit_id", target="target", design=outer, seed=seed)
    details = []
    cases = []
    for j, part in enumerate(split.partitions):
        training = [rows[i] for i in part.train]
        hidden = [rows[i] for i in part.test]
        assert not ({r["language"] for r in training} & {r["language"] for r in hidden})
        references = set().union(*(r["publications"] for r in training))
        assert not any(references.intersection(r["publications"]) for r in hidden)
        for name in spec.blocks:
            assert not ({r[name] for r in training} & {r[name] for r in hidden})
        for name in spec.within:
            assert {r[name] for r in training} >= {r[name] for r in hidden}
        test = [
            dict(unit_id=f"blind-{k}", predictors=r["predictors"]) for k, r in enumerate(hidden)
        ]
        forecasts, recipe = predictions(training, test, inner, seed + j)
        details.append(dict(train=part.train, test=part.test, purged=part.purged, recipe=recipe))
        for i, prediction in zip(part.test, forecasts, strict=True):
            cases.append(
                {
                    "row": i,
                    "fold": j,
                    "unit": rows[i]["unit_id"],
                    "y": rows[i]["target"],
                    **prediction,
                }
            )
    assert len(rows) == len(cases) + len(split.ineligible)
    assert len({r["row"] for r in cases}) == len(cases)
    return dict(
        spec=outer.model_dump(), seed=seed, folds=details, withheld=split.ineligible, cases=cases
    )


def summary(trials):
    rows = [r for trial in trials for r in trial["cases"]]

    def calculate(name):
        valid = [r for r in rows if r[name] is not None]
        paired = [r for r in valid if r["fixed"] is not None]

        def loss(r, key):
            return (r[key] - r["y"]) ** 2

        return dict(
            supported=len(valid),
            held_out=len(rows),
            distinct=len({r["row"] for r in valid}),
            missing=dict(Counter(r[name + "_reason"] for r in rows if r[name] is None)),
            brier=mean(loss(r, name) for r in valid) if valid else None,
            bias=mean(r[name] - r["y"] for r in valid) if valid else None,
            paired=len(paired),
            paired_change=mean(loss(r, name) - loss(r, "fixed") for r in paired)
            if paired
            else None,
            selected=(
                dict(
                    Counter(
                        "+".join(f["recipe"][name]["selected_predictors"])
                        for p in trials
                        for f in p["folds"]
                    )
                )
                if name != "global"
                else {}
            ),
        )

    return {key: calculate(key) for key in ("global", "fixed", "social", "combined")}


def run(root):
    data = json.loads((root / "background.json").read_text())
    targetdir = root / "masked"
    targetdir.mkdir(exist_ok=True)
    results = {}
    for target in TARGETS:
        rows = list(public_inputs(data, target))
        for design in SPLITS:
            key = f"{target}-{design.name}"
            trials = [masked(rows, design, seed) for seed in SEEDS]
            results[key] = dict(
                total=summary(trials),
                seeds=[summary([t]) for t in trials],
                unavailable=dict(Counter(v for t in trials for v in t["withheld"].values())),
            )
            (targetdir / f"{key}.json").write_text(json.dumps(trials, allow_nan=False))
            print(key, results[key]["total"]["combined"], flush=True)
    (targetdir / "summary.json").write_text(json.dumps(results, indent=2, allow_nan=False))
    refs = method_references(
        "blocked-validation", "prediction-leakage", "nested-selection", "probability-score"
    )
    (targetdir / "methods.json").write_text(json.dumps(refs, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
