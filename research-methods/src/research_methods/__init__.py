"""Independent statistical kernels for explicitly supplied scientific inputs."""

from .descriptive import (
    WeightedContingency,
    inverse_empirical_quantile,
    weighted_contingency,
    weighted_distribution,
)
from .imputation import multiple_imputation
from .imputation_validation import validate_imputation
from .masked_validation import compare_masked_predictions
from .reduction import fit_reduction_values, project_reduction_values
from .sensitivity import compare_sensitivity
from .transforms import composite_value, formula, numerical_value

__version__ = "0.1.0"
__all__ = [
    "composite_value",
    "compare_masked_predictions",
    "multiple_imputation",
    "validate_imputation",
    "compare_sensitivity",
    "weighted_contingency",
    "WeightedContingency",
    "inverse_empirical_quantile",
    "weighted_distribution",
    "fit_reduction_values",
    "project_reduction_values",
    "formula",
    "numerical_value",
]
