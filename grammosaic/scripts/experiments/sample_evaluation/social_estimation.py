"""Compare support and population estimates. Save all scheduled replications."""

import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path
from statistics import mean, stdev

import numpy as np
from research_methods.calibration import calibration
from research_methods.completion import Population
from research_methods.completion_analysis import analyze, attainable
from research_methods.holdouts import Holdout

from .social_background import seed

CONDITIONS = ("visible_x", "visible_z", "unseen_y", "absent")
METHODS = ("observed", "weighted", "fixed", "ranked")
SCHEDULED = 1600
DESIGN = Holdout(name="background", blocks=["source"], folds=3)
EXTRA = ["z", "EA003", "EA004", "EA006", "EA033"]


@cache
def panel(path):
    rows = []
    for r in json.loads(path.read_text()):
        if r["EA005"] and r["EA030"]:
            rows.append(
                dict(
                    source=r["unit_id"],
                    x=int(int(r["EA005"].split("-")[1]) >= 5),
                    z=int(int(r["EA030"].split("-")[1]) >= 6),
                    **{k: r[k] for k in EXTRA[1:]},
                )
            )
    return rows


def probabilities(background):
    return np.array([0.12 + 0.32 * r["x"] + 0.32 * r["z"] for r in background])


def generate(background, i):
    rng = np.random.default_rng(seed(f"gm-social-1/{i}"))
    selected = [background[j] for j in rng.integers(len(background), size=160)]
    y = (rng.random(len(selected)) < probabilities(selected)).astype(int)
    u = rng.random(len(selected))
    x = np.array([r["x"] for r in selected])
    z = np.array([r["z"] for r in selected])
    chances = (0.88 - 0.56 * x, 0.88 - 0.56 * z, 0.88 - 0.56 * y, 1 - x)
    for name, chance in zip(CONDITIONS, chances, strict=True):
        rows = [
            dict(**r, unit_id=str(j), target=int(y[j]) if u[j] < chance[j] else None)
            for j, r in enumerate(selected)
        ]
        yield name, rows, y


def estimate(rows, i):
    f = Population.from_rows(rows, kind="binary", levels=[0, 1])
    opts = dict(imputations=20, event=1, seed=seed(f"gm-social-imputations-1/{i}"))
    (fixed,) = f.donors({"x": "categorical"}, **opts)
    (ranked,) = f.donors(
        dict.fromkeys(["x", *EXTRA], "categorical"),
        **opts,
        required_predictors=["x"],
        selection="training_ranked",
        selection_design=DESIGN,
    )
    plans = dict(
        observed=f.complete_case(), weighted=f.weighted(by=["x"]), fixed=fixed, ranked=ranked
    )
    fits = {
        k: analyze(plan, estimand="simulated society mean", event=1) for k, plan in plans.items()
    }
    bound = attainable(fits["observed"], assumptions="binary outcome")
    limits = [float(bound.minimum.value), float(bound.maximum.value)]
    return dict(
        arms={k: v.summary for k, v in fits.items()},
        selection=ranked.details["selection"],
        unsupported={k: dict(Counter(v.unsupported.values())) for k, v in plans.items()},
        bounds=limits,
    )


def series(task):
    path, directory, start, end = task
    background = panel(path)
    with gzip.open(directory / f"{start:05d}.jsonl.gz", "wt") as file:
        for i in range(start, end):
            for name, rows, truth in generate(background, i):
                result = estimate(rows, i)
                lower = sum(r["target"] or 0 for r in rows)
                count = sum(r["target"] is not None for r in rows)
                np.testing.assert_allclose(
                    result["bounds"], [lower / 160, (lower + 160 - count) / 160], atol=1e-14, rtol=0
                )
                assert result["bounds"][0] <= truth.mean() <= result["bounds"][1]
                if name == "absent":
                    assert all(result["arms"][k]["estimate"] is None for k in METHODS[1:])
                row = dict(
                    i=i,
                    case=name,
                    observed=count,
                    finite=float(truth.mean()),
                    true_mean=float(probabilities(background).mean()),
                    **result,
                )
                file.write(json.dumps(row, allow_nan=False) + "\n")
    return end - start


def old_records(directory):
    plan = json.loads((directory / "design.json").read_text())["estimate"]
    for case, size in plan.items():
        seen = set()
        for path in sorted((directory / "estimate" / case).glob("*.jsonl.gz")):
            with gzip.open(path, "rt") as stream:
                for line in stream:
                    row = json.loads(line)
                    assert row["i"] not in seen
                    seen.add(row["i"])
                    yield case, row["truth"]["truth"], row["arms"]
        assert seen == set(range(size)), (case, size, len(seen))


def new_records(directory):
    ids = defaultdict(set)
    for file in sorted(directory.glob("*.jsonl.gz")):
        with gzip.open(file, "rt") as stream:
            for line in stream:
                row = json.loads(line)
                case = row["case"]
                assert row["i"] not in ids[case]
                ids[case].add(row["i"])
                yield case, row["true_mean"], row["arms"]
    assert set(ids) == set(CONDITIONS)
    assert all(values == set(range(SCHEDULED)) for values in ids.values())


def report(records, out):
    data = defaultdict(list)
    for case, truth, arms in records:
        data[case].append((truth, arms))
    summary = {}
    with (out.with_suffix(".csv")).open("w", newline="") as file:
        table = csv.writer(file)
        table.writerow(
            [
                "case",
                "method",
                "attempted",
                "points",
                "intervals",
                "bias",
                "bias_mcse",
                "rmse",
                "coverage",
                "coverage_mcse",
                "delivered_covered",
                "width",
                "paired_with_fixed",
                "change_absolute_error",
                "change_mcse",
            ]
        )
        for case, group in data.items():
            for key in METHODS:
                reading = calibration(
                    ((y, a[key]) for y, a in group), estimand="generated population"
                )
                diffs = [
                    abs(a[key]["estimate"] - y) - abs(a["fixed"]["estimate"] - y)
                    for y, a in group
                    if all(
                        a[m]["estimate"] is not None and not a[m]["restricted_support"]
                        for m in [key, "fixed"]
                    )
                ]
                comparison = dict(
                    n=len(diffs),
                    mean=mean(diffs) if diffs else None,
                    se=stdev(diffs) / len(diffs) ** 0.5 if len(diffs) > 1 else None,
                )
                summary[f"{case}:{key}"] = dict(reading, change_vs_fixed=comparison)
                table.writerow(
                    [
                        case,
                        key,
                        len(group),
                        reading["bias"]["n"],
                        reading["coverage"]["n"],
                        reading["bias"]["mean"],
                        reading["bias"]["mcse"],
                        reading["rmse"],
                        reading["coverage"]["mean"],
                        reading["coverage"]["mcse"],
                        reading["delivered_and_covered"]["mean"],
                        reading["width"]["mean"],
                        comparison["n"],
                        comparison["mean"],
                        comparison["se"],
                    ]
                )
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2, allow_nan=False))


def run(target, workers):
    target = target.resolve()
    directory = target / "replicates"
    directory.mkdir(exist_ok=True)
    tasks = [(target / "background.json", directory, s, s + 25) for s in range(0, SCHEDULED, 25)]
    count = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(series, tasks):
            count += result
            if count % 100 == 0:
                print("complete independent panels", count, flush=True)
    report(new_records(directory), target / "estimates")


if __name__ == "__main__":
    if sys.argv[1] == "historical":
        report(old_records(Path(sys.argv[2])), Path(sys.argv[3]) / "earlier")
    else:
        run(Path(sys.argv[1]), int(sys.argv[2]))
