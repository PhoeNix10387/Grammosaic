"""One predictor design across response distributions."""

import numpy as np

from research_methods.models.bayesian_regression import (
    CenteredIndexPrior,
    ContinuousTerm,
    FamilyDecomposition,
    GaussianPrior,
    IndexTerm,
    SourceLevel,
    WeightedSD,
    build_predictors,
)


def test_design_uses_only_predictors_and_preserves_language_projection():
    prior = GaussianPrior(center=0, sd=1)
    x = ContinuousTerm(
        variable_id="x", kind="continuous", unit="years", scale=WeightedSD(), prior=prior
    )
    category = IndexTerm(
        variable_id="group",
        kind="nominal",
        levels=[SourceLevel(code_id=i) for i in ("a", "b")],
        prior=CenteredIndexPrior(pairwise_sd=2),
    )
    records = [
        dict(
            language_object_key=language,
            society_object_key=s,
            values=dict(x=v, group=g),
            continuous_outcome=y,
        )
        for language, s, v, g, y in [
            ("L2", "S1", 3, "b", 4.2),
            ("L1", "S2", 1, "a", 0.9),
            ("L1", "S3", 5, "b", 0.9),
            ("L3", "S4", 8, "a", 9.2),
        ]
    ]

    def build(data):
        return build_predictors(
            [x, category],
            data,
            intercept_prior=prior,
            decomposition=FamilyDecomposition(focal_variable_id="x", between_prior=prior),
            family_roots={"L1": "F", "L2": "F", "L3": "G"},
        )

    result = build(records)
    assert not result["issues"]
    assert result["contribution_keys"][2] == ("L1", "S3")
    assert result["weights"] == [1, 0.5, 0.5, 1]
    design = result["design"]
    assert design["language_keys"] == ["L1", "L2", "L3"]
    assert "fixed_part_prior_predictive" not in design
    assert "log_odds" not in str(result)
    reversed_rows = [dict(row, continuous_outcome=None) for row in reversed(records)]
    np.testing.assert_allclose(
        build(reversed_rows)["design"]["language_matrix"], design["language_matrix"]
    )
    assert design["family_decomposition"]["within_parameters"] == ["beta:x"]
    assert design["constraints"]


def test_many_language_terms_are_declared_by_the_call_not_inferred_from_columns():
    prior = GaussianPrior(center=0, sd=1)
    keys = [f"language:{n}" for n in range(12)]
    terms = [
        ContinuousTerm(variable_id=key, source_role="language", kind="continuous", unit="points",
                       scale=WeightedSD(), prior=prior)
        for key in keys
    ]
    values = np.random.default_rng(42).normal(size=(30, len(keys)))
    rows = [
        {"language_object_key": f"L{i}", "values": dict(zip(keys, row, strict=True))}
        for i, row in enumerate(values.tolist())
    ]
    all_terms = build_predictors(terms, rows, intercept_prior=prior)
    assert not all_terms["issues"]
    assert all_terms["contribution_keys"] == [(f"L{i}", None) for i in range(30)]
    reduced = build_predictors(terms[:-1], [
        {**r, "values":{k:v for k,v in r["values"].items() if k!=keys[-1]}} for r in rows
    ], intercept_prior=prior)
    assert not reduced["issues"]
    assert reduced["weights"] == all_terms["weights"] == [1] * 30
    assert keys[-1] not in str(reduced["design"])
    assert all(key in str(all_terms["design"]) for key in keys)
