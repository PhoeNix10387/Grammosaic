"""Check prepared reads against raw CLDF, using a shared, fixed association ledger."""

import csv
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path


def raw(root, source, table):
    (path,) = (root / "databases" / source / "original").glob(
        f"snapshot-*/upstream/cldf/{table}.csv"
    )
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def frame(root):
    lang = {r["ID"]: r for r in raw(root, "grambank", "languages")}

    def records(name, query):
        db = (root / "associations" / name / "prepared/data.sqlite").resolve()
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
            return con.execute(query).fetchall()

    pairs = records(
        "language-society",
        """SELECT society_object_id,language_object_id
             FROM matches WHERE profile_id='grambank:dplace-dataset-ea'
             AND language_object_id IS NOT NULL ORDER BY 1,2""",
    )
    areas = {
        k: json.loads(a)["area"]
        for k, a in records(
            "geographic-areas",
            "SELECT object_id,data FROM objects WHERE collection_id='dplace-dataset-ea'",
        )
    }
    assert pairs and len(pairs) == len(set(s for s, lang_id in pairs))
    out = []
    for s, lang_id in pairs:
        code = lang_id.split(":")[-1]
        node = lang[code]
        out.append(
            dict(
                s=s.split(":")[-1],
                l=code,
                area=areas[s],
                family=node["Family_level_ID"] or code,
                lineage=node["lineage"] or code,
            )
        )
    return out


def prepared(root, source, key, column):
    from research_data.access import open_database

    with open_database(source, root=root) as db:
        rows = list(
            db.observations([key], columns=[column, "observation_id", "source_missing", "code_id"])
        )
    result = {
        r[column]: (r["observation_id"], None if r["source_missing"] else r["code_id"])
        for r in rows
    }
    assert len(result) == len(rows)
    return result


def main(root, output):
    population = frame(root)
    left = {
        r["Language_ID"]: (r["ID"], r["Code_ID"] or None)
        for r in raw(root, "grambank", "values")
        if r["Parameter_ID"] == "GB043"
    }
    right = {
        r["Soc_ID"]: (r["ID"], None if r["Code_ID"].endswith("-NA") else r["Code_ID"])
        for r in raw(root, "dplace", "data")
        if r["Var_ID"] == "EA076"
    }
    a = prepared(root, "grambank", "GB043", "language_id")
    b = prepared(root, "dplace", "EA076", "society_id")
    for raw_values, cooked in [(left, a), (right, b)]:
        mismatch = [
            k for k in raw_values.keys() | cooked.keys() if cooked.get(k) != raw_values.get(k)
        ]
        assert not mismatch, (
            len(mismatch),
            [(k, raw_values.get(k), cooked.get(k)) for k in mismatch[:3]],
        )
    # Two traversals, one row per link, then one vote per represented language.
    included = [
        (r["s"], r["l"], *left[r["l"]], *right[r["s"]])
        for r in population
        if left.get(r["l"], (None, None))[1] and right.get(r["s"], (None, None))[1]
    ]
    cells = Counter((g, e) for _, _, _, g, _, e in included)
    languages = Counter(lang_id for _, lang_id, *_ in included)
    weights = Counter()
    for _, lang_id, _, g, _, e in included:
        weights[g, e] += 1 / languages[lang_id]
    assert abs(sum(weights.values()) - len(languages)) < 1e-12
    assert len(included) and sum(cells.values()) == len(included)
    with (output / "pairs.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["society", "language", "gb_id", "gb", "ea_id", "ea", "weight"])
        for row in included:
            w.writerow([*row, 1 / languages[row[1]]])
    with (output / "frame.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=population[0])
        w.writeheader()
        w.writerows(population)
    result = dict(
        GB043=len(a),
        EA076=len(b),
        links=len(population),
        complete=len(included),
        languages=len(languages),
        cells=[dict(gb=g, ea=e, n=v, mass=weights[g, e]) for (g, e), v in sorted(cells.items())],
    )
    print({k: v for k, v in result.items() if k != "cells"})
    (output / "snapshot.json").write_text(json.dumps(result, indent=2))
    return hashlib.sha256((output / "frame.csv").read_bytes()).hexdigest()


if __name__ == "__main__":
    import sys

    print(main(*map(Path, sys.argv[1:])))
