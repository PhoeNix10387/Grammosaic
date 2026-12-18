"""Exploratory two-stage forecasts on the exact masks of social_prediction."""

import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

from research_methods.imputation import donor_distribution, fit_donor_model

from .social_background import FIXED, TARGETS, public_inputs
from .social_prediction import SPLITS


def choose(recipe):
    """Score the composite rule against the same inner baseline denominator."""
    eligible = recipe["baseline_supported_count"]
    best, added = 0.0, None
    for r in sorted(recipe["candidate_scores"], key=lambda x: x["predictor"]):
        if r["supported_count"] < 2:
            continue
        gain = (r["paired_baseline"] - r["paired_loss"]) * r["supported_count"] / (2 * eligible)
        if gain > best:
            best, added = gain, r["predictor"]
    return dict(added=added, inner_expected_gain=best, baseline_n=eligible)


def forecast(train, plan, blind):
    """A missing expanded estimate may use only an actual, identified baseline forecast."""

    def fit(columns):
        return fit_donor_model(
            train, target_kind="binary", predictor_kinds=dict.fromkeys(columns, "categorical")
        )

    def value(response):
        if response["status"] == "supported":
            return mean(d["value"] for d in response["donors"])
        return None

    base = fit([FIXED])
    expanded = fit([FIXED, plan["added"]]) if plan["added"] else None
    for row in blind:
        assert set(row) == {"unit_id", "predictors"}
        standard = value(donor_distribution(base, row))
        point, source = standard, "no_support" if standard is None else "no_extra_selected"
        if standard is not None and expanded is not None:
            prediction = donor_distribution(expanded, row)
            extra = value(prediction)
            if extra is not None:
                point, source = extra, "expanded"
            else:
                source = "baseline_" + prediction["reason"]
        yield dict(point=point, base=standard, source=source)


def metrics(cases):
    valid = [r for r in cases if r["point"] is not None]
    added = [r for r in valid if r["source"] == "expanded"]

    def score(rows, name):
        return mean((r[name] - r["y"]) ** 2 for r in rows) if rows else None

    def difference(rows):
        return score(rows, "point") - score(rows, "base") if rows else None

    return dict(
        total=len(cases),
        sources=dict(Counter(r["source"] for r in cases)),
        scored=len(valid),
        distinct=len({r["row"] for r in valid}),
        expanded=len(added),
        selected=dict(
            Counter(
                (p or "none") for p in {(r["seed"], r["fold"]): r["added"] for r in cases}.values()
            )
        ),
        brier=score(valid, "point"),
        base=score(valid, "base"),
        change=difference(valid),
        expanded_change=difference(added),
    )


def run(root):
    output = root / "conditional"
    output.mkdir(exist_ok=True)
    data = json.loads((root / "background.json").read_text())
    report = {}
    for target in TARGETS:
        rows = list(public_inputs(data, target))
        for spec in SPLITS:
            key = f"{target}-{spec.name}"
            trials = json.loads((root / "masked" / f"{key}.json").read_text())
            result = {}
            for variant in ("social", "combined"):
                cases = []
                for trial in trials:
                    for j, fold in enumerate(trial["folds"]):
                        plan = choose(fold["recipe"][variant])
                        train = [rows[i] for i in fold["train"]]
                        blind = [
                            dict(unit_id=f"blind-{k}", predictors=rows[i]["predictors"])
                            for k, i in enumerate(fold["test"])
                        ]
                        estimates = list(forecast(train, plan, blind))
                        original = {r["row"]: r for r in trial["cases"] if r["fold"] == j}
                        for i, r in zip(fold["test"], estimates, strict=True):
                            assert original[i]["fixed"] == r["base"]
                            assert (r["point"] is None) == (r["base"] is None)
                            cases.append(
                                dict(
                                    seed=trial["seed"],
                                    fold=j,
                                    row=i,
                                    y=original[i]["y"],
                                    **plan,
                                    **r,
                                )
                            )
                (output / f"{key}-{variant}.json").write_text(json.dumps(cases, allow_nan=False))
                result[variant] = dict(
                    total=metrics(cases),
                    by_seed={
                        t["seed"]: metrics([r for r in cases if r["seed"] == t["seed"]])
                        for t in trials
                    },
                )
            report[key] = result
            print(key, result["combined"]["total"])
    (output / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
