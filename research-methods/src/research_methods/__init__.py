"""Independent statistical kernels for explicitly supplied scientific inputs."""

from .descriptive import inverse_empirical_quantile, weighted_contingency, weighted_distribution
from .reduction import fit_reduction_values, project_reduction_values
from .transforms import composite_value, formula, numerical_value

__version__ = "0.1.0"
__all__ = [
    "composite_value",
    "weighted_contingency",
    "inverse_empirical_quantile",
    "weighted_distribution",
    "fit_reduction_values",
    "project_reduction_values",
    "formula",
    "numerical_value",
]
