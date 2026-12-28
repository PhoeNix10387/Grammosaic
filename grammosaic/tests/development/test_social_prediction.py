"""Public snapshot extraction and denominators for the social prediction experiment."""

import json
from collections import Counter

import pytest

from scripts.experiments.sample_evaluation.conditional_prediction import check_forecasts
from scripts.experiments.sample_evaluation.social_background import (
    FIXED,
    LANGUAGE,
    SOCIAL,
    TARGETS,
    freeze,
    nominations,
)
from scripts.experiments.sample_evaluation.social_prediction import SPLITS, compare, summary


def test_freeze_keeps_row_level_language_sources(public_data_root, tmp_path):
    rows, _ = freeze(public_data_root, tmp_path)
    info = json.loads((tmp_path / "catalogue.json").read_text())
    assert "(v3.3)" in info["ethnographic_atlas"]["citation"]
    assert info["ethnographic_atlas"]["url"] == "https://doi.org/10.5281/zenodo.17984267"
    assert set(info["negative_controls"]) == set(TARGETS) == {"EA011", "EA043", "EA072"}
    assert all("derivative" in c for c in info["negative_controls"].values())
    assert not set(TARGETS).intersection(info["nominations"])
    assert len(rows) == len({r["unit_id"] for r in rows}) == 802
    assert any(r["EA072"] == "EA072-9" for r in rows)
    assert all(r["EA072"] != "EA072-NA" for r in rows)
    for key in LANGUAGE:
        assert all(r["origin"][key] for r in rows if r[key])
        assert any(len(r["publications"][key]) > 1 for r in rows)
        assert all("[" not in w for r in rows for w in r["publications"][key])
    assert sum(any(r[k] and not r["publications"][k] for k in LANGUAGE) for r in rows) == 23


def _synthetic():
    # Only GB030 adds information. One missing GB reference and a shared reference
    # on otherwise distinct measurements exercise the scope and purge operations.
    rows = []
    for i in range(80):
        language = f"L{i}"
        row = dict.fromkeys([*SOCIAL, *LANGUAGE])
        row.update(
            unit_id=str(i),
            language=language,
            family=f"F{i // 10}",
            area=f"A{i // 10}",
            EA005="agriculture" if i else None,
            EA072="EA072-1" if i % 2 else "EA072-9",
            GB030=None if i % 13 == 0 else str(i % 2),
            publications={k: [f"{k}-{i}"] for k in (*SOCIAL, *LANGUAGE, FIXED, "EA072")},
        )
        rows.append(row)
    rows[1]["publications"]["GB030"] = []
    for i in (2, 22, 42):
        rows[i]["publications"]["GB030"] = ["shared"]
    rows[3]["publications"]["EA001"] = rows[53]["publications"]["EA072"]
    rows[4]["EA072"] = None
    return rows


def test_both_candidate_sets_share_masks_and_conditional_forecasts():
    rows = _synthetic()
    params = dict(
        rows=rows,
        candidates=nominations({k: k for k in (*SOCIAL, *LANGUAGE, FIXED)}),
        target="EA072",
        design=SPLITS[1],
        seeds=[1, 2],
    )
    original = compare(**params, isolation="target")
    complete = compare(**params, isolation="all")
    for arms, missing in [(original, {"4"}), (complete, {"4", "1"})]:
        mixed = arms["combined"]
        assert {r["unit_id"] for r in mixed["withheld"]} == missing
        assert mixed["summary"]["held_out"] == (80 - len(missing)) * 2
        assert mixed["summary"]["unsupported"] == 2
        assert mixed["summary"]["fallback"] > 0
        assert mixed["summary"]["expanded_change"] < 0
        assert mixed["summary"]["strict_change"] == 0
        assert arms["social"]["summary"]["no_selection"] == mixed["summary"]["scored"]
        assert all("53" not in f["train"] for f in mixed["folds"] if "3" in f["test"])
        assert summary(mixed)["selected"] == {"GB030": 10}
        assert Counter(r["unit_id"] for r in mixed["cases"])["8"] == 2
    assert summary(original["combined"])["held_with_overlap"] > 0
    assert summary(complete["combined"])["held_with_overlap"] == 0
    bad = complete["combined"]
    case = next(r for r in bad["cases"] if r["source"] == "fallback")
    case["source"] = "expanded"
    with pytest.raises(AssertionError):
        check_forecasts(rows, bad)
