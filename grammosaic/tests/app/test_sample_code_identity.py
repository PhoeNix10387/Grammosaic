"""Read displayed levels and feed the selected text through the frozen-sample workflow."""

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research import common_samples, sample_validation
from grammosaic.research.common_samples import CommonSampleRead, read_sample
from grammosaic.research.sample_validation_data import ValidationData, sensitivity_rows


def sample(values, groups=None):
    if groups is None:
        groups = [0, 1]
    return ValidationData(
        sample_ref="baseline",
        scenario_ref=None,
        read_assets_id="synthetic",
        unit="original_language",
        columns={
            k: dict(
                definition={"id": k},
                name=k,
                measurement_id=k,
                kind="nominal",
                categories={"0": "absent", "1": "present"},
                unit="original_language_record",
            )
            for k in ("y", "g")
        },
        rows=[
            dict(
                unit_key=str(i),
                language_id=str(i),
                society_id=None,
                object_keys=dict(y=str(i), g=str(i)),
                observation_keys=dict(y=str(i), g=str(i)),
                values=dict(y=y, g=g),
                weight=1.0,
                family="F",
                language_area="east",
                society_area=None,
            )
            for i, (y, g) in enumerate(zip(values, groups, strict=True))
        ],
        selection={},
        matching=None,
        membership={"weighting": "members"},
    )


def install(monkeypatch, baseline, other=None):
    monkeypatch.setattr(
        sample_validation,
        "read_sample_validation_data",
        lambda *a, sample_ref, **kw: (
            baseline if sample_ref == "baseline" or other is None else other
        ),
    )
    monkeypatch.setattr(
        common_samples,
        "materialize",
        lambda *a, **kw: dict(
            weighting="members",
            count=len(baseline.rows),
            match_filter="exact_glottocode",
            members=baseline.rows,
            columns=baseline.columns,
        ),
    )


def compare(**options):
    return sample_validation.sensitivity(
        None,
        None,
        None,
        dict(
            question="Which records contribute?",
            baseline=dict(sample_ref="baseline", label="before"),
            alternatives=[dict(sample_ref="other", label="after")],
            target_column="y",
            bootstrap_replicates=0,
            **options,
        ),
    )


def levels():
    request = CommonSampleRead(sample_ref="baseline", view="levels", column_id="y")
    return read_sample(None, None, None, request)["levels"]


def test_copy_of_the_same_measurement_cannot_define_its_own_contrast(monkeypatch):
    data = sample(["0", "1"], ["0", "1"])
    data.columns["g"] = dict(data.columns["y"], name="Scoped copy")
    install(monkeypatch, data)
    with pytest.raises(InvalidInputError, match="separate outcome"):
        compare(category="1", contrast=dict(column="g", reference="0", comparison="1"))
    with pytest.raises(InvalidInputError, match="separate outcome"):
        sensitivity_rows(data, "y", "g")


@pytest.mark.parametrize("codes", [[0, 1], ["0", "1"]])
def test_selected_text_resolves_to_the_original_event_and_group_codes(monkeypatch, codes):
    data = sample(codes)
    install(monkeypatch, data)
    selected = next(code for code, label in levels().items() if label == "present")
    result = compare(category=selected)
    assert result["baseline"]["estimate"] == 0.5
    assert type(result["estimand"]["category"]) is type(codes[1])
    assert result["alternatives"]["after"]["delta"] == 0
    grouped = compare(
        category=selected,
        contrast=dict(column="g", reference="0", comparison="1"),
        within=dict(by=["family_root"]),
    )
    assert grouped["baseline"]["estimate"] == 1
    assert [side["group"] for side in grouped["baseline"]["groups"]] == [0, 1]
    assert grouped["within"]["estimates"]["before"]["within_supported"] == 1
    assert [r["arm"] for r in grouped["details"]["before"]["within"]["observations"]] == [0, 1]


def test_same_display_code_is_rejected_within_one_sample_and_across_samples(monkeypatch):
    install(monkeypatch, sample([1, "1"]))
    with pytest.raises(InvalidInputError, match="Ambiguous category"):
        levels()
    with pytest.raises(InvalidInputError, match="Ambiguous category"):
        compare(category="1")
    install(monkeypatch, sample([0, 1]), sample(["0", "1"]))
    with pytest.raises(InvalidInputError, match="same display text"):
        compare(category="1")
    mixed = sample([0, 1], [1, "1"])
    install(monkeypatch, mixed)
    assert [row["group"] for row in sensitivity_rows(mixed, "y", "g")] == [1, "1"]
    with pytest.raises(InvalidInputError, match="Ambiguous category"):
        compare(category="1", contrast=dict(column="g", reference="0", comparison="1"))


def test_zero_events_in_one_scenario_do_not_change_the_selected_code(monkeypatch):
    install(monkeypatch, sample([0, 0]), sample([0, 1]))
    result = compare(category="1")
    assert result["estimand"]["category"] == 1
    assert result["baseline"]["estimate"] == 0
    assert result["alternatives"]["after"]["delta"] == 0.5


def test_cell_membership_round_trips_the_selected_numeric_codes(monkeypatch):
    install(monkeypatch, sample([0, 1]))
    request = CommonSampleRead(
        sample_ref="baseline", view="members", column_ids=["y", "g"], cell=["1", "1"]
    )
    result = read_sample(None, None, None, request)
    assert result["selected_cell"]["row_label"] == "present"
    assert result["members"][0]["values"] == {"y": 1, "g": 1}
    install(monkeypatch, sample([1, "1"]))
    with pytest.raises(InvalidInputError, match="Ambiguous category"):
        read_sample(None, None, None, request)
