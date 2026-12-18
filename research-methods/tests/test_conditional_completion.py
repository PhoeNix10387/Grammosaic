"""Independent posterior, support and repeated-draw checks on society outcomes."""

import numpy as np
import pytest
from scipy.integrate import quad
from scipy.optimize import approx_fprime
from scipy.special import expit, softmax

from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.completion_draws import Nominal, Ordinal


@pytest.mark.parametrize("model", [Nominal, Ordinal])
def test_likelihood_matches_direct_class_probabilities_and_gradient(model):
    rng = np.random.default_rng(14)
    x = rng.normal(size=(22, 3))
    y = rng.integers(0, 4, size=len(x))
    scales = np.array([0.7, 0.4, 1.5])
    fit = model(x, y, scales, 4)
    for theta in rng.normal(size=(4, fit.dim)):

        def loss(theta):
            if model == Ordinal:
                cuts = np.r_[0, np.exp(theta[3:]).cumsum()]
                p = expit(cuts[None, :] - (x @ (scales * theta[:3]))[:, None])
                probs = np.diff(np.column_stack([np.zeros(len(x)), p, np.ones(len(x))]), axis=1)
            else:
                logits = x @ (scales[:, None] * theta.reshape(3, 3)) @ fit.basis
                probs = softmax(logits, axis=1)
            assert fit.probabilities(x, theta[None, :])[0] == pytest.approx(probs)
            return 0.5 * np.dot(theta, theta) - np.log(probs[np.arange(len(y)), y]).sum()

        actual, gradient = fit.objective(theta)
        assert actual == pytest.approx(loss(theta), abs=1e-10)
        assert gradient == pytest.approx(approx_fprime(theta, loss, 2e-7), abs=8e-5)
        assert fit.log_density(theta[None, :])[0] == pytest.approx(-actual)


def test_binary_matches_one_dimensional_quadrature():
    rows = [dict(unit_id=str(i), target=int(i < 8) if i < 12 else None) for i in range(17)]
    f = Population.from_rows(rows, kind="binary", levels=[0, 1])
    a, b = f.conditional(
        {}, seed=145, imputations=5000, proposals=40000, event=1, sensitivity_log_odds=1
    )

    def integrand(z):
        return expit(1.5 * z) ** 8 * expit(-1.5 * z) ** 4 * np.exp(-0.5 * z * z)

    norm = quad(integrand, -15, 15)[0]
    expected = quad(lambda z: integrand(z) * expit(1.5 * z), -15, 15)[0] / norm
    ps = expit(1.5 * np.array(a.details["parameter_draws"]).ravel())
    assert np.mean(ps) == pytest.approx(expected, abs=0.01)
    assert np.var(ps) == pytest.approx(
        quad(lambda z: integrand(z) * (expit(1.5 * z) - expected) ** 2, -15, 15)[0] / norm,
        abs=0.002,
    )
    assert a.details["parameter_draws"] == b.details["parameter_draws"]
    assert a.details["numerics"]["effective_proposals"] > 20000
    assert b.details["adjustable"] == 5
    outcomes = np.array([list(r.values.values()) for r in a.repetitions])
    assert outcomes.mean() == pytest.approx(expected, abs=0.012)
    assert np.cov(outcomes.T)[0, 1] == pytest.approx(np.var(ps), abs=0.012)
    assert all(
        r.values[k] <= s.values[k]
        for r, s in zip(a.repetitions, b.repetitions, strict=True)
        for k in r.values
    )


def test_gaussian_posterior_predictive_mean_and_variance_with_shared_uncertainty():
    f = Population.from_rows(
        [dict(unit_id=str(i), target=x) for i, x in enumerate([-2.0, -1.0, 3.0, 4.0, None, None])],
        kind="numeric",
    )
    a, b = f.conditional(
        {},
        seed=200,
        imputations=15000,
        normal_prior=(0.0, 1.0),
        prior_sd=1.0,
        sensitivity_shift=3.0,
    )
    xy = np.array([list(d.values.values()) for d in a.repetitions])
    # Normal mean conditional on variance has precision 1 + 4.
    mu = 4 / 5
    sigma2 = (1.0 + 0.5 * (30.0 - mu**2 * 5)) / (2 + 4 / 2 - 1)
    assert xy.mean() == pytest.approx(mu, abs=0.06)
    assert xy.var() == pytest.approx(sigma2 * (1 + 1 / 5), abs=0.2)
    assert np.cov(xy.T)[0, 1] == pytest.approx(sigma2 / 5, abs=0.16)
    assert xy + 3 == pytest.approx(np.array([list(d.values.values()) for d in b.repetitions]))
    assert a.original_values()["0"] == b.original_values()["0"] == -2.0


@pytest.mark.parametrize("kind", ["numeric", "binary", "categorical", "ordinal"])
def test_pattern_conditioning_and_joint_support_are_explicit(kind):
    data = []
    for j in range(3):
        for x, y in [(0, 0), (0, 1), (1, 0), (None, 1)]:
            data.append(
                dict(
                    unit_id=str(len(data)),
                    target=(j + len(data) // 2) % (2 if kind == "binary" else 3),
                    x=x,
                    y=y,
                    language=str(len(data) % 2),
                    area=str(j),
                )
            )
    for name, x, y, group in [
        ("joint", 1, 1, "1"),
        ("gap", None, 1, "1"),
        ("outside", None, None, "1"),
        ("new", 0, 1, "new"),
        ("unknown", 0, 1, None),
        ("extra", -1, 0, "1"),
    ]:
        data.append(dict(unit_id=name, x=x, y=y, target=None, area=group, language="1"))
    f = Population.from_rows(
        data, kind=kind, levels=[] if kind == "numeric" else range(2 if kind == "binary" else 3)
    )

    def model(**kw):
        return f.conditional(
            {"x": "numeric", "y": "numeric", "language": "categorical"},
            groups={"area": 0.3},
            squares=["x"],
            interactions=[("y", "language")],
            seed=2,
            imputations=15,
            **kw,
        )[0]

    a = model()
    assert set(a.completed_keys) == {"gap"}
    assert a.unsupported["outside"] == "absent_auxiliary_pattern"
    assert a.unsupported["new"] == a.unsupported["unknown"] == "no_observed_group"
    assert a.unsupported["joint"] == a.unsupported["extra"] == "outside_joint_hull"
    b = model(support="marginal")
    assert set(b.completed_keys) == {"gap", "joint"}
    assert b.details["extrapolation"] == {"joint": "outside_joint_hull"}
    assert b.repetitions == model(support="marginal").repetitions
    assert f.row("gap")["x"] is None and f.values["gap"] is None
    assert all(set(d.values) == {"gap"} for d in a.repetitions)
    if kind != "numeric":
        assert all(d.values["gap"] in f.levels for d in a.repetitions)
    assert (
        analyze(a, event=1 if kind != "numeric" else None, estimand="frequency").summary["status"]
        == "unsupported"
    )


def test_no_guess_for_missing_profile_or_absent_domain():
    f = Population.from_rows(
        [dict(unit_id="a", x="A", target=0), dict(unit_id="b", x="B", target=None)],
        kind="binary",
        levels=[0, 1],
    )
    (a,) = f.conditional({"x": "categorical"}, seed=3)
    assert a.unsupported == {"b": "unseen_level"} and not a.repetitions
    (s,) = f.conditional({}, seed=3)
    assert s.details["problem"] == "insufficient_target_variation"
    assert not s.repetitions
    with pytest.raises(ValueError, match="itself"):
        f.conditional({"target": "categorical"}, seed=3)
    with pytest.raises(ValueError, match="Unknown"):
        Population.from_rows([dict(unit_id="a", target=False)], kind="binary", levels=[0, 1])
