"""Synthetic eligibility boundaries and paired posterior reading, without scientific calls."""

import pytest

from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods.family_comparisons import comparison_options, derive_comparison
from tests.fixtures.modeling.family_comparisons import family, material


def test_eligibility_uses_weighted_support_and_exact_boundaries():
    value = family()
    options = comparison_options(value, input_id="input", result_id="result", contrast_id="a→b")
    assert options.eligible_family_roots == ["ten", "other"]
    value.support[1].category_support["b"] = sum([1 / 3] * 9)
    assert (
        "ten"
        in comparison_options(
            value, input_id="input", result_id="result", contrast_id="a→b"
        ).eligible_family_roots
    )
    assert (
        comparison_options(
            value, input_id="input", result_id="result", contrast_id="a→absent"
        ).eligible_family_roots
        == []
    )
    assert (
        comparison_options(value, input_id="input", result_id="result").eligible_family_roots == []
    )
    with pytest.raises(ValueError, match="category"):
        comparison_options(value, input_id="input", result_id="result", contrast_id="missing→b")


def read(request, joint=None, value=None):
    return derive_comparison(
        value or family(),
        dict(
            index_variable_mapping=[
                dict(code_id=code, parameter=f"u{i + 1}") for i, code in enumerate(family().codes)
            ]
        ),
        joint or material(),
        c.FamilyComparisonRequest(**request),
        input_id="input",
        result_id="result",
    )


def test_pair_direction_and_joint_uncertainty():
    request = dict(family_root="other", comparison_family_root="ten", contrast_id="a→b")
    forward = read(request)
    assert forward.input_id == "input" and forward.result_id == "result"
    assert forward.comparison.log_odds.sd < 1e-12
    assert forward.comparison.log_odds.mean == pytest.approx(1)
    reverse_category = read({**request, "contrast_id": "b→a"})
    reverse_family = read({**request, "family_root": "ten", "comparison_family_root": "other"})
    assert reverse_family.comparison.log_odds.mean == pytest.approx(-1)
    assert reverse_category.comparison.log_odds.mean == pytest.approx(-1)
    within = read(dict(family_root="ten", contrast_id="a→b"))
    assert within.comparison.log_odds.sd > 0


@pytest.mark.parametrize(
    "update,match",
    [
        ({"family_root": "missing"}, "identities"),
        ({"family_root": "nine"}, "10\\+3"),
        ({"family_root": "below"}, "10\\+3"),
        ({"family_root": "ten"}, "distinct"),
        ({"contrast_id": "a→absent"}, "10\\+3"),
    ],
)
def test_rejects_invalid_comparisons(update, match):
    with pytest.raises(ValueError, match=match):
        read(dict(family_root="other", comparison_family_root="ten", contrast_id="a→b") | update)


def test_bad_joint_identity_and_shape_are_not_empty_results():
    request = dict(family_root="ten", contrast_id="a→b")
    with pytest.raises(ValueError, match="identity"):
        read(request, material() | {"input_id": "changed"})
    with pytest.raises(ValueError, match="dimensions"):
        read(request, material() | {"family_coefficients": {"coefficient": [[0]]}})


def test_continuous_pair_explicitly_pending_within_readable():
    value = family().model_copy(update={"kind": "continuous", "codes": []})
    options = comparison_options(
        value, input_id="input", result_id="result", contrast_id="increment"
    )
    assert options.pair_comparison_status == "not_supported"
    joint = dict(
        input_id="input",
        draws=3,
        family_coefficients={"coefficient": [[1] * 4, [2] * 4, [3] * 4]},
        focal_global_coefficients={"continuous": {"slope": [1, 1, 1]}},
    )
    request = c.FamilyComparisonRequest(family_root="ten", contrast_id="increment")
    result = derive_comparison(
        value, {"parameter": "slope"}, joint, request, input_id="input", result_id="result"
    )
    assert result.comparison.log_odds.mean == 3
    with pytest.raises(ValueError, match="not confirmed"):
        derive_comparison(
            value,
            {"parameter": "slope"},
            joint,
            request.model_copy(update={"comparison_family_root": "other"}),
            input_id="input",
            result_id="result",
        )


def test_options_reader_uses_frozen_names_and_identities(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from grammosaic.modeling.methods import additive_service
    from grammosaic.modeling.methods.family_comparisons import read_family_options

    value = family()
    specification = SimpleNamespace(
        family_heterogeneity=SimpleNamespace(coefficient=SimpleNamespace(focal_variable_id="x"))
    )
    meta = dict(
        specification=specification,
        terms=[
            dict(
                variable_id="x",
                kind="nominal",
                index_variable_mapping=[dict(code_id=code) for code in value.codes],
            )
        ],
    )
    result = SimpleNamespace(specification=specification, family_heterogeneity=value)
    monkeypatch.setattr(c, "frozen_specification", lambda spec: spec)
    monkeypatch.setattr(additive_service, "read_input", lambda *a, **kw: meta)
    monkeypatch.setattr(additive_service, "read_result", lambda *a, **kw: result)
    rows = [
        dict(
            family_root=s.family_root,
            language_object_key=f"{s.family_root}-{i // 2}",
            language_classification=dict(language_classification_root_name="Name " + s.family_root),
        )
        for s in value.support
        for i in range(s.contributions)
    ]
    (tmp_path / "input-contributions.json").write_text(json.dumps(rows))
    # Persisted order is the sorted coefficient order, not UI presentation order.
    value.support.sort(key=lambda s: s.family_root)
    options = read_family_options(
        tmp_path,
        tmp_path,
        expected_input_id="input",
        expected_result_id="result",
        contrast_id="a→b",
    )
    assert options.support[0].family_name == "Name below"
    assert options.eligible_family_roots == ["other", "ten"]
    value.codes = ["b", "a", "absent"]
    with pytest.raises(ValueError, match="category identities"):
        read_family_options(
            tmp_path, tmp_path, expected_input_id="input", expected_result_id="result"
        )


@pytest.mark.parametrize("bad", [-0.1, float("nan"), float("inf")])
def test_support_rejects_invalid_persisted_weights(bad):
    from pydantic import ValidationError

    payload = family().support[0].model_dump()
    payload["category_support"]["a"] = bad
    with pytest.raises(ValidationError):
        c.FamilySupport.model_validate(payload)
