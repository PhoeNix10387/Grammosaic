"""Synthetic hand calculations for language-equal within/between inputs."""

import numpy as np
import pytest
from pydantic import ValidationError

from grammosaic.modeling.methods.additive_contracts import FamilyDecomposition, Specification
from research_methods.models.bayesian_regression.family_decomposition import decompose_design
from research_methods.models.bayesian_regression import FamilyDecomposition as PredictorDecomposition
from tests.fixtures.modeling.additive import fixture


def build(kind, values):
    included = [dict(identity=(k, str(i))) for i, k in enumerate(["a", "a", "b", "c", "d"])]
    weights = np.array([0.5, 0.5, 1, 1, 1])
    continuous = kind == "continuous"
    names = ["beta:x"] if continuous else ["u:x[1]", "u:x[2]"]
    mapping = [dict(parameter=n, code_id=c) for n, c in zip(names, ["A", "B"], strict=False)]
    term = dict(variable_id="x", kind=kind, index_variable_mapping=mapping)
    columns = ["alpha", *names]
    matrix = [np.ones(5), *np.array(values).T]
    means, sds = [0.0] * len(columns), [1.0] * len(columns)
    blocks, contrasts = [], [dict(variable_id="x")]
    prior = dict(center=0, sd=2) if continuous else dict(pairwise_sd=2)
    meta = decompose_design(
        PredictorDecomposition(focal_variable_id="x", between_prior=prior),
        included,
        weights,
        columns,
        matrix,
        means,
        sds,
        blocks,
        [term],
        contrasts,
        dict(a="f", b="f", c="g", d="h"),
    )
    return meta, np.column_stack(matrix), columns, blocks, contrasts


def test_multisociety_continuous_language_equal_means_and_no_duplicate_raw_x():
    meta, matrix, columns, _, contrasts = build("continuous", [[0], [4], [6], [10], [14]])
    assert meta["language_values"] == [[2.0], [6.0], [10.0], [14.0]]
    assert meta["overall_mean"] == [8.0]
    assert meta["family_support"][0]["mean"] == [4.0]
    np.testing.assert_allclose(matrix[:, 1], [-2, -2, 2, 0, 0])
    np.testing.assert_allclose(matrix[:, 2], [-4, -4, -4, 2, 6])
    assert columns == ["alpha", "beta:x", "beta_between:x"]
    assert contrasts == []
    assert meta["family_support"][1]["within_rank"] == 0


@pytest.mark.parametrize("kind", ["nominal", "ordinal"])
def test_composition_not_numeric_code_average(kind):
    meta, matrix, columns, blocks, _ = build(kind, [[1, 0], [0, 1], [1, 0], [0, 1], [0, 1]])
    assert meta["language_values"][0] == [0.5, 0.5]
    np.testing.assert_allclose(matrix[:, 1:3].sum(axis=1), 0)
    np.testing.assert_allclose(matrix[:, 3:].sum(axis=1), 0)
    assert len(blocks) == 1
    assert columns[-2:] == ["u_between:x[1]", "u_between:x[2]"]


def test_no_within_information_is_explicit_and_languages_retained():
    meta, _, _, _, _ = build("continuous", [[2], [2], [2], [10], [14]])
    assert meta["within_rank"] == 0
    assert "no likelihood information" in meta["within_information_reason"]
    assert len(meta["language_keys"]) == 4


def test_specification_rejects_missing_focal_and_wrong_prior():
    raw = fixture()[2].model_dump(mode="json")
    raw["family_decomposition"] = dict(
        focal_variable_id="missing", between_prior=dict(center=0, sd=1)
    )
    with pytest.raises(ValidationError, match="specified X"):
        Specification.model_validate(raw)
    raw["family_decomposition"]["focal_variable_id"] = "X1"
    with pytest.raises(ValidationError, match="match focal"):
        Specification.model_validate(raw)


@pytest.mark.parametrize("kind", ["continuous", "nominal", "ordinal"])
@pytest.mark.parametrize("varying", [False, True])
def test_real_r_prepare_and_prior_draws_without_fit(tmp_path, monkeypatch, kind, varying):
    from grammosaic.data.samples.analysis_wide import write_analysis_wide
    from grammosaic.data.samples.frozen_review import FrozenPreparationReader
    from grammosaic.modeling.methods import additive_service as service
    from grammosaic.modeling.methods.predictive_service import calculate_predictive_review
    from tests.fixtures.modeling.additive import reader_and_spec

    reader, spec = reader_and_spec((kind,))
    raw = spec.model_dump(mode="json")
    raw["parameters"] = dict(phylogeny=None, spatial=None)
    raw["family_decomposition"] = dict(
        focal_variable_id="X1", between_prior=raw["terms"][0]["prior"]
    )
    if varying:
        raw["family_heterogeneity"] = dict(
            intercept_prior=dict(sigma=1, probability=0.05),
            coefficient=dict(focal_variable_id="X1", prior=dict(sigma=1, probability=0.05)),
        )
    spec = Specification.model_validate(raw)
    source = tmp_path / "source"
    write_analysis_wide(reader.header, reader.table, source)
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)
    output = tmp_path / "input"
    view = service.prepare_saved(source, tmp_path / "catalog", spec, output, resources=None)
    assert view.design.family_decomposition["focal_variable_id"] == "X1"
    assert not view.planned_contrasts
    prior = calculate_predictive_review(
        output,
        tmp_path / "prior",
        kind="prior",
        expected_input_id=view.input_id,
        draws=10,
        seed=123,
    )
    assert prior.model_scope == "full_model"
    if not varying:
        import json

        from grammosaic.modeling.methods import relationship_runtime as storage
        from tests.fixtures.modeling.additive_saved import mock_fit_files

        def fake_fit(action, source, destination, **kwargs):
            assert action == "fit"
            mock_fit_files(source, destination)
            path = destination / "result.json"
            value = json.loads(path.read_text())
            value["phylogeny_sigma"] = None
            value["spatial"] = None
            storage.save(path, value)

        monkeypatch.setattr(storage, "_run_r", fake_fit)
        result = service.fit_saved(
            output, tmp_path / "fake-result", expected_input_id=view.input_id
        )
        assert not result.contrasts
        assert {p.estimand for p in result.parameters} == {
            "overall",
            "within_family",
            "between_family",
        }
        assert len(result.parameters) == len(view.design.columns)
        assert result.category_probabilities.status == "not_computed"
        assert result.family_decomposition.focal_variable_id == "X1"
        assert "shared across families" in result.family_decomposition.conditioning
        assert [fact.pointer for fact in result.facts if fact.key.startswith("decomposition_")] == [
            f"/family_decomposition/contrasts/{i}"
            for i in range(len(result.family_decomposition.contrasts))
        ]
        assert {contrast.estimand for contrast in result.family_decomposition.contrasts} == {
            "within_family",
            "between_family",
            "between_minus_within",
        }


def test_only_within_variation_and_identical_compositions():
    meta, _, _, _, _ = build("continuous", [[0], [0], [4], [2], [2]])
    assert meta["between_rank"] == 0
    assert meta["within_rank"] == 1
    meta, _, _, _, _ = build("nominal", [[0.5, 0.5]] * 5)
    assert meta["within_rank"] == meta["between_rank"] == 0


def test_only_within_variation_does_not_invent_between_information():
    design, _, _, _, _ = build("continuous", [[2], [2], [-2], [0], [0]])
    assert design["within_rank"] == 1
    assert design["between_rank"] == 0
    assert design["within_information_reason"] is None
    assert "no likelihood information" in design["between_information_reason"]
    assert design["overall_mean"] == [0.0]
    assert all(s["mean"] == [0.0] for s in design["family_support"])
