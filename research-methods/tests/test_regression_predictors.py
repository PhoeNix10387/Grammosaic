"""One predictor design for a continuous outcome and the original binary executor."""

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
