"""External scoring of completed replicates. Standard library only, no estimator imports."""

import csv
import gzip
import json
from collections import Counter, defaultdict
from math import ceil, sqrt
from pathlib import Path
from statistics import NormalDist, fmean, stdev

ARMS = ("observed", "weighted", "fixed", "ranked")


def records(folder, expected):
    seen = set()
    if list(folder.glob("*.partial")):
        raise ValueError(f"Incomplete files in {folder}")
    for chunk in sorted(folder.glob("*.jsonl.gz")):
        with gzip.open(chunk, "rt") as f:
            for line in f:
                obj = json.loads(line)
                assert obj["i"] not in seen
                seen.add(obj["i"])
                yield obj
    if seen != set(range(expected)):
        raise ValueError(f"{folder}: {len(seen)} of {expected} trials")


def table(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def average(xs):
    return fmean(xs) if xs else None


def se(xs):
    return stdev(xs) / sqrt(len(xs)) if len(xs) > 1 else None


def compare(xs, n_tests):
    if len(xs) < 2:
        return (None, None)
    delta = NormalDist().inv_cdf(1 - 0.025 / n_tests) * se(xs)
    return (average(xs) - delta, average(xs) + delta)


def summarize(folder, n, tests):
    data = defaultdict(lambda: defaultdict(list))
    statuses = defaultdict(Counter)
    for trial in records(folder, n):
        truth = trial["truth"]
        reference = trial["arms"]["observed"]["estimate"]
        assert truth["finite"] == sum(truth["y"]) / len(truth["y"])
        assert trial["bounds"][0] <= truth["finite"] <= trial["bounds"][1]
        for arm, row in trial["arms"].items():
            statuses[arm][row["status"]] += 1
            d = data[arm]
            d["unsupported"].append(row["no_support"] / len(truth["y"]))
            if row["status"] == "unsupported":
                assert row["estimate"] is None
            if row["estimate"] is None or row["restricted_support"]:
                continue
            err = row["estimate"] - truth["truth"]
            d["errors"].append(err)
            d["finite"].append(abs(row["estimate"] - truth["finite"]))
            if reference is not None:
                d["gap"].append(abs(err) - abs(reference - truth["truth"]))
            if row["interval"] is not None:
                a, b = row["interval"]
                assert a <= b and row["interval_mass"] == 0.95
                d["width"].append(b - a)
                d["covered"].append(int(a <= truth["truth"] <= b))
            if arm == "ranked":
                d["z"].append(int("z" in row["selection"]["selected_predictors"]))
                d["w"].append(int("w" in row["selection"]["selected_predictors"]))
    for arm in ("full", *ARMS) if "full" in data else ARMS:
        d = data[arm]
        x = d["errors"]
        absdiff = d["gap"]
        lower, upper = compare(absdiff, tests)
        v = d["covered"]
        squared = [e * e for e in x]
        rmse = sqrt(fmean(squared)) if x else None
        yield dict(
            scenario=folder.name,
            arm=arm,
            n=n,
            point=len(x),
            intervals=len(v),
            covered=sum(v),
            coverage=average(v),
            se_coverage=se(v),
            delivered_covered=sum(v) / n,
            width=average(d["width"]),
            se_width=se(d["width"]),
            bias=average(x),
            se_bias=se(x),
            rmse=rmse,
            se_rmse=se(squared) / (2 * rmse) if len(x) > 1 and rmse else None,
            finite_mae=average(d["finite"]),
            unsupported=average(d["unsupported"]),
            matched=len(absdiff),
            delta_mae=average(absdiff),
            se_delta=se(absdiff),
            simultaneous_low=lower,
            simultaneous_high=upper,
            z=average(d["z"]),
            w=average(d["w"]),
            outcomes=json.dumps(statuses[arm], sort_keys=True),
        )


def plan(root):
    scenarios = sorted(p.name for p in (root / "pilot").iterdir() if p.is_dir())
    if len(scenarios) != 9:
        raise ValueError("Incomplete pilot")
    rows = []
    sizes = {}
    for c in scenarios:
        cond = list(summarize(root / "pilot" / c, 120, 27))
        rows += cond
        sizes[c] = min(
            10000,
            max(
                1900,
                100
                * ceil(
                    max(
                        max(
                            (r["se_coverage"] or 0) ** 2 * r["intervals"] / 0.005**2,
                            (r["se_delta"] or 0) ** 2 * r["matched"] / 0.002**2,
                        )
                        for r in cond
                        if r["arm"] in ARMS
                    )
                    / 100
                ),
            ),
        )
    table(root / "pilot.csv", rows)
    # Prediction reuses no estimation populations; this is a descriptive audit of transport.
    (root / "design.json").write_text(
        json.dumps(
            dict(
                estimate=sizes,
                prediction={c: 1900 for c in ["network", "dependent", "observed", "weak", "null"]},
                active={"additive": 2500, "joint": 2500},
            ),
            indent=2,
        )
    )
    print("predeclared sizes", sizes, sum(sizes.values()))


def predictions(root, sizes):
    results = []
    groups = defaultdict(lambda: [0, 0, 0.0, 0.0])
    for name, n in sizes.items():
        ag = defaultdict(lambda: defaultdict(list))
        for item in records(root / "prediction" / name, n):
            by_id = {r["unit_id"]: r for r in item["rows"]}
            for axis, fold in item["forecasts"].items():
                assert set(fold["ids"]) == {
                    k for k, r in by_id.items() if r[axis] in fold["groups"]
                }
                loss = defaultdict(dict)
                for arm, run in fold["arms"].items():
                    acc = ag[axis, arm]
                    residual = []
                    for k, p in zip(fold["ids"], run["predictions"], strict=True):
                        r = by_id[k]
                        g = groups[name, axis, arm, r[axis]]
                        g[0] += 1
                        if p is None:
                            continue
                        assert 0 <= p <= 1
                        error = p - r["target"]
                        residual.append(error)
                        g[1] += 1
                        g[2] += error**2
                        g[3] += error
                        loss[arm][k] = error**2
                    acc["fraction"].append(len(residual) / len(fold["ids"]))
                    if residual:
                        acc["loss"].append(fmean(e * e for e in residual))
                        acc["bias"].append(fmean(residual))
                common = sorted(loss["fixed"].keys() & loss["ranked"].keys())
                if common:
                    ag[axis, "ranked"]["delta"].append(
                        fmean(loss["ranked"][k] - loss["fixed"][k] for k in common)
                    )
        for (axis, arm), d in ag.items():
            results.append(
                dict(
                    scenario=name,
                    axis=axis,
                    arm=arm,
                    n=n,
                    available=len(d["loss"]),
                    support=average(d["fraction"]),
                    brier=average(d["loss"]),
                    mcse=se(d["loss"]),
                    calibration_bias=average(d["bias"]),
                    pairs=len(d["delta"]),
                    change=average(d["delta"]),
                    se_change=se(d["delta"]),
                )
            )
    table(root / "prediction.csv", results)
    table(
        root / "groups.csv",
        [
            dict(
                scenario=c,
                axis=x,
                arm=a,
                group=g,
                total=total,
                scored=count,
                brier=s / count if count else None,
                bias=b / count if count else None,
            )
            for (c, x, a, g), (total, count, s, b) in sorted(groups.items())
        ],
    )


def evidence(root, sizes):
    from itertools import product

    results = []
    for case, n in sizes.items():
        values = defaultdict(lambda: defaultdict(list))
        for task in records(root / "active" / case, n):

            def value(bits, task=task, case=case):
                a, b, _, d, e, _ = bits
                base = sum(w * x for w, x in zip(task["weights"], bits, strict=True))
                return base + (12 * abs(a - d) - 8 * abs(b - e) if case == "joint" else 0)

            truth = value([task["truth"][k] for k in "abcdef"])
            all_cases = {bits: value(bits) for bits in product((0, 1), repeat=6)}
            initial = max(all_cases.values()) - min(all_cases.values())
            delta = {}
            for arm, steps in task["trials"].items():
                remaining = all_cases
                assert len(steps) == 3 and len({step["source"] for step in steps}) == 3
                for j, step in enumerate(steps, 1):
                    s = step["source"]
                    state = task["access"][s]
                    before = max(remaining.values()) - min(remaining.values())
                    if state == "adopted":
                        cols = ["abcdef".index(k) for k in task["sources"][s]]
                        remaining = {
                            b: v
                            for b, v in remaining.items()
                            if all(b[h] == task["truth"]["abcdef"[h]] for h in cols)
                        }
                    lower, upper = min(remaining.values()), max(remaining.values())
                    report = step["after"]
                    assert [lower, upper, len(remaining)] == [
                        report["lower"],
                        report["upper"],
                        report["cases"],
                    ]
                    assert lower <= truth <= upper and report["width"] == upper - lower
                    d = values[arm, j]
                    d["shrink"].append(1 - (upper - lower) / initial)
                    d["wrong"].append(int((lower > 0 and truth <= 0) or (upper < 0 and truth >= 0)))
                    d["direction"].append(int(lower > 0 or upper < 0 or lower == upper))
                    d["empty"].append(int(before == upper - lower))
                    d["failed"].append(int(state != "adopted"))
                    delta[arm, j] = d["shrink"][-1]
            for (arm, j), result in delta.items():
                if arm != "joint":
                    values[arm, j]["compare"].append(delta["joint", j] - result)
        for (arm, j), d in values.items():
            lower, upper = compare(d["compare"], 6)
            results.append(
                dict(
                    scenario=case,
                    strategy=arm,
                    cost=j,
                    n=n,
                    shrink=average(d["shrink"]),
                    resolved=average(d["direction"]),
                    wrong=sum(d["wrong"]),
                    no_information=average(d["empty"]),
                    failed=average(d["failed"]),
                    joint_gain=average(d["compare"]),
                    mcse=se(d["compare"]),
                    adjusted_low=lower if j == 3 else None,
                    adjusted_high=upper if j == 3 else None,
                )
            )
    table(root / "acquisition.csv", results)


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    if sys.argv[2] == "plan":
        plan(root)
    else:
        design = json.loads((root / "design.json").read_text())
        if sys.argv[2] == "estimate":
            table(
                root / "estimates.csv",
                [
                    row
                    for c, n in design["estimate"].items()
                    for row in summarize(root / "estimate" / c, n, 3 * len(design["estimate"]))
                ],
            )
        elif sys.argv[2] == "prediction":
            predictions(root, design["prediction"])
        elif sys.argv[2] == "active":
            evidence(root, design["active"])
        else:
            raise ValueError("Unknown stage")
