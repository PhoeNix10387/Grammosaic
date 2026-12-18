"""Evaluate dependence at a fixed target with independent score and covariance checks."""

import csv
import gzip
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from research_data.edge import EdgeReader
from research_methods.dependence.inference import ClusterDesign, variance_projection
from research_methods.dependence.phylogeny import bm_branch_basis
from scipy.stats import norm, t

from .snapshot import frame, raw

REPETITIONS = 10_000
SCENARIOS = {
    "independent": {},
    "repeats": {"language": 0.35},
    "family": {"family": 0.30},
    "lineage": {"phylogeny": 0.30},
    "location": {"spatial": 0.30},
    "blocks": {"family": 0.20, "area": 0.20},
    "combined": {"language": 0.10, "phylogeny": 0.20, "area": 0.10, "spatial": 0.20},
    "crossed": {"language": 0.30, "society": 0.30},
    "single": {"family": 0.20},
}
ORDINARY = ["row", "language", "family", "area", "family+area"]


def snapshot(root, previous, target):
    """Retain original social coordinates and one unambiguous tip per language."""
    original = frame(root)
    with (previous / "frame.csv").open() as f:
        if original != list(csv.DictReader(f)):
            raise ValueError("The earlier relation ledger has changed")
    places = {r["ID"]: r for r in raw(root, "dplace", "societies")}
    tips = defaultdict(list)
    with EdgeReader(root / "databases/edge/prepared/data.sqlite") as db:
        for r in db.languages():
            tips[r["glottocode"]].append(r["language_id"])
        tree = db.tree("STATE_1")
    rows, excluded = [], []
    for r in original:
        place, matches = places[r["s"]], tips[r["l"]]
        if len(matches) != 1:
            excluded.append([r["s"], r["l"], "ambiguous_tip" if matches else "no_tip"])
        elif not (place["Latitude"] and place["Longitude"]):
            excluded.append([r["s"], r["l"], "no_coordinates"])
        else:
            rows.append(
                dict(
                    row=r["s"],
                    society=r["s"],
                    language=r["l"],
                    area=r["area"],
                    family=r["family"],
                    tip=matches[0],
                    point=[float(place[k]) for k in ("Latitude", "Longitude")],
                )
            )
    (target / "members.json").write_text(json.dumps({"used": rows, "excluded": excluded}))
    return rows, tree


def lineage(rows, tree):
    """The generator uses original ancestors, the projection uses the packaged BM basis."""
    nodes = {v["node_id"]: v for v in tree["nodes"]}
    leaf = {v["language_id"]: v["node_id"] for v in tree["leaves"]}
    paths = {}
    for key in sorted({r["tip"] for r in rows}):
        node = leaf[key]
        path = []
        while node is not None:
            path.append(node)
            node = nodes[node]["parent_id"]
        depth = 0.0
        steps = []
        for node in reversed(path):
            if nodes[node]["parent_id"] is not None:
                depth += float(nodes[node]["branch_length"])
            steps.append((node, depth))
        paths[key] = steps
    depth = {k: p[-1][1] for k, p in paths.items()}
    basis = bm_branch_basis(
        paths,
        depth,
        [
            {"phylogeny_reference_id": "edge:" + r["tip"], "donor_glottocode": r["tip"]}
            for r in rows
        ],
    )
    # Sum unscaled shared branches for each pair, independently of sparse loadings.
    segments = defaultdict(list)
    for i, r in enumerate(rows):
        for node, _ in paths[r["tip"]][1:]:
            segments[node].append(i)
    common = np.zeros((len(rows), len(rows)))
    for node, indices in segments.items():
        common[np.ix_(indices, indices)] += float(nodes[node]["branch_length"])
    sd = np.sqrt(np.diag(common))
    return common / np.outer(sd, sd), basis


def spatial(rows):
    # atan2 of cross and dot products is independent of the projection's haversine.
    lat, lon = np.radians(np.array([r["point"] for r in rows])).T
    u = np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    angle = np.arctan2(np.linalg.norm(np.cross(u[:, None], u[None, :]), axis=2), u @ u.T)
    return np.exp(-6371.0088 * angle / 1000)


def covariance(rows, matrices, components, fraction):
    independent = 1 - fraction * sum(components.values())
    c = independent * np.eye(len(rows))
    options = {"independent": independent, "grouped": {}}
    keys = [r["row"] for r in rows]
    for field, marginal in components.items():
        v = marginal * fraction
        if field == "phylogeny":
            matrix, basis = matrices[field]
            options[field] = (v, keys, basis)
        elif field == "spatial":
            matrix = matrices[field]
            options[field] = (v, 1000, {r["row"]: r["point"] for r in rows})
        else:
            labels = {r["row"]: r[field] for r in rows}
            options["grouped"][field] = (v, labels)
            matrix = np.equal.outer(list(labels.values()), list(labels.values()))
        c += v * matrix
    # Check means and a signed contrast with differently ordered keys.
    for a in [
        np.ones(len(keys)) / len(keys),
        np.array([(-1.0) ** i / len(keys) for i in range(len(keys))]),
    ]:
        result = variance_projection(dict(zip(reversed(keys), a[::-1], strict=True)), **options)
        np.testing.assert_allclose(result["variance"], a @ c @ a, rtol=1e-10, atol=1e-13)
    np.testing.assert_allclose(np.diag(c), 1)
    return c


def simulation(name, n, covariance):
    seed = int.from_bytes(hashlib.sha256(f"gm-dependence-1/{name}".encode()).digest()[:8], "big")
    generator = np.random.default_rng(seed)
    # Dependence supplied only to the generator and the named oracle checks.
    return np.linalg.cholesky(covariance) @ generator.standard_normal((n, REPETITIONS))


def historical(root):
    data = {}
    labels = None
    for path in sorted((root / "estimate/dependent").glob("*.jsonl.gz")):
        with gzip.open(path, "rt") as raw_records:
            for line in raw_records:
                record = json.loads(line)
                panel = [
                    {k: r[k] for k in ("language", "area", "family")} | {"row": r["unit_id"]}
                    for r in record["rows"]
                    if r["status"] != "inapplicable"
                ]
                if labels is None:
                    labels = panel
                assert labels == panel and record["i"] not in data
                assert record["truth"]["truth"] == 0.5
                data[record["i"]] = record["truth"]["y"], record["arms"]["full"]
    assert sorted(data) == list(range(5200))
    y, reported = zip(*(data[k] for k in sorted(data)), strict=True)
    return labels, np.array(y, dtype=float).T, reported


def direct_check(parts, scores, result):
    """Independent sum over observation pairs on the first and last replicates."""
    for i in [0, len(result) - 1]:
        if min(len(set(g)) for g in parts) <= 1:
            assert np.isnan(result[i])
            continue
        v = 0
        for term in [*parts] + ([list(zip(*parts, strict=True))] if len(parts) > 1 else []):
            groups = defaultdict(list)
            for key, score in zip(term, scores[:, i], strict=True):
                groups[key].append(score)
            n = len(groups)
            accum = math.fsum(a * b for values in groups.values() for a in values for b in values)
            v += (-1 if isinstance(term[0], tuple) else 1) * accum * n / (n - 1)
        if v > 1e-16:
            np.testing.assert_allclose(v, result[i], rtol=1e-10, atol=1e-14)
        else:
            assert np.isnan(result[i])


def mean_se(x):
    return (
        float(x.mean()) if len(x) else None,
        float(x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 1 else None,
    )


def evaluate(target, case, response, rows, y, designs, expected=None, known=None):
    truth = 0.5 if response == "binary" else 0.0
    estimates = y.mean(axis=0)
    n = len(estimates)
    scores = (y - estimates) / len(rows)
    records = []
    arrays = {"mean": estimates}
    baseline = None
    approaches = {}
    for method in designs:
        parts = [[row[k] for row in rows] for k in method.split("+")]
        design = ClusterDesign(*parts)
        variance = design.variances(scores)
        direct_check(parts, scores, variance)
        approaches[method] = (variance, t.ppf(0.975, design.df) if design.df else np.nan, design)
    for label, cov in (known or {}).items():
        if response == "binary":
            # Zero threshold normal probability. The variance is exact, a normal
            # interval for the average is not generally exact.
            cov = np.arcsin(np.clip(cov, -1, 1)) / (2 * np.pi)
            np.fill_diagonal(cov, 0.25)
        approaches[label] = (np.full(n, cov.mean()), norm.ppf(0.975), None)

    for method, (variance, critical, design) in approaches.items():
        radius = critical * np.sqrt(variance)
        arrays[method] = radius
        if expected and method == "language":
            np.testing.assert_allclose(
                estimates, [x["estimate"] for x in expected], atol=1e-13, rtol=0
            )
            np.testing.assert_allclose(
                np.column_stack([estimates - radius, estimates + radius]),
                [x["interval"] for x in expected],
                atol=1e-10,
                rtol=0,
            )
        ok = np.isfinite(radius)
        covered = ok & (np.abs(estimates - truth) <= radius)
        if baseline is None:
            baseline = covered
        coverage, se = mean_se(covered[ok])
        width, se_width = mean_se(2 * radius[ok])
        delta, delta_se = mean_se(covered.astype(float) - baseline)
        error, se_bias = mean_se(estimates - truth)
        records.append(
            dict(
                case=case,
                response=response,
                method=method,
                attempts=n,
                points=int(np.isfinite(estimates).sum()),
                intervals=int(ok.sum()),
                covered=int(covered.sum()),
                coverage=coverage,
                mcse=se,
                delivered_covered=float(covered.mean()),
                width=width,
                width_mcse=se_width,
                bias=error,
                bias_mcse=se_bias,
                sd=float(estimates.std(ddof=1)),
                paired_change=delta,
                change_mcse=delta_se,
                df=design.df if design else None,
                no_interval=n - int(ok.sum()),
                reason=(
                    ""
                    if ok.all()
                    else "insufficient_groups"
                    if design and not design.df
                    else "invalid_sampling_variance"
                ),
                groups=design.concentration() if design else [],
            )
        )
    np.savez_compressed(target / f"{case}-{response}.npz", **arrays)
    return records


def run(root, previous, target):
    target.mkdir(parents=True, exist_ok=True)
    panel, y, expected = historical(previous)
    measures = evaluate(target, "original", "binary", panel, y, ORDINARY, expected=expected)
    print("checked historical intervals", len(expected), flush=True)
    primary, tree = snapshot(root, previous, target)
    matrices = {"phylogeny": lineage(primary, tree), "spatial": spatial(primary)}
    for case, components in SCENARIOS.items():
        designs = ORDINARY
        rows = primary
        if case == "crossed":
            rows = [
                dict(row=f"{i}-{j}", language=i, society=(5 * i + j) % 50)
                for i in range(40)
                for j in range(5)
            ]
            designs = ["row", "language", "society", "language+society"]
        elif case == "single":
            rows = [dict(row=i, family=0) for i in range(96)]
            designs = ["row", "family"]
        c = covariance(rows, matrices, components, 1)
        known = {"known": c, "half": covariance(rows, matrices, components, 0.5)}
        typical = simulation(case, len(rows), c)
        for name, response in [("continuous", typical), ("binary", (typical > 0).astype(float))]:
            measures.extend(evaluate(target, case, name, rows, response, designs, known=known))
        print(case, len(rows), REPETITIONS, flush=True)
    with (target / "estimates.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(measures[0]))
        w.writeheader()
        for r in measures:
            w.writerow(dict(r, groups=json.dumps(r["groups"])))
    (target / "metrics.json").write_text(json.dumps(measures, indent=2, allow_nan=False))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
