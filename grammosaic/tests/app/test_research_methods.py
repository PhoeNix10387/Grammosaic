"""The installed methods package is usable without the application runtime."""

import subprocess
import sys


def test_installed_methods_import_without_grammosaic():
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """import importlib.abc
import sys

class NoApplication(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'grammosaic', 'research_data'}:
            raise AssertionError('Methods must not import the application')

sys.meta_path.insert(0, NoApplication())
from research_methods.reduction import fit_reduction_values, project_reduction_values
from research_methods.transforms import formula, numerical_value
from research_methods.models.bayesian_regression import (
    BernoulliLogit, GaussianIdentity, OrdinalLogit, build_predictors, freeze_regression_input,
    decomposition_results,
)
from research_methods.bernoulli import predictive, predictive_summaries, inclusion_predictive
from research_methods.evaluation import compare_scores
from research_methods.dependence.phylogeny import bm_branch_basis
assert all(callable(c) for c in (BernoulliLogit, GaussianIdentity, OrdinalLogit))
assert callable(build_predictors) and callable(freeze_regression_input)
from research_methods.missing import pool_scalar_estimates
assert callable(predictive.summarize_predictive_review)
assert callable(predictive_summaries.derive_checks)
assert callable(inclusion_predictive.summarize_inclusion_predictive)
assert callable(decomposition_results.derive_decomposition)
assert callable(compare_scores)
assert callable(pool_scalar_estimates)
assert callable(bm_branch_basis)
assert callable(fit_reduction_values) and callable(project_reduction_values)
assert formula('x1 + 1', 1)([2]) == 3
assert numerical_value('affine', 2, multiplier=3, offset=1) == 7
""",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
