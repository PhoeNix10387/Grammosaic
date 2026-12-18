"""Generate independent society frames without importing any method under test."""

import csv
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256

import numpy as np

SCENARIOS = (
    "complete",
    "random",
    "observed",
    "unseen",
    "absent",
    "weak",
    "dependent",
    "null",
    "network",
)


# Each scenario has an independent sequence of populations. Every arm sees the same frame.
def stream(phase, case, trial, part):
    label = f"gm17.v2/{phase}/{case}/{trial}/{part}".encode()
    return int.from_bytes(sha256(label).digest()[:8], "big")


@lru_cache
def panel(snapshot):
    grouped = defaultdict(list)
    with snapshot.open() as f:
        for row in csv.DictReader(f):
            grouped[row["l"]].append(row)
    return list(grouped.values())


def generate(phase, case, trial, snapshot):
    rng = np.random.default_rng(stream(phase, case, trial, "truth"))
    if case == "network":
        groups = panel(snapshot)
        sample = [row for j in rng.choice(len(groups), 96, replace=False) for row in groups[j]]
    else:
        sample = []
        for j in range(48):
            family = j % 8
            area = family // 2 if case == "dependent" else j // 8
            count = (6 if family < 2 else 1) if case == "dependent" else 2
            for k in range(count):
                sample.append(
                    dict(
                        l=str(j),
                        s=f"{j}.{k}",
                        family=str(family),
                        area=str(area),
                        lineage=f"{family}/{j}",
                    )
                )
    n = len(sample)
    x, z, w = rng.integers(2, size=(3, n))
    shocks = {}

    def shock(label):
        if label not in shocks:
            shocks[label] = rng.choice([-1, 1])
        return shocks[label]

    def structure(r):
        path = r["lineage"].split("/")
        return (
            0.09 * sum(shock(("node", g)) for g in path) / len(path)
            + 0.08 * shock(("area", r["area"]))
            + 0.04 * shock(("source", r["area"], r["family"]))
        )

    inherited = np.array([structure(r) for r in sample])
    repeated = np.array([shock(("language", r["l"])) for r in sample])
    pressure = case in ("dependent", "network")
    quality = 0 if case == "null" else 0.18
    effect = quality * (2 * x - 1) + (0.07 if case != "null" else 0) * (2 * z - 1)
    if case == "dependent":
        effect *= np.array([1 if r["area"] == "0" else -0.7 for r in sample])
    p = 0.5 + effect + 0.03 * repeated + (inherited if pressure else 0)
    assert p.min() > 0 and p.max() < 1
    latent = rng.random(n) < p
    y = latent ^ (rng.random(n) < (0.12 if case == "weak" else 0))
    proxy = x ^ (rng.random(n) < (0.38 if case == "weak" else 0))
    chance = {
        "complete": np.ones(n),
        "random": np.full(n, 0.63),
        "unseen": 0.92 - 0.66 * y,
        "absent": 1 - x,
        "weak": 0.83 - 0.53 * x,
        "dependent": 0.88 - 0.65 * x,
        "network": 0.85 - 0.50 * x,
    }.get(case, 0.92 - 0.59 * x)
    seen = rng.random(n) < chance
    # Known non-applicable rows are outside the estimand, even without a target.
    rows = [
        dict(
            unit_id=r["s"],
            language=r["l"],
            family=r["family"],
            area=r["area"],
            x=int(proxy[i]),
            z=int(z[i]),
            w=int(w[i]),
            target=int(y[i]) if seen[i] else None,
            status="observed" if seen[i] else "missing",
        )
        for i, r in enumerate(sample)
    ]
    rows.append(dict(unit_id="not-applicable", status="inapplicable"))
    private = dict(
        y=y.astype(int).tolist(),
        latent=latent.astype(int).tolist(),
        x=x.tolist(),
        response=chance.tolist(),
        truth=0.5,
        finite=float(y.mean()),
    )
    return rows, private
