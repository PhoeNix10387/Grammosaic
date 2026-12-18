"""Freeze social measurement definitions, source links and observed context for validation."""

import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from research_methods.auxiliary_support import Auxiliary, eligible_auxiliaries

from .snapshot import frame, raw

SOCIAL = tuple(f"EA{i:03d}" for i in (1, 2, 3, 4, 6, 8, 9, 27, 28, 30, 31, 32, 33, 34, 40, 66))
LANGUAGE = ("GB030", "GB051")
TARGETS = ("EA011", "EA043")
FIXED = "EA005"


def seed(name):
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big")


def _nominations(target, definitions):
    def field(name, relation="distinct", sources=()):
        return Auxiliary(
            kind="categorical",
            available="at_prediction",
            relation=relation,
            rationale=name,
            sources=list(sources),
        )

    nominations = {k: field(definitions[k]) for k in (*SOCIAL, *LANGUAGE, FIXED)}
    nominations.update(
        {
            target: field("Outcome", relation="same_record"),
            "alias": field("Event recoding", relation="target_recoding", sources=[target]),
            "derivative": field("Indirect recoding", sources=["alias"]),
            "later": field("Observed after a check").model_copy(update={"available": "later"}),
        }
    )
    kept, excluded = eligible_auxiliaries(nominations, target)
    assert set(kept) == {*SOCIAL, *LANGUAGE, FIXED}
    return dict(usable=kept, excluded=excluded)


def _bibliography(value):
    return {re.sub(r"\[.*?\]", "", key).strip() for key in value.split(";")} - {""}


def freeze(root: Path, old: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    roster = frame(root)
    with (old / "frame.csv").open() as src:
        assert roster == list(csv.DictReader(src))
    assert len(roster) == len({r["s"] for r in roster}) == 802
    codes = {*SOCIAL, *TARGETS, FIXED}
    meta = {r["ID"]: r["Name"] for r in raw(root, "dplace", "variables") if r["ID"] in codes}
    meta.update(
        {r["ID"]: r["Name"] for r in raw(root, "grambank", "parameters") if r["ID"] in LANGUAGE}
    )
    definitions = {
        r["ID"]: r["Description"] for r in raw(root, "dplace", "codes") if r["Var_ID"] in codes
    }
    by_society = defaultdict(dict)
    for r in raw(root, "dplace", "data"):
        name = r["Var_ID"]
        if name in codes:
            assert name not in by_society[r["Soc_ID"]] and r["Code_ID"] in definitions
            by_society[r["Soc_ID"]][name] = r
    spoken = defaultdict(dict)
    for r in raw(root, "grambank", "values"):
        if r["Parameter_ID"] in LANGUAGE:
            assert r["Parameter_ID"] not in spoken[r["Language_ID"]]
            spoken[r["Language_ID"]][r["Parameter_ID"]] = r
    receipt = dict(
        measurements=meta,
        definitions=definitions,
        nominations={t: _nominations(t, meta) for t in TARGETS},
    )
    rows = []
    for member in roster:
        s, language = member["s"], member["l"]
        row = dict(
            unit_id=s,
            language=language,
            family=member["family"],
            area=member["area"],
            origin={},
            publications={},
        )
        for k in sorted(codes):
            record = by_society[s].get(k)
            value = record["Code_ID"] if record else None
            row[k] = value if value and not value.endswith("-NA") else None
            row["origin"][k] = record["ID"] if record else None
            row["publications"][k] = sorted(_bibliography(record["Source"])) if record else []
        for k in LANGUAGE:
            record = spoken[language].get(k)
            row[k] = (record["Code_ID"] or None) if record else None
            row["origin"][k] = record["ID"] if record else None
        rows.append(row)
    (out / "background.json").write_text(json.dumps(rows, sort_keys=True, allow_nan=False))
    (out / "catalogue.json").write_text(json.dumps(receipt, indent=2))
    return rows


def public_inputs(rows, target):
    """Include all booked EA auxiliary references in the exclusion set, even if not selected."""
    for row in rows:
        sources = row["publications"]
        target_value = row[target]
        # Missing source provenance for the outcome is not evidence of independence.
        known = sources[target] and set().union(*(sources[k] for k in [*SOCIAL, FIXED, target]))
        yield dict(
            unit_id=row["unit_id"],
            language=row["language"],
            family=row["family"],
            area=row["area"],
            publications=sorted(known),
            target=int(target_value == target + "-1") if target_value else None,
            predictors={k: row[k] for k in (*SOCIAL, *LANGUAGE, FIXED)},
        )


if __name__ == "__main__":
    freeze(*map(Path, sys.argv[1:]))
