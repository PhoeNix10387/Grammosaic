"""Prevent contradictory evidence from being attached to a society completion."""

import csv
import json

import pytest
from research_methods.calibration import calibration
from research_methods.completion import Population
from research_methods.completion_analysis import analyze, attainable
from research_methods.completion_groups import group_scenarios, validate_groups

from grammosaic.research.completion_views import write_completions

OPTIONS = dict(
    group="group",
    event=1,
    rationale="Independent simulated groups",
    correlation=1,
    sensitivity_log_odds=2,
    imputations=5,
    seed=141,
)


def frame(values=(1, 1, 0, 0, None), *, excluded=False, last_group=4, levels=(0, 1)):
    rows = [
        dict(
            unit_id=str(i),
            group=last_group if i == 4 else i,
            target=y,
            status="observed" if y is not None else "missing",
        )
        for i, y in enumerate(values)
    ]
    if excluded:
        rows.append(dict(unit_id="outside", status="excluded"))
    return Population.from_rows(rows, kind="binary", levels=levels)


def fit(arm, event=1):
    return analyze(arm, estimand="share", event=event, cluster="group")


def export(path, arm, **options):
    return write_completions(
        {"candidate": arm}, title="Stress", unit="share", threshold=0.5, directory=path, **options
    )


def test_inverse_event_cannot_relabel_odds_change(tmp_path):
    p = frame()
    shifted = group_scenarios(p, **OPTIONS)[2]
    with pytest.raises(ValueError, match="modeled event"):
        export(tmp_path, fit(shifted, 0), group_validation=validate_groups(p, **OPTIONS))


@pytest.mark.parametrize("other", ["1", "", True, 1.0])
def test_original_and_donor_tables_keep_category_identity(tmp_path, other):
    p = frame([1, other, 1, other, None], levels=(1, other))
    donor = group_scenarios(p, **OPTIONS)[1]
    export(tmp_path, fit(donor))

    def read(name, field):
        with (tmp_path / name).open(encoding="utf-8") as f:
            return [row[field] for row in csv.DictReader(f)]

    original = read("completion.originals.csv", "target")
    assert original == ["1", json.dumps(other), "1", json.dumps(other), ""]
    assert read("completion-1.members.csv", "observed") == original
    draws = "completion-1.draws-1.csv"
    assert read(draws, "imputed_value") == [
        original[int(index)] for index in read(draws, "donor_original_row")
    ]
    assert (
        json.loads((tmp_path / "completion-1.design.json").read_text())["csv_target_encoding"]
        == "json_scalar"
    )


@pytest.mark.parametrize(
    "wrong", [frame([1, 1, 0, 0]), frame(excluded=True), frame(last_group=4.0)]
)
def test_holdouts_bind_unseen_groups_and_exclusions(tmp_path, wrong):
    model = group_scenarios(frame(), **OPTIONS)[0]
    with pytest.raises(ValueError, match="same society frame"):
        export(tmp_path, fit(model), group_validation=validate_groups(wrong, **OPTIONS))


def test_typed_frame_identity_prevents_mixed_counts(tmp_path):
    first = frame([1, 1, True, None], levels=(1, True))
    second = frame([1, True, True, None], levels=(1, True))
    assert first != second
    with pytest.raises(ValueError, match="one original society frame"):
        write_completions(
            {"a": fit(first.complete_case()), "b": fit(group_scenarios(second, **OPTIONS)[0])},
            directory=tmp_path,
            title="Groups",
            unit="share",
            threshold=0.5,
        )


@pytest.mark.parametrize("changed", [[0, 0, 0, 0, None], [0, 1, 0, 1, None]])
def test_bounds_bind_each_observed_value_even_when_totals_agree(tmp_path, changed):
    wrong = attainable(fit(frame(changed).complete_case()), assumptions="binary")
    with pytest.raises(ValueError, match="attainable range"):
        export(tmp_path, fit(frame().complete_case()), bounds={"other": wrong})


def test_same_procedure_allows_independent_simulations_only(tmp_path):
    p = frame()
    model = fit(group_scenarios(p, **OPTIONS)[0])
    other = frame([1, 0, 1, None, None])
    simulation = fit(group_scenarios(other, **dict(OPTIONS, seed=900))[0])
    wrong = fit(group_scenarios(other, **dict(OPTIONS, correlation=0.3))[0])
    for j, arms in enumerate([[fit(p.complete_case())], [wrong], [simulation, wrong]]):
        c = calibration([(0.5, arm.summary) for arm in arms], estimand="share")
        with pytest.raises(ValueError, match="procedure"):
            export(tmp_path / str(j), model, calibration_by_method={"candidate": c})
    c = calibration([(0.5, simulation.summary)], estimand="share")
    export(
        tmp_path / "good",
        model,
        calibration_by_method={"candidate": c},
        bounds={"ok": attainable(fit(p.complete_case()), assumptions="binary")},
    )
