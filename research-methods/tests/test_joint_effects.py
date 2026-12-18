"""Independent calibration of the fitted components on fixed, synthetic populations."""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from scipy.special import expit

from research_methods.models import bayesian_regression as br


@pytest.mark.skipif(not shutil.which("Rscript"), reason="requires R-INLA")
def test_family_deviations_joint_draws_and_ordered_thresholds(tmp_path):
    prior = br.GaussianPrior(center=0.5, sd=1.1)
    scale = br.NaturalScale(reference=0, amount=1, unit="length")
    term = br.ContinuousTerm(variable_id="x", unit="length", scale=scale, prior=prior)
    paths = []

    def emit(name, outcomes, x, decl, **kwargs):
        rows = [
            dict(language_object_key=f"L{i:04}", values={"x": float(value)})
            for i, value in enumerate(x)
        ]
        paths.append(
            br.freeze_regression_input(
                tmp_path / (name + ".json"),
                rows=rows[::-1],
                outcome=decl,
                outcomes=dict(zip([r["language_object_key"] for r in rows], outcomes, strict=True)),
                terms=[term],
                intercept_prior=prior,
                **kwargs,
            )
        )

    x = np.tile(np.arange(-2, 3), 8)
    roots = {f"L{i:04}": f"family{i // 5}" for i in range(len(x))}
    deviations = np.repeat(np.arange(-4, 4) / 5, 5)
    y = (
        0.45
        + deviations
        + (0.9 - deviations * 0.8) * x
        + np.random.default_rng(33).normal(size=len(x))
    )
    emit(
        "varying",
        y,
        x,
        br.GaussianIdentity(variable_id="count", unit="markers"),
        family_roots=roots,
        family_effects=dict(intercept=dict(sigma=0.7), slope=dict(sigma=0.5), slope_variable="x"),
        likelihood_hyper=dict(prec=dict(initial=0, fixed=True)),
    )
    emit(
        "binary",
        ["on" if value > 0 else "off" for value in y],
        x,
        br.BernoulliLogit(variable_id="flag", codes={"on": 1, "off": 0}),
    )
    levels = ["earlier", "same", "later"]
    ordered = []
    for position in (-1, 0, 1):
        cut = expit(np.array([-0.7, 1.2]) - 0.65 * position)
        ordered.extend(levels[i] for i in np.searchsorted(cut, (np.arange(300) + 0.5) / 300))
    emit(
        "ordered",
        ordered,
        np.repeat([-1, 0, 1], 300),
        br.OrdinalLogit(variable_id="Y", levels=levels),
    )
    path = Path(br.__file__).parent
    subprocess.run(
        [
            "Rscript",
            "--vanilla",
            Path(__file__).with_suffix(".R"),
            path.parents[1] / "dependence/components.R",
            path / "regression_input.R",
            *paths,
        ],
        check=True,
    )
