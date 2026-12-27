"""Run explicitly from research-methods with python tests/check_completion_groups.py."""

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from math import isclose

import numpy as np

from research_methods.calibration import calibration
from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.completion_groups import event_frontier, group_scenarios, validate_groups

CASES = ["one", "eight", "moderate", "stratified", "selective", "unequal"]
TARGET = "Generating society event share"


def replicate(job):
    case, seed = job
    rng = np.random.default_rng(seed)
    sizes = [1 if case == "one" else 8] * 40
    if case == "unequal":
        sizes = [2, 8] * 20
    strata = ["risk"] if case == "stratified" else []
    probs = np.repeat([0.25, 0.75], 20) if strata else np.full(40, 0.5)
    rho = 0.25 if case == "moderate" else 1
    latent = rng.beta(3 * probs, 3 * (1 - probs)) if rho < 1 else rng.binomial(1, probs)
    outcomes = [rng.binomial(1, p, size=n).tolist() for p, n in zip(latent, sizes, strict=True)]
    observed = set(range(20))
    if strata:
        observed = set(range(15)) | set(range(20, 25))
    if case == "selective":
        observed = set(np.argsort(latent + rng.normal(size=40))[:20])
    rows = [
        dict(unit_id=f"{i:02d}-{j}", group=i, risk=i // 20, target=v if i in observed else None)
        for i, ys in enumerate(outcomes)
        for j, v in enumerate(ys)
    ]
    p = Population.from_rows(rows, kind="binary", levels=[0, 1])
    frontier = event_frontier(p, event=1)
    truth = sum(map(sum, outcomes)) / sum(sizes)
    assert frontier["lower"] <= truth <= frontier["upper"]
    options = dict(seed=seed + 100000, imputations=30, event=1)
    (donor,) = p.donors({k: "categorical" for k in strata}, **options)
    assumptions = dict(
        group="group",
        strata=strata,
        rationale="Simulation under an assumed common distribution within stratum",
        correlation=rho,
        sensitivity_log_odds=1,
        **options,
    )
    if seed == 7200:
        folds = validate_groups(p, **assumptions)["folds"]
        for method in ("multilevel", "group_donor", "multilevel_shift"):
            scores = [
                f["methods"][method] for f in folds if "unsupported" not in f["methods"][method]
            ]
            print(
                "holdout",
                case,
                method,
                len(scores),
                np.mean([abs(s["share_error"]) for s in scores]),
                np.mean([s["brier"] for s in scores]),
                flush=True,
            )
    model, whole, shift = group_scenarios(p, **assumptions)
    results = {}
    for arm in (p.complete_case(), p.weighted(by=strata), donor, model, whole, shift):
        a = analyze(arm, event=1, cluster="group", estimand=TARGET)
        results[arm.method] = a.summary
        # Independent check via group totals rather than individual influences.
        if arm.method in ("group_donor", "multilevel") and not arm.unsupported:
            values = arm.original_values()
            counts = np.add.reduceat(
                [values[r["unit_id"]] for r in rows], np.cumsum([0] + sizes[:-1])
            )
            point = counts.sum() / sum(sizes)
            var = 40 / 39 * sum((counts - point * np.array(sizes)) ** 2) / sum(sizes) ** 2
            assert isclose(a.sets[0].point, point)
            assert isclose(a.sets[0].variance or 0, var, abs_tol=1e-16)
    return results


def report(case, runs):
    for name, items in runs.items():
        c = calibration(items, estimand=TARGET)
        stats = ["bias", "width", "coverage", "delivered_and_covered", "interval_availability"]
        print(
            case,
            name,
            c["attempts"],
            c["without_estimate"],
            c["without_interval"],
            *(f"{c[k]['mean']:.5f}+/-{c[k]['mcse']:.5f}" for k in stats),
            flush=True,
        )


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=6) as pool:
        for case in CASES:
            runs = defaultdict(list)
            for result in pool.map(replicate, [(case, i) for i in range(7200, 7600)]):
                for name, item in result.items():
                    runs[name].append((0.5, item))
            report(case, runs)
