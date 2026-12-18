"""Run the declared paired design. One compressed stream per batch of independent populations."""

import argparse
import gzip
import json
import multiprocessing
import random
import time
from pathlib import Path

from .estimators import estimate, forecasts, fully_observed
from .populations import SCENARIOS, generate, stream


def simulate(phase, case, i, path):
    seed = stream(phase, case, i, "analysis")
    rows, truth = generate(phase, case, i, path)
    arms, bounds = estimate(rows, seed)
    y = truth["y"]
    n = len(y)
    arms["full"] = fully_observed(
        [
            {**row, "target": value, "status": "observed"}
            for row, value in zip(rows[:-1], y, strict=True)
        ]
    )
    assert abs(arms["full"]["estimate"] - truth["finite"]) < 1e-12
    observed = [(j, r) for j, r in enumerate(rows[:-1]) if r["target"] is not None]
    total = sum(r["target"] for j, r in observed)
    assert abs(bounds[0] - total / n) < 1e-12
    assert abs(bounds[1] - (total + n - len(observed)) / n) < 1e-12
    assert bounds[0] <= truth["finite"] <= bounds[1]
    assert abs(arms["observed"]["estimate"] - total / len(observed)) < 1e-12
    cells = {
        x: [r["target"] for j, r in observed if r["x"] == x] for x in {r["x"] for r in rows[:-1]}
    }
    if all(cells.values()):
        direct = sum(sum(cells[r["x"]]) / len(cells[r["x"]]) for r in rows[:-1]) / n
        assert abs(direct - arms["weighted"]["estimate"]) < 1e-12
    else:
        assert arms["weighted"]["estimate"] is None
    return dict(i=i, seed=seed, truth=truth, rows=rows, arms=arms, bounds=bounds)


def prediction(phase, case, i, path):
    seed = stream(phase, case, i, "holdout")
    rows, truth = generate(phase, case, i, path)
    # Held-out prediction uses the pre-masking panel. No labels for the outer group
    # are present in either the inputs to selection or the forecast rows.
    study = []
    for j, r in enumerate(rows[:-1]):
        study.append({**r, "target": truth["y"][j], "status": "observed"})
    predictions = {}
    for axis in ("language", "family", "area"):
        labels = sorted({r[axis] for r in study})
        random.Random(stream(phase, case, i, axis)).shuffle(labels)
        held = set(labels[: max(1, len(labels) // 5)])
        train = [r for r in study if r[axis] not in held]
        test = [{k: v for k, v in r.items() if k != "target"} for r in study if r[axis] in held]
        assert train and test and {r[axis] for r in train}.isdisjoint({r[axis] for r in test})
        arms = forecasts(train, test, seed)
        predictions[axis] = dict(ids=[r["unit_id"] for r in test], groups=sorted(held), arms=arms)
    return dict(i=i, seed=seed, rows=study, forecasts=predictions)


def block(job):
    path, phase, case, kind, start, stop = job
    folder = path / phase / case
    folder.mkdir(exist_ok=True, parents=True)
    output = folder / f"{start:05d}.jsonl.gz"
    if output.exists():
        raise FileExistsError(output)
    with gzip.open(output.with_suffix(".partial"), "wt", compresslevel=2) as out:
        for i in range(start, stop):
            if kind == "active":
                from .acquisition import experiment

                record = experiment(phase, case, i)
            else:
                record = (prediction if kind == "prediction" else simulate)(
                    phase, case, i, path / "frame.csv"
                )
            print(json.dumps(record, separators=(",", ":"), allow_nan=False), file=out)
    output.with_suffix(".partial").rename(output)
    return stop - start


def run(path, phase, kind, sizes, workers):
    jobs = [
        (path, phase, c, kind, j, min(j + 50, n)) for c, n in sizes.items() for j in range(0, n, 50)
    ]
    total = sum(sizes.values())
    processed = 0
    t = time.monotonic()
    # Import numerical libraries before forking, with BLAS limited to one thread.
    with multiprocessing.get_context("fork").Pool(workers) as pool:
        for count in pool.imap_unordered(block, jobs):
            processed += count
            if processed % 1000 < count or processed == total:
                print(phase, processed, total, round(time.monotonic() - t, 1), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("phase", choices=["pilot", "check", "estimate", "prediction", "active"])
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.phase in ("pilot", "check"):
        sizes = {k: 120 if args.phase == "pilot" else 2 for k in SCENARIOS}
    else:
        sizes = json.loads((args.path / "design.json").read_text())[args.phase]
    run(args.path, args.phase, args.phase, sizes, args.workers)
