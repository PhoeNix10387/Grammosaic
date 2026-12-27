"""Model-based completions of one society outcome with paired departures from MAR."""

from __future__ import annotations

import numpy as np

from .completion import Draw, Scenario, _paired_sensitivity
from .completion_design import design
from .completion_draws import Nominal, Normal, Ordinal, categorical_draws
from .measurement_values import _category, _finite


def _sample(probabilities, uniform, event, tilt):
    if tilt:
        # Reweight the outcome event only. Relative odds among other categories stay fixed.
        with np.errstate(divide="ignore"):
            logp = np.log(probabilities)
        logp[:, :, event] += tilt
        probabilities = np.exp(logp - np.max(logp, axis=2, keepdims=True))
        probabilities /= probabilities.sum(axis=2, keepdims=True)
    if not np.isfinite(probabilities).all():
        raise ArithmeticError("Nonfinite conditional probabilities")
    cumulative = probabilities.cumsum(axis=-1)
    cumulative[:, :, -1] = 1.0
    return (uniform[:, :, None] >= cumulative).sum(axis=-1)


def conditional_draws(
    frame,
    predictors,
    *,
    seed,
    imputations=30,
    groups=None,
    squares=(),
    interactions=(),
    prior_sd=1.5,
    normal_prior=None,
    support="joint",
    allow_prior_extrapolation=False,
    event=None,
    sensitivity_shift=0.0,
    sensitivity_log_odds=0.0,
    proposals=2048,
):
    """One fitted posterior, shared parameter and predictive draws across sensitivity scenarios."""
    if type(imputations) is not int or imputations < 2 or type(seed) is not int or seed < 0:
        raise ValueError("Supply at least two completions and a nonnegative integer seed")
    if type(proposals) is not int or proposals < 2 or _finite(prior_sd, "prior SD") <= 0:
        raise ValueError("Use a positive prior scale and multiple proposal draws")
    shift = _finite(sensitivity_shift, "shift")
    tilt = _finite(sensitivity_log_odds, "log odds delta")
    codes = list(map(_category, frame.levels))
    if not codes and (event is not None or tilt):
        raise ValueError("A numeric target uses an additive shift only")
    if codes and (
        normal_prior is not None
        or shift
        or (event is not None or tilt)
        and _category(event) not in codes
    ):
        raise ValueError("A discrete target uses an event log odds tilt on an original code")
    rng = np.random.default_rng(seed)
    selected, unsupported, meta, inputs = design(
        frame,
        predictors,
        groups=groups or {},
        squares=squares,
        interactions=interactions,
        prior_sd=float(prior_sd),
        support=support,
        allow_prior_extrapolation=allow_prior_extrapolation,
    )
    refs = (
        "posterior-completion",
        "imputation-practice",
        *(["ordinal-logit"] if frame.kind == "ordinal" else []),
    )
    meta.update(
        seed=seed,
        requested=imputations,
        normal_prior=normal_prior,
        kind=frame.kind,
        terms_unit="residual_sd" if not codes else "logit",
        event=event,
    )

    def unavailable(reason):
        return [
            Scenario(
                frame,
                "conditional",
                dict(meta, problem=reason),
                unsupported=unsupported | dict.fromkeys(selected, reason),
                references=refs,
            )
        ]

    if not selected:
        return [Scenario(frame, "conditional", meta, unsupported=unsupported, references=refs)]
    x, new, scales = inputs
    y = np.array(
        [
            codes.index(_category(frame.values[k])) if codes else frame.values[k]
            for k in frame.observed
        ]
    )
    if len(y) < 2 or (codes and len(set(y)) == 1):
        return unavailable("insufficient_target_variation")
    if not codes and y.min() == y.max() and normal_prior is None:
        return unavailable("no_residual_scale")
    try:
        if not codes:
            model = Normal(x, y, scales, normal_prior)
            params, info = model.simulate(imputations, rng)
            sample = model.forecast(new, params, rng)
        else:
            meta["observed_by_level"] = np.bincount(y, minlength=len(codes)).tolist()
            cls = Ordinal if frame.kind == "ordinal" else Nominal
            model = cls(x, y, scales, len(codes))
            params, info = categorical_draws(model, imputations, proposals, rng)
            probabilities = model.probabilities(new, params)
            uniform = rng.random((imputations, len(selected)))
            index = codes.index(_category(event)) if event is not None else None
            info["few_effective_proposals"] = info["effective_proposals"] < imputations
    except (ValueError, np.linalg.LinAlgError, ArithmeticError) as exc:
        return unavailable(str(exc))
    meta["numerics"] = info
    meta["parameter_draws"] = params.tolist()
    output = []
    for s, d in [(0.0, 0.0), (shift, tilt)] if shift or tilt else [(0.0, 0.0)]:
        draws = []
        if codes:
            choices = _sample(probabilities, uniform, index, d)
            adjustable = (
                int(
                    ((probabilities[:, :, index] > 0) & (probabilities[:, :, index] < 1))
                    .any(axis=0)
                    .sum()
                )
                if d
                else 0
            )
            for row in choices:
                draws.append(Draw({k: frame.levels[j] for k, j in zip(selected, row, strict=True)}))
        else:
            adjustable = len(selected) if s else 0
            for row in sample + s:
                if not np.isfinite(row).all():
                    draws.append(Draw(error="nonfinite_conditional_draw"))
                else:
                    draws.append(Draw(dict(zip(selected, map(float, row), strict=True))))
        extra = ("delta-adjustment",) if d else ("imputation-shift",) if s else ()
        output.append(
            Scenario(
                frame,
                "conditional",
                dict(meta, shift=s, log_odds=d, adjustable=adjustable),
                tuple(draws),
                unsupported,
                references=refs + extra,
            )
        )
    return _paired_sensitivity(output)
