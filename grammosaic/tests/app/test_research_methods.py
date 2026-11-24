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
from research_methods.models.binary import design, execution, schema
from research_methods.dependence.phylogeny import bm_branch_basis
assert callable(execution.prepare_input) and callable(execution.fit_input)
assert execution.RUNNER.is_file()
request = schema.ConstructionRequest(y_id='Y', y_codes={'0': 0, '1': 1}, terms=[],
    intercept_prior=schema.GaussianPrior(center=0, sd=1.5))
rows = [schema.CandidateRow(language_object_key=str(i), society_object_key='s'+str(i),
    cells={'Y': schema.CandidateCell(status='usable', value=str(i), code_id=str(i))})
    for i in (0, 1)]
assert design.construct_preview(request, rows).status == 'candidate'
from research_methods.models.binary import (
    posterior, probabilities, predictive, predictive_summaries, inclusion_predictive,
    decomposition_results, inclusion, ess, loo, comparison,
)
from research_methods.missing import pool_scalar_estimates
assert callable(posterior.read_shared_posterior)
assert callable(probabilities.summarize_joint_draws)
assert callable(predictive.summarize_predictive_review)
assert callable(predictive_summaries.derive_checks)
assert callable(inclusion_predictive.summarize_inclusion_predictive)
assert callable(decomposition_results.derive_decomposition)
assert callable(inclusion.prepare_input) and callable(inclusion.fit_input)
assert callable(ess.run_saved_ess) and callable(loo.run_saved_loo)
assert callable(comparison.paired_elpd_difference)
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
