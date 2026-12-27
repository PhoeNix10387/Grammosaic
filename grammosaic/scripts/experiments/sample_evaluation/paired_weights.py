"""Reproduce the GB043–EA076 weight contrast from public data or frozen inputs."""

import argparse
import csv
import json
from collections import Counter
from math import fsum, isclose
from pathlib import Path
from statistics import quantiles

from research_data.linking import open_language_society
from research_methods.contributions import allocate_contributions
from research_methods.method_references import method_references
from research_methods.sensitivity import compare_sensitivity, estimate_contrast

from grammosaic.research.sample_views import write_draws

from .snapshot import prepared

PROFILE = "grambank:dplace-dataset-ea"
GROUPS = ("EA076-7", "EA076-1")  # reference, comparison
EVENT = "GB043-1"
REPEATS = 499


def public_pairs(root):
    gb = prepared(root, "grambank", "GB043", "language_id")
    ea = prepared(root, "dplace", "EA076", "society_id")
    with open_language_society(root=root) as links:
        pairs = links.matches(PROFILE, state=["matched"])
        objects = {r["object_id"]: r for r in links.objects(PROFILE)}
    assert len(pairs) == 802
    for pair in pairs:
        lang, soc = pair["language_object_id"], pair["society_object_id"]
        gid, value = gb.get(objects[lang]["source_id"], (None, None))
        eid, group = ea.get(objects[soc]["source_id"], (None, None))
        if value is not None and group is not None:
            yield dict(
                unit_key=soc,
                language_id=lang,
                group=group,
                value=value,
                outcome_observation=(lang, gid),
                ea_source=eid,
                pair_qualification=pair["qualification"],
                language_name=objects[lang]["name"],
                society_name=objects[soc]["name"],
            )


def frozen_pairs(path, rule):
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data["unit"] != "language_society_pair"
        or data["weighting"] != rule
        or data["matching"]["matching_id"] != PROFILE
    ):
        raise ValueError(f"Unexpected sample assignment or weighting in {path.name}")
    columns = {v["measurement_id"]: k for k, v in data["columns"].items()}
    a, b = columns["grambank:GB043"], columns["dplace:EA076"]
    for r in data["members"]:
        yield dict(
            unit_key=r["society_key"],
            language_id=r["language_key"],
            group=r["values"][b],
            value=r["values"][a],
            weight=r["weight"],
            outcome_observation=(r["object_keys"][a], r["observation_ids"][a]),
            ea_source=r["observation_ids"][b],
            pair_qualification=r["qualification"],
            language_name=r["language_name"],
            society_name=r["society_name"],
        )


def inputs(data, frozen):
    if data is None and frozen is None:
        raise ValueError("Supply a public data root or a directory of frozen inputs")
    rows = list(public_pairs(data) if data else frozen_pairs(frozen / "pairs.json", "members"))
    rows.sort(key=lambda r: r["unit_key"])
    scenarios = []
    for unit, rule, filename in [
        ("unit_key", "members", "pairs.json"),
        ("language_id", "equal_language", "balanced.json"),
    ]:
        generated = allocate_contributions(rows, unit=unit)["members"]
        if frozen:
            saved = sorted(frozen_pairs(frozen / filename, rule), key=lambda r: r["unit_key"])
            if generated != saved:
                raise ValueError(f"{filename} differs from the reconstructed rows or weights")
        scenarios.append(generated)
    return scenarios


def rates(rows):
    """Independent arithmetic, retaining every repeat in a draw."""
    out = {}
    for group in GROUPS:
        members = [r for r in rows if r["group"] == group]
        denominator = fsum(r["weight"] for r in members)
        numerator = fsum(r["weight"] for r in members if r["value"] == EVENT)
        out[group] = dict(
            rows=len(members),
            numerator=numerator,
            denominator=denominator,
            rate=numerator / denominator,
        )
    out["difference"] = out[GROUPS[1]]["rate"] - out[GROUPS[0]]["rate"]
    return out


def check_draws(trace, by_key):
    """Verify co-selection and each saved estimate against scenario weights."""
    frame, series = trace["frame"], trace["series"]
    a, b, c = (series[key].draws for key in ("baseline", "alternative", "delta"))
    assert len(a) == REPEATS
    assert len(frame) == 329 and len({r["language_id"] for r in frame}) == 279
    for left, right, delta in zip(a, b, c, strict=True):
        assert left.rows == right.rows == delta.rows
        keys = [frame[i]["unit_key"] for i in left.rows]
        multiplicity = Counter(keys)
        times = {}
        for row in frame:
            n = multiplicity[row["unit_key"]]
            assert times.setdefault(row["language_id"], n) == n
        assert sum(times.values()) == len(times)
        x, y = (rates([records[k] for k in keys])["difference"] for records in by_key)
        for observed, expected in zip((left, right, delta), (x, y, y - x), strict=True):
            assert isclose(observed.estimate, expected, abs_tol=1e-13)
    for study in series.values():
        q = quantiles((r.estimate for r in study.draws), n=40, method="inclusive")
        lo, hi = study.design["inference"]["interval"]
        assert isclose(lo, q[0], abs_tol=1e-13) and isclose(hi, q[-1], abs_tol=1e-13)


def replay(out, *, data=None, frozen=None):
    base, equal = inputs(data, frozen)
    selected = [i for i, r in enumerate(base) if r["group"] in GROUPS]
    allocation = allocate_contributions(base, unit="language_id", positions=selected)
    restricted = allocation["members"]
    sizes = dict(
        records=len(base),
        languages=len({r["language_id"] for r in base}),
        selected=len(restricted),
        selected_languages=len({r["language_id"] for r in restricted}),
    )
    assert sizes == dict(records=530, languages=447, selected=329, selected_languages=279)
    report = dict(
        frame=sizes, pairs=rates(base), allocate_first=rates(equal), filter_first=rates(restricted)
    )
    contrast = dict(statistic="proportion", category=EVENT, contrast=GROUPS)
    control = estimate_contrast(allocation, observation="outcome_observation", **contrast)
    result = compare_sensitivity(
        base,
        {"equal": equal},
        target_key=EVENT,
        **contrast,
        bootstrap_replicates=REPEATS,
        seed=0,
        keep_draws=True,
    )
    change = result["alternatives"]["equal"]
    for r, expected in [
        (result["baseline"], report["pairs"]),
        (change, report["allocate_first"]),
        (control, report["filter_first"]),
    ]:
        assert isclose(r["estimate"], expected["difference"])
        for group in r["groups"]:
            checks = expected[group["group"]]
            assert isclose(group["weighted_numerator"], checks["numerator"])
            assert isclose(group["weight_denominator"], checks["denominator"])
    boot = change["bootstrap"]
    trace = boot.pop("trace")
    scope = boot["support"]["alternative"]["weight_scope"]
    assert scope["excluded"]["other_group"]["shared_languages"] == 10
    assert isclose(scope["contributing_weight"], 273 + 7 / 12)
    by_key = [{r["unit_key"]: r for r in sample} for sample in (base, equal)]
    check_draws(trace, by_key)
    out.mkdir(mode=0o700)
    report["bootstrap"] = boot
    (out / "checks.json").write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    )
    selected_weights = {r["unit_key"]: r["weight"] for r in restricted}
    with (out / "pairs.csv").open("x", encoding="utf-8", newline="") as stream:
        columns = [
            "unit_key",
            "language_id",
            "language_name",
            "society_name",
            "pair_qualification",
            "group",
            "value",
            "ea_source",
            "gb_source",
            "weight_all",
            "weight_selected",
        ]
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in equal:
            raw = dict(row)
            raw["gb_source"] = raw.pop("outcome_observation")[1]
            raw["weight_all"] = raw.pop("weight")
            writer.writerow(dict(raw, weight_selected=selected_weights.get(row["unit_key"])))
    frame = []
    for member in trace["frame"]:
        row = by_key[0][member["unit_key"]]
        display = {
            k: row[k] for k in ("language_name", "society_name", "pair_qualification", "ea_source")
        }
        frame.append(dict(display, **member, gb_source=row["outcome_observation"][1]))
    labels = {
        "按配对记录计数": "baseline",
        "全部入选社会间平分": "alternative",
        "平分后差值的变化": "delta",
    }
    target = (
        "GB043-1 的比例。无个人动产权或无相应继承规则（EA076-1）减去沿父系由儿子继承（EA076-7）。"
    )
    write_draws(
        frame,
        {name: trace["series"][key] for name, key in labels.items()},
        quantity="名词有能产双数标记的比例差",
        targets={k: target for k in labels},
        neutral=0,
        prefix="language",
        directory=out / "outputs",
        references=method_references("unit-weighting"),
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New case directory")
    parser.add_argument("--data", type=Path, help="Root of the public research-data installation")
    parser.add_argument(
        "--frozen", type=Path, help="Directory containing pairs.json and balanced.json"
    )
    args = parser.parse_args()
    reading = replay(args.out, data=args.data, frozen=args.frozen)
    for name in ("pairs", "allocate_first", "filter_first"):
        print(name, reading[name]["difference"])
