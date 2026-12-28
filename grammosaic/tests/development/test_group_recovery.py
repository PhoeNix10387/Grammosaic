"""Check the two levels of masking against the public EA observation ledger."""

import json
from statistics import mean

import pytest

from scripts.experiments.sample_evaluation import group_recovery


def test_only_the_scoring_stage_unmasks_the_roster(public_data_root, tmp_path, monkeypatch):
    out = tmp_path / "outputs"
    reveal = group_recovery.score

    def read(name):
        return json.loads((out / name).read_text())

    def check_then_reveal(root, p, predictions, path):
        assert (out / "ea.science.json").exists() and (out / "lower.science.json").exists()
        assert not (out / "audit.json").exists()
        assert len(p.observed) == 58 and len(p.missing) == 24
        assert all({"truth", "code"}.isdisjoint(r) for r in p.rows)
        assert all(r["target"] is None for r in p.rows if r["status"] != "observed")
        for field in ("family", "language"):
            train = {p.row(k)[field] for k in p.observed}
            assert train.isdisjoint(p.row(k)[field] for k in p.missing)
        works = {w for k in p.observed for w in p.row(k)["works"]}
        assert all(p.row(k)["works"] and works.isdisjoint(p.row(k)["works"]) for k in p.missing)
        reveal(root, p, predictions, path)

    monkeypatch.setattr(group_recovery, "score", check_then_reveal)
    group_recovery.run(public_data_root, tmp_path)
    audit = {r["unit_id"]: r for r in read("audit.json")["rows"]}
    held = {k for k, r in audit.items() if r["status"] == "missing"}
    genuine = {k for k, r in audit.items() if r["truth"] is None}
    assert len(genuine) == 24 and genuine.isdisjoint(held)
    assert sum(audit[k]["code"] == "EA011-1" for k in held) == 17
    internal = read("ea.holdouts.json")["folds"]
    assert len(internal) == 29
    assert all(audit[k]["status"] == "observed" for f in internal for k in f["test"])
    visible, weighted, *_, blocked = read("ea.summary.json")
    assert visible["point"] == 44 / 58
    assert (visible["possible_min"], visible["possible_max"]) == (44 / 82, 68 / 82)
    # EA v3.3 already places the lower bound above one half before imputation.
    assert (visible["to_reach"], visible["to_exceed"]) == (0, 0)
    assert weighted["point"] == pytest.approx(0.7518292683)
    references = read("ea.science.json")["items"][0]["references"]
    assert any(ref["url"] == "https://doi.org/10.5281/zenodo.17984267" for ref in references)
    assert blocked["unsupported"] == 24 and "point" not in blocked
    scores = read("scores.json")
    assert len(scores) == 5
    for r in scores:
        assert r["full"] == 61 / 82 and r["truth"] == 17 / 24
        assert set(r["probabilities"]) == held
        loss = mean((r["probabilities"][k] - (audit[k]["code"] == "EA011-1")) ** 2 for k in held)
        assert r["brier"] == pytest.approx(loss)
    with pytest.raises(FileExistsError):
        group_recovery.run(public_data_root, tmp_path)
