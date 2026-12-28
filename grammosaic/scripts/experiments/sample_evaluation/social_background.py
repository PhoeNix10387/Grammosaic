"""Freeze social measurement definitions, source links and observed context for validation."""

import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from research_methods.auxiliary_prediction import source_evidence
from research_methods.auxiliary_support import Auxiliary, eligible_auxiliaries

from .snapshot import frame, raw

SOCIAL = tuple(f"EA{i:03d}" for i in (1, 2, 3, 4, 6, 8, 9, 27, 28, 30, 31, 32, 33, 34, 40, 66))
LANGUAGE = ("GB030", "GB051")
TARGETS = ("EA011", "EA043", "EA072")
FIXED = "EA005"


def ethnographic_atlas(root):
    """Read the EA release cited by the selected D-PLACE aggregate."""
    (entry,) = (r for r in raw(root, "dplace", "contributions") if r["ID"] == "dplace-dataset-ea")
    url = f"https://doi.org/{entry['DOI']}"
    # The second line cites the original printed codebook.
    return dict(citation=entry["Citation"].splitlines()[0].removesuffix(url).strip(), url=url)


def seed(name):
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big")


def nominations(definitions):
    return {
        k: Auxiliary(
            kind="categorical",
            available="at_prediction",
            relation="distinct",
            rationale=definitions[k],
        )
        for k in (*SOCIAL, *LANGUAGE, FIXED)
    }


def _negative_controls(target, candidates):
    """Verify label and lineage exclusions separately from actual nominations."""
    spec = dict(kind="categorical", available="at_prediction")
    controls = {
        target: Auxiliary(**spec, rationale="Outcome", relation="same_record"),
        "alias": Auxiliary(
            **spec, rationale="Event recoding", relation="target_recoding", sources=[target]
        ),
        "derivative": Auxiliary(
            **spec, rationale="Indirect recoding", relation="distinct", sources=["alias"]
        ),
        "later": candidates[FIXED].model_copy(update={"available": "later"}),
    }
    kept, excluded = eligible_auxiliaries(candidates | controls, target)
    assert set(kept) == set(candidates)
    return excluded


def _bibliography(value):
    return {re.sub(r"\[.*?\]", "", key).strip() for key in value.split(";")} - {""}


def freeze(root: Path, out: Path, *, reference: Path | None = None):
    out.mkdir(parents=True, exist_ok=True)
    roster = frame(root)
    if reference is not None:
        with reference.open() as src:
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
    candidates = nominations(meta)
    receipt = dict(
        ethnographic_atlas=ethnographic_atlas(root),
        snapshots={
            db: next((root / "databases" / db / "original").glob("snapshot-*")).name
            for db in ("dplace", "grambank")
        },
        measurements=meta,
        definitions=definitions,
        nominations={k: v.model_dump() for k, v in candidates.items()},
        negative_controls={t: _negative_controls(t, candidates) for t in TARGETS},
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
            row["publications"][k] = sorted(_bibliography(record["Source"])) if record else []
        rows.append(row)
    (out / "background.json").write_text(json.dumps(rows, sort_keys=True, allow_nan=False))
    (out / "catalogue.json").write_text(json.dumps(receipt, indent=2))
    return rows, candidates


def public_inputs(rows, target, *, isolation):
    """Fix the mask before comparing the two candidate sets, including in inner folds."""
    for row in rows:
        sources = row["publications"]
        predictors = {k: row[k] for k in (*SOCIAL, *LANGUAGE, FIXED)}
        bibliography = {
            k: [("grambank:" if k in LANGUAGE else "dplace:") + ref for ref in sources[k]]
            for k in [target, *predictors]
        }
        entry = dict(
            unit_id=row["unit_id"],
            language=row["language"],
            family=row["family"],
            area=row["area"],
            target=row[target],
            predictors=predictors,
            bibliography=bibliography,
        )
        required = source_evidence(
            entry, target=target, predictors=predictors, isolation=isolation
        )["purge"]
        # The original EA protocol also purges listed works on missing EA values.
        # For the all-work sensitivity check, fix GB coverage even in the EA-only arm.
        ea = {ref for k in [target, FIXED, *SOCIAL] for ref in bibliography[k]}
        yield dict(entry, publications=sorted(ea.union(required)) if required else [])
