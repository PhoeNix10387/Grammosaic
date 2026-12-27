"""Freeze the WALS 63A/64A cohort used for the controlled spatial comparison."""

import argparse
import csv
from pathlib import Path

from research_data.access import open_database
from research_data.linking import open_language_references
from research_methods.models import bayesian_regression as br


def codes(db, variable):
    observations = {}
    for row in db.table("observations", filters={"variable_id": variable}):
        key = row["language_id"]
        if row["source_missing"] or key in observations:
            raise ValueError(f"Expected one recorded value per language for {variable}: {key}")
        observations[key] = row["code_id"]
    return observations


def freeze(root, out):
    out.mkdir(mode=0o700)
    with open_database("wals", root=root) as db:
        x, y = codes(db, "63A"), codes(db, "64A")
        shared = sorted(x.keys() & y.keys())
        languages = {r["language_id"]: r for r in db.languages(language_ids=shared)}
    with open_language_references(root=root) as references:
        links = {
            r["source_id"]: r
            for r in references.objects(
                object_ids=[f"wals:{key}" for key in shared], include_excluded=True
            )
        }
        keys = [key for key in shared if links[key]["match_kind"] == "exact_leaf"]
        tree = references.phylogeny(sorted({links[key]["reference_id"] for key in keys}))
    with (out / "members.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "language_id",
                "name",
                "63A",
                "64A",
                "glottocode",
                "match_kind",
                "reference",
                "exclusion_reason",
                "included",
            ]
        )
        for key in shared:
            writer.writerow(
                [
                    key,
                    languages[key]["name"],
                    x[key],
                    y[key],
                    links[key]["glottocode"],
                    links[key]["match_kind"],
                    links[key]["reference_id"],
                    links[key]["exclusion_reason"],
                    int(key in keys),
                ]
            )
    br.freeze_regression_input(
        out / "input.json",
        outcome=br.BernoulliLogit(variable_id="64A", codes={"64A-1": 1, "64A-2": 0, "64A-3": 0}),
        outcomes={key: y[key] for key in keys},
        terms=[
            br.IndexTerm(
                kind="nominal",
                variable_id="63A",
                levels=[br.SourceLevel(code_id="63A-1"), br.SourceLevel(code_id="63A-2")],
                prior=br.CenteredIndexPrior(pairwise_sd=1.5),
            )
        ],
        rows=[{"language_object_key": key, "values": {"63A": x[key]}} for key in keys],
        intercept_prior=br.GaussianPrior(center=0, sd=2),
        phylogeny=tree,
        language_references={key: links[key]["reference_id"] for key in keys},
        bm_hyper={"prec": {"prior": "pc.prec", "param": [1.5, 0.1]}},
        coordinates={
            key: [float(languages[key][axis]) for axis in ("latitude", "longitude")] for key in keys
        },
        spatial={
            "mesh_globe": 12,
            "range_km": 2500,
            "range_probability": 0.5,
            "sigma": 1.5,
            "sigma_probability": 0.1,
            "point_role": "language",
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    freeze(args.data, args.out)
