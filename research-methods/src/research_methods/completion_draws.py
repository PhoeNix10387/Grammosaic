"""Posterior simulation for a single conditional outcome. No file or study access."""

from __future__ import annotations

import numpy as np
from scipy.linalg import helmert, solve_triangular
from scipy.optimize import minimize
from scipy.special import expit, log_expit, logsumexp, softmax

from .centering import Center, fit_center


class Normal:
    """Normal coefficients conditional on residual SD and an inverse gamma variance."""

    def __init__(self, x, y, scales, prior):
        self.x = x
        if prior is None:
            self.center = fit_center(y)
        else:
            location, scale = map(float, prior)
            self.center = Center(location, 0.0, scale)
        self.location, self.scale = self.center.mean, self.center.sd
        if not np.isfinite([self.location, self.scale]).all() or self.scale <= 0:
            raise ValueError("Set a finite Gaussian prior center and positive residual scale")
        scaled = self.center.center(y) / self.scale
        # Keep prior-only directions even when the likelihood is rank deficient.
        # QR avoids squaring the condition number in the normal equations.
        augmented = np.vstack([x, np.diag(1 / scales)])
        q, root = np.linalg.qr(augmented, mode="reduced")
        self.root = root * np.sign(np.diag(root))[:, None]
        self.mean = solve_triangular(root, q[: len(y)].T @ scaled)
        self.shape = 2.0 + len(y) / 2
        # Use sums of squares to avoid cancellation in near-exact regressions.
        self.rate = 1.0 + 0.5 * (
            ((scaled - x @ self.mean) ** 2).sum() + ((self.mean / scales) ** 2).sum()
        )

    def simulate(self, count, rng):
        residual = 1 / np.sqrt(rng.gamma(self.shape, 1 / self.rate, size=(count, 1)))
        noise = solve_triangular(
            self.root,
            rng.normal(size=(len(self.mean), count)),
            lower=False,
        ).T
        params = np.column_stack([self.mean + noise * residual, residual])
        info = dict(
            algorithm="conjugate_gaussian",
            location=self.location,
            origin=self.center.origin,
            offset=self.center.offset,
            scale=self.scale,
            variance_shape=self.shape,
            variance_rate=float(self.rate),
        )
        return params, info

    def forecast(self, x, params, rng):
        noise = rng.normal(size=(len(params), len(x)))
        value = self.scale * (params[:, :-1] @ x.T + params[:, [-1]] * noise)
        return self.center.origin + (self.center.offset + value)


class Nominal:
    """Symmetric normal priors in orthonormal category contrasts."""

    def __init__(self, x, y, scales, levels):
        self.x = x
        self.y = y
        self.basis = helmert(levels)
        if levels == 2:
            # A unit coefficient changes the log odds of the second class by one.
            self.basis = -self.basis / np.sqrt(2.0)
        self.dim = x.shape[1] * (levels - 1)
        self.classes = levels
        self.scales = scales

    def logits(self, draws, x):
        coefficients = draws.reshape(-1, x.shape[1], self.classes - 1) @ self.basis
        return (x * self.scales) @ coefficients

    def objective(self, theta):
        logits = self.logits(theta, self.x)[0]
        residual = softmax(logits, axis=1)
        obs = np.arange(len(self.y)), self.y
        residual[obs] -= 1
        error = (logsumexp(logits, axis=1) - logits[obs]).sum() + 0.5 * (theta @ theta)
        return error, ((self.x * self.scales).T @ residual @ self.basis.T).ravel() + theta

    def log_density(self, draws):
        logits = self.logits(draws, self.x)
        ll = logits[:, np.arange(len(self.y)), self.y] - logsumexp(logits, axis=-1)
        return ll.sum(axis=-1) - 0.5 * (draws**2).sum(axis=1)

    def probabilities(self, x, params):
        return softmax(self.logits(params, x), axis=-1)


class Ordinal:
    """Proportional odds with first cut fixed at zero and free positive spacings."""

    def __init__(self, x, y, scales, levels):
        self.x = x * scales
        self.y = y
        self.p = x.shape[1]
        self.scales = scales
        self.classes = levels
        self.dim = self.p + levels - 2

    def _components(self, draws):
        eta = draws[:, : self.p] @ self.x.T
        log_gaps = draws[:, self.p :]
        with np.errstate(over="ignore"):
            gaps = np.exp(log_gaps)
            cuts = np.column_stack(
                [
                    np.full(len(draws), -np.inf),
                    np.zeros(len(draws)),
                    gaps.cumsum(axis=1),
                    np.full(len(draws), np.inf),
                ]
            )
            lo = cuts[:, self.y] - eta
            hi = cuts[:, self.y + 1] - eta
            value = log_expit(hi) + log_expit(-lo)
        interior = (self.y > 0) & (self.y < self.classes - 1)
        if interior.any():
            with np.errstate(divide="ignore"):
                value[:, interior] += np.log(-np.expm1(-gaps[:, self.y[interior] - 1]))
        return value.sum(axis=-1), lo, hi, gaps

    def objective(self, theta):
        ll, lo, hi, gaps = self._components(theta[None, :])
        if not np.isfinite(ll[0]) or not np.isfinite(gaps).all():
            return np.inf, theta.copy()
        deta = expit(lo[0]) + expit(hi[0]) - 1.0
        grad = np.empty_like(theta)
        grad[: self.p] = deta @ self.x
        for level, gap in enumerate(gaps[0], 1):
            at = self.y == level
            with np.errstate(over="ignore"):
                extra = gap / np.expm1(gap) if gap else 1.0
            grad[self.p + level - 1] = (
                gap * (expit(-hi[0, at]).sum() - deta[self.y > level].sum()) + at.sum() * extra
            )
        return 0.5 * theta @ theta - ll[0], theta - grad

    def log_density(self, draws):
        ll, *_ = self._components(draws)
        return ll - 0.5 * (draws**2).sum(axis=1)

    def probabilities(self, x, params):
        eta = params[:, : self.p] @ (x * self.scales).T
        cuts = np.column_stack([np.zeros(len(params)), np.exp(params[:, self.p :]).cumsum(axis=1)])
        cumulative = expit(cuts[:, None, :] - eta[:, :, None])
        return np.diff(cumulative, axis=-1, prepend=0.0, append=1.0)


def categorical_draws(model, count, proposals, rng):
    """Correct a local multivariate t proposal against the full posterior."""
    opt = minimize(
        model.objective, np.zeros(model.dim), jac=True, method="BFGS", options={"gtol": 1e-7}
    )
    if not np.isfinite(opt.fun) or not np.isfinite(opt.jac).all() or np.max(abs(opt.jac)) > 1e-4:
        raise ValueError("Conditional mode did not converge")
    mode = opt.x
    columns = []
    for delta in np.diag(np.maximum(1.0, abs(mode)) * 1e-5):
        _, above = model.objective(mode + delta)
        _, below = model.objective(mode - delta)
        columns.append((above - below) / (2 * delta.sum()))
    precision = np.array(columns)
    root = np.linalg.cholesky((precision + precision.T) * 0.5)
    df = 7.0
    z = rng.normal(size=(proposals, model.dim))
    z /= np.sqrt(rng.chisquare(df, size=(proposals, 1)) / df)
    candidates = mode + solve_triangular(root.T, z.T, lower=False).T
    log_proposal = -0.5 * (df + model.dim) * np.log1p((z**2).sum(axis=1) / df)
    block = max(1, 1_000_000 // (len(model.y) * model.classes))
    log_target = np.concatenate(
        [model.log_density(candidates[i : i + block]) for i in range(0, proposals, block)]
    )
    weights = softmax(log_target - log_proposal)
    if not np.isfinite(weights).all():
        raise ValueError("Invalid importance weights")
    indices = rng.choice(proposals, size=count, p=weights)
    info = dict(
        algorithm="mode_t_importance_resampling",
        proposals=proposals,
        df=df,
        effective_proposals=float(1 / (weights @ weights)),
        largest_weight=float(weights.max()),
        distinct_parameters=len(set(indices)),
        max_gradient=float(abs(opt.jac).max()),
    )
    return candidates[indices], info
