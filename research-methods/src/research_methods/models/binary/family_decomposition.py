"""Binary fits use the common regression design geometry."""

from ..bayesian_regression import FamilyDecomposition
from ..bayesian_regression.family_decomposition import (
    decompose_design as _decompose,
    identified_direction as identified_direction,
    observed_design_null_space as observed_design_null_space,
    orthogonal_to_null_space as orthogonal_to_null_space,
)


def predictor_prior(raw):
    if raw and "pairwise_log_odds_sd" in raw:
        raw["pairwise_sd"] = raw.pop("pairwise_log_odds_sd")
    return raw


def predictor_decomposition(config):
    raw = config.model_dump(mode="json") if hasattr(config, "model_dump") else dict(config)
    raw["between_prior"] = predictor_prior(dict(raw["between_prior"]))
    return FamilyDecomposition.model_validate(raw)


def decompose_design(config, *args, **kwargs):
    return _decompose(predictor_decomposition(config), *args, **kwargs)
