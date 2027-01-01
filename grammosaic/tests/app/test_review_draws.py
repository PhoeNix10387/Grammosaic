"""Keep a pre-review sample distinct from any evidence gathered later."""

import csv
import json

import pytest
from research_methods.sampling import draw_units, estimate_draws

from grammosaic.research.sample_views import write_review_draw

FRAME = [
    dict(book="001", area="甲", page=1),
    dict(book="b,2", area="乙", page=3),
    dict(book="001", area="甲", page=2),
]
OPTIONS = dict(target="有原始页码的书目", purpose="抽查已记录例证")
DESIGN = dict(unit="book", repeats=1, seed=42)


def read_units(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return {r["unit"]: r for r in csv.DictReader(stream)}


def test_preserve_units_and_all_record_positions_with_replacement(tmp_path):
    study = draw_units(
        FRAME, quota={("甲",): 3, ("乙",): 0}, strata=["area"], replacement=True, **DESIGN
    )
    record = write_review_draw(FRAME, study, directory=tmp_path, prefix="books", **OPTIONS)
    saved = json.loads((tmp_path / "books.json").read_text())
    assert saved == json.loads(json.dumps(record))
    assert saved["design"]["frame"] == study.design["frame"]
    assert saved["design"]["seed"] == 42
    assert saved["attempts"][0]["rows"] == [0, 2] * 3
    units = read_units(tmp_path / saved["units_file"])
    assert set(units) == {"001", "b,2"}
    chosen = units["001"]
    assert json.loads(chosen["stratum"]) == ["甲"] and json.loads(chosen["rows"]) == [0, 2]
    assert chosen["selected"] == "1" and chosen["selections"] == "3"
    assert float(chosen["inclusion"]) == 1
    assert units["b,2"]["selected"] == "0" and float(units["b,2"]["inclusion"]) == 0


@pytest.mark.parametrize("accepted", [True, False])
def test_retries_retain_reasons_and_do_not_substitute_proposal_chances(tmp_path, accepted):
    reasons = iter(["unbalanced", None if accepted else "still unbalanced"])
    study = draw_units(
        FRAME,
        quota=1,
        max_attempts=2,
        reject=lambda rows: next(reasons),
        constraint="balance",
        **DESIGN,
    )
    saved = write_review_draw(FRAME, study, directory=tmp_path, **OPTIONS)
    units = read_units(tmp_path / "review.units.csv")
    assert saved["attempts"][0]["reason"] == "unbalanced"
    assert saved["attempts"][1]["state"] == ("selected" if accepted else "rejected")
    assert sum(int(r["selected"]) for r in units.values()) == int(accepted)
    assert all(r["inclusion"] == "" and r["proposal_inclusion"] == "0.5" for r in units.values())


@pytest.mark.parametrize("frame", [[], FRAME])
def test_infeasible_draw_preserves_failure_without_assigning_zero_probability(tmp_path, frame):
    study = draw_units(frame, quota=3, **DESIGN)
    saved = write_review_draw(frame, study, directory=tmp_path, **OPTIONS)
    assert saved["attempts"][0]["state"] == "infeasible" and saved["attempts"][0]["reason"]
    units = read_units(tmp_path / "review.units.csv")
    assert len(units) == len(study.units)
    assert all(r["selected"] == "0" and r["inclusion"] == "" for r in units.values())


def test_no_implicit_draw_choice_rebinding_or_overwrite(tmp_path):
    def write(series, frame=FRAME):
        write_review_draw(frame, series, directory=tmp_path, **OPTIONS)

    study = draw_units(FRAME, quota=1, **DESIGN)
    with pytest.raises(ValueError, match="original input"):
        write(study, FRAME[::-1])
    with pytest.raises(ValueError, match="repeats"):
        write(draw_units(FRAME, quota=1, unit="book", repeats=2, seed=42))
    for value in (0.5, None):
        with pytest.raises(ValueError, match="unestimated"):
            write(estimate_draws(study, FRAME, estimate=lambda rows, value=value: value))
    assert not list(tmp_path.iterdir())
    path = tmp_path / "review.units.csv"
    path.write_text("prior export")
    with pytest.raises(FileExistsError):
        write(study)
    assert path.read_text() == "prior export" and not (tmp_path / "review.json").exists()
