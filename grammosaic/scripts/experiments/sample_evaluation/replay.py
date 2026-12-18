"""Replay an a priori positional sample from archived seeds; export draws to an R verifier."""

import csv
import gzip
import json
import sys
from pathlib import Path

from research_methods.completion import Population

from .estimators import candidates
from .simulation import simulate


def replay(root):
    with (
        (root / "replications.csv").open("w", newline="") as summary,
        (root / "draws.csv").open("w", newline="") as draws,
    ):
        a, b = csv.writer(summary), csv.writer(draws)
        a.writerow(["key", "method", "point", "lo", "hi"])
        b.writerow(["key", "m", "cluster", "unit", "x", "y"])
        for case in json.loads((root / "design.json").read_text())["estimate"]:
            with gzip.open(root / "estimate" / case / "00000.jsonl.gz", "rt") as f:
                for i in range(10):
                    record = json.loads(next(f))
                    fresh = simulate("estimate", case, i, root / "frame.csv")
                    assert json.loads(json.dumps(fresh, allow_nan=False)) == record
                    rows = fresh["rows"]
                    frame = Population.from_rows(rows, kind="binary", levels=[0, 1])
                    for name, result in fresh["arms"].items():
                        key = f"{case}/{i}/{name}"
                        if result["status"] != "estimated":
                            assert result["status"] == "unsupported"
                            continue
                        a.writerow([key, name, result["estimate"], *result["interval"]])
                        if name in ("fixed", "ranked"):
                            opts = {"x": "categorical"} if name == "fixed" else candidates()[0]
                            (plan,) = frame.donors(
                                opts,
                                seed=fresh["seed"],
                                imputations=20,
                                event=1,
                                required_predictors=["x"],
                                selection="prespecified" if name == "fixed" else "training_ranked",
                            )
                            values = [
                                plan.original_values(j) for j in range(len(plan.repetitions) or 1)
                            ]
                        else:
                            values = [frame.values]
                        for m, ys in enumerate(values):
                            for j, r in enumerate(rows[:-1]):
                                y = fresh["truth"]["y"][j] if name == "full" else ys[r["unit_id"]]
                                b.writerow([key, m, r["language"], j, r["x"], y])
    print("90 seeded replays matched all raw trial records")


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
