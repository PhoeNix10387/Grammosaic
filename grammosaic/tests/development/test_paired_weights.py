"""Public-data replay of the paired weight example, independent of study IDs."""

import csv
import json
from collections import Counter

import pytest

from scripts.experiments.sample_evaluation.paired_weights import inputs, replay


def test_pairing_scope_and_shared_draws(public_data_root, tmp_path):
    target = tmp_path / "case"
    replay(target, data=public_data_root)
    report = json.loads((target / "checks.json").read_text())
    assert report["frame"] == dict(records=530, languages=447, selected=329, selected_languages=279)
    assert [report[v]["difference"] for v in ("pairs", "allocate_first", "filter_first")] == (
        pytest.approx([0.26740597878496, 0.02895302730265, 0.03600422890726])
    )
    with (target / "pairs.csv").open() as f:
        records = list(csv.DictReader(f))
    admitted = [r for r in records if r["weight_selected"]]
    assert (len(records), len(admitted)) == (530, 329)
    assert Counter(r["pair_qualification"] for r in admitted) == {
        "exact_glottocode": 251,
        "language_to_dialect": 78,
    }
    # EA076-5 is outside the contrast. Its share in Bila is not transferred to Mbuti.
    assert {
        r["society_name"]: (r["weight_all"], r["weight_selected"])
        for r in records
        if r["language_name"] == "Bila"
    } == {"Bira": ("0.5", ""), "Mbuti": ("0.5", "1.0")}
    out = target / "outputs"
    with (out / "language.draws.csv").open() as f:
        draws = list(csv.DictReader(f))
    assert len(draws) == 3 * 499
    assert len({(r["repeat"], r["member_rows"]) for r in draws}) == 499
    assert report["bootstrap"]["alternative"]["interval"] == pytest.approx(
        [-0.05704694103733, 0.13396053434962]
    )
    for item in json.loads((out / "language.science.json").read_text())["items"]:
        assert "10 种语言" in item["scope"]
        citations = [r["citation"] for r in item["references"]]
        assert any("Davison" in s for s in citations)
        assert any("Williamson" in s for s in citations)


def test_frozen_pair_does_not_rely_on_material_ids_or_silent_reweighting(tmp_path):
    for filename, rule, weight in [("pairs", "members", 1), ("balanced", "equal_language", 0.5)]:
        data = dict(
            unit="language_society_pair",
            matching=dict(matching_id="grambank:dplace-dataset-ea"),
            columns={
                "x": dict(measurement_id="dplace:EA076"),
                "y": dict(measurement_id="grambank:GB043"),
            },
            weighting=rule,
            members=[
                dict(
                    society_key=k,
                    society_name=k,
                    language_key="L",
                    language_name="language",
                    qualification="exact_glottocode",
                    values={"x": "EA076-1", "y": "GB043-1"},
                    object_keys={"x": k, "y": "L"},
                    observation_ids={"x": k, "y": "obs"},
                    weight=weight,
                )
                for k in ("s", "t")
            ],
        )
        path = tmp_path / (filename + ".json")
        path.write_text(json.dumps(data))
    _, balanced = inputs(None, tmp_path)
    assert [r["weight"] for r in balanced] == [0.5, 0.5]
    data["members"][0]["weight"] = 1
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="balanced.json"):
        inputs(None, tmp_path)
