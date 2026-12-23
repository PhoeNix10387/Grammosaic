"""Analyze a fixed set of contributions under alternative missing-outcome assumptions."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from math import exp, isfinite
from statistics import mean, variance

import numpy as np
from scipy.optimize import root
from scipy.special import expit
from scipy.stats import t

from .completion import Scenario
from .dependence.inference import ClusterDesign
from .measurement_values import _category, _finite, valid_cluster_label
from .method_references import method_references
from .missing import pool_scalar_estimates
from .sampling import frame_records


@dataclass(frozen=True)
class Estimate:
    """A complete-data scalar on the analysis scale and its sampling variance."""

    point: float
    variance: float | None
    df: float | None = None
    counts: list[dict] = field(default_factory=list)
    problem: str | None = None
    cluster_counts: tuple[int, ...] = ()
    inapplicable_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class Analysis:
    scenario: Scenario
    estimand: str
    design: dict
    members: tuple[dict, ...]
    included: tuple[int, ...]
    sets: tuple[Estimate | str, ...]
    summary: dict
    references: list[dict]

    @property
    def cluster_counts(self):
        """Group support from the score partitions, never inferred from pooled df."""
        counts = {
            s.cluster_counts for s in self.sets if isinstance(s, Estimate) and s.cluster_counts
        }
        return next(iter(counts)) if len(counts) == 1 else ()

    @property
    def included_keys(self):
        return tuple(dict.fromkeys(self.members[i]["unit_id"] for i in self.included))

    def denominator_keys(self, repetition=0):
        """Unique original observations in this set's denominator before weighting."""
        result = self.sets[repetition]
        if isinstance(result, str):
            raise ValueError(result)
        outside = set(result.inapplicable_keys)
        return tuple(key for key in self.included_keys if key not in outside)

    def is_applicable(self, value):
        return value is not None and _category(value) not in self.design["inapplicable_codes"]

    def is_event(self, value):
        if self.design["event"] is None:
            raise ValueError("A numeric mean has no event")
        return _category(value) in self.design["event_codes"]

    @property
    def full_frame(self):
        # IPW represents missing units through the responses. Report actual respondents too.
        if self.scenario.method == "weighted":
            return not self.scenario.unsupported and bool(self.scenario.population.values)
        return bool(self.included) and len(self.included_keys) == len(
            self.scenario.population.values
        )


def _members(frame, rows):
    if rows is None:
        return tuple(dict(frame.row(k), unit_id=k, member_id=k) for k in frame.values)
    if hasattr(rows, "itertuples"):
        rows = frame_records(rows)
    members = tuple(dict(row) for row in rows)
    if set(r["unit_id"] for r in members) != set(frame.values):
        raise ValueError(
            "Every eligible original needs representation. Declare a new frame to narrow the target"
        )
    keys = [r.get("member_id") for r in members]
    if not all(isinstance(k, str) and k.strip() for k in keys) or len(keys) != len(set(keys)):
        raise ValueError("Expand keyed observations to distinct member_id values")
    return members


def _positive(value):
    x = _finite(value, "contribution weight")
    if x <= 0:
        raise ValueError("Supply positive contribution weights for the intended population")
    return x


def _standard(values):
    weights = np.array(values, dtype=float)
    weights /= weights.max()
    if not np.all(weights > 0):
        raise ValueError("Contribution weights exceed numerical precision")
    return weights / weights.sum()


def _groups(rows, difference, strata, standard):
    levels = {}
    for i, r in enumerate(rows):
        key = r.get(strata) if strata else None
        if strata and not valid_cluster_label(key):
            raise ValueError("Missing standardization group")
        side = r.get(difference[0]) if difference else None
        if difference and _category(side) not in set(map(_category, difference[1:])):
            raise ValueError("A contrast needs exactly the two declared sides")
        levels.setdefault(key, defaultdict(list))[_category(side)].append(i)
    if not levels:
        raise ValueError("No contributing observations")
    if strata and (not standard or set(levels) != set(standard)):
        raise ValueError("Use a fixed positive standard for every stratum with support")
    mix = _standard([_positive(standard[g]) for g in levels]) if strata else [1.0]
    return levels, mix


def _quantity(y, w, rows, design):
    difference = design["difference"]
    levels, mix = _groups(rows, difference, design["strata"], design["standard"])
    estimates = []
    cells = []
    influence = np.zeros(len(y))
    for (key, sides), portion in zip(levels.items(), mix, strict=True):
        for sign, side in [(1, difference[1]), (-1, difference[2])] if difference else [(1, None)]:
            at = sides.get(_category(side), [])
            if not at:
                raise ValueError("Interpreting this difference requires both sides in each stratum")
            rel = _standard(w[at])
            value = float(rel @ y[at])
            estimates.append(sign * portion * value)
            influence[at] = sign * portion * rel * (y[at] - value)
            cells.append(
                dict(
                    stratum=key,
                    stratum_share=float(portion),
                    level=side,
                    sign=sign,
                    contributions=len(at),
                    units=len({rows[j]["unit_id"] for j in at}),
                    numerator=float(y[at].sum()),
                    denominator=len(at),
                    weighted_numerator=float(w[at] @ y[at]),
                    weighted_denominator=float(w[at].sum()),
                    estimate=value,
                )
            )
    return float(sum(estimates)), influence, cells


def _contrast_design(rows, terms, contrast):
    """Change the numerical basis, carrying the requested linear functional with it."""
    x = np.array([[1.0, *(_finite(row.get(k), k) for k in terms)] for row in rows])
    c = np.array([contrast.get(k, 0) for k in ("intercept", *terms)], float)
    # The midpoint avoids adding up many large, nearly equal coordinates.
    if terms:
        predictors = x[:, 1:]
        origin = predictors.min(axis=0) / 2 + predictors.max(axis=0) / 2
        predictors -= origin
        scale = np.max(np.abs(predictors), axis=0)
        if np.any(scale == 0):
            raise ValueError("Unidentified regression design")
        predictors /= scale
        c[1:] = (c[1:] - c[0] * origin) / scale
    if np.linalg.matrix_rank(x) != len(c):
        raise ValueError("Unidentified regression design")
    # Orthogonal coordinates for the score and variance avoid squaring
    # the condition number of the original design in the information matrix.
    q, r = np.linalg.qr(x, mode="reduced")
    return q, np.linalg.solve(r.T, c)


def _coefficient(y, w, rows, design):
    x, c = _contrast_design(rows, design["terms"], design["contrast"])
    weights = _standard(w) * len(y)
    if design["link"] == "logit":
        if _separation(x, y):
            raise ValueError("Logistic separation prevents a finite estimate")

        # Solve the score equations directly. A likelihood line search can stall
        # when two objective values round to the same number near the optimum.
        def equations(theta):
            eta = x @ theta
            residual = np.where(y == 1, -expit(-eta), expit(eta))
            info = x.T @ ((weights * expit(eta) * expit(-eta))[:, None] * x)
            return x.T @ (weights * residual), info

        opt = root(equations, np.zeros(len(c)), jac=True, options={"xtol": 1e-10})
        beta = opt.x
        gradient, info = equations(beta)
        step = np.linalg.solve(info, gradient)
        if not np.isfinite(step).all() or np.max(abs(x @ step)) > 1e-8:
            raise ValueError("Logistic fit did not converge")
        eta = x @ beta
        residual = np.where(y == 1, expit(-eta), -expit(eta))
        h = expit(eta) * expit(-eta)
    else:
        sqrt_w = np.sqrt(weights)
        beta = np.linalg.lstsq(x * sqrt_w[:, None], y * sqrt_w, rcond=None)[0]
        residual = y - x @ beta
        h = 1.0
    bread = x.T @ ((weights * h)[:, None] * x)
    score = (x @ np.linalg.solve(bread, c)) * weights * residual
    return float(c @ beta), score, []


def _separation(x, y):
    """Check for a non-decreasing direction with strict improvement in at least one row."""
    from scipy.optimize import linprog

    signed = x * (2 * y - 1)[:, None]
    result = linprog(
        np.zeros(x.shape[1]),
        A_ub=-np.vstack([signed, signed.sum(axis=0)]),
        b_ub=[*np.zeros(len(y)), -1],
        bounds=(None, None),
        method="highs",
    )
    if not result.success and result.status != 2:
        raise ValueError("Logistic separation could not be resolved")
    return result.success


def _two_way(members, indices, score, columns, totals, adjusted):
    # A repeated outcome cannot have independent copies. Either dimension
    # may keep it together. Estimated response-rate corrections are per
    # original and cannot be assigned to a varying pair by fiat.
    values = {}
    labels = []
    for row in members if adjusted else (members[i] for i in indices):
        k = row["unit_id"]
        if k not in totals:
            continue
        pair = tuple(row.get(c) for c in columns)
        if not valid_cluster_label(pair):
            return None, None, "missing_cluster", ()
        sets = values.setdefault(k, (set(), set()))
        for group, label in zip(sets, pair, strict=True):
            group.add(label)
        labels.append(pair)
    if adjusted:
        if any(len(s) != 1 for sets in values.values() for s in sets):
            return None, None, "ambiguous_response_cluster", ()
        labels = [tuple(next(iter(group)) for group in values[k]) for k in totals]
        score = list(totals.values())
    elif any(len(a) > 1 and len(b) > 1 for a, b in values.values()):
        return None, None, "unlinked_repeated_outcome", ()
    try:
        design = ClusterDesign(*zip(*labels, strict=True))
    except ValueError:
        return None, None, "missing_cluster", ()
    return (*design.variance(score), design.counts)


def _variance(scenario, members, indices, score, cluster):
    # First aggregate repeated contributions of one original. With estimated
    # response rates include the linearization term for all members of each cell.
    total = defaultdict(float)
    for i, s in zip(indices, score, strict=True):
        total[members[i]["unit_id"]] += s
    if scenario.cells:
        sums = defaultdict(float)
        sizes = defaultdict(int)
        for k, v in total.items():
            sums[scenario.cells[k]] += v
            sizes[scenario.cells[k]] += 1
        for k, g in scenario.cells.items():
            if sizes[g]:
                response = float(k in total)
                total[k] -= (response - scenario.chances[k]) * sums[g] / sizes[g]
    if isinstance(cluster, tuple):
        return _two_way(members, indices, score, cluster, total, bool(scenario.cells))
    if cluster is not None:
        labels = {}
        for row in members:
            k = row["unit_id"]
            if k not in total:
                continue
            label = row.get(cluster)
            if not valid_cluster_label(label) or labels.setdefault(k, label) != label:
                return None, None, "missing_or_crossed_cluster", ()
        scores = defaultdict(float)
        for k, value in total.items():
            scores[labels[k]] += value
    else:
        scores = total
    n = len(scores)
    counts = (n,) if cluster is not None else ()
    if n < 2:
        return None, None, "insufficient_groups", counts
    # Summing within saturated cells can leave only roundoff. Compare to the
    # unaggregated score scale, so a change of measurement units is immaterial.
    if sum(map(abs, scores.values())) <= 32 * np.finfo(float).eps * np.abs(score).sum():
        return None, n - 1, "invalid_sampling_variance", counts
    u = float(n / (n - 1) * sum(v * v for v in scores.values()))
    if not isfinite(u) or u <= 0:
        return None, n - 1, "invalid_sampling_variance", counts
    return u, n - 1, None, counts


def _summary(fits, estimand, mass):
    failed = sum(isinstance(fit, str) for fit in fits)
    out = dict(
        estimate=None,
        interval=None,
        interval_mass=mass,
        failed=failed,
        repetitions=len(fits),
        within_variance=None,
        between_variance=None,
    )
    if failed or not fits:
        return dict(out, status="failed" if failed else "unavailable")
    q = [r.point for r in fits]
    out.update(estimate=mean(q), between_variance=variance(q) if len(q) > 1 else None)
    if any(r.variance is None or r.problem for r in fits):
        return dict(out, status="point_only")
    u = [r.variance for r in fits]
    degrees = [r.df if r.df is not None else float("inf") for r in fits]
    if len(q) == 1:
        d = degrees[0]
        margin = float(t.ppf((1 + mass) / 2, d)) * u[0] ** 0.5
        return dict(
            out,
            within_variance=u[0],
            total_variance=u[0],
            interval=[q[0] - margin, q[0] + margin],
            interval_kind="single_t",
            degrees_of_freedom=None if d == float("inf") else d,
            status="estimated",
        )
    pooled = pool_scalar_estimates(q, u, estimand=estimand, complete_df=min(degrees), mass=mass)
    return {
        **out,
        **pooled,
        "mcse_point": (pooled["between_variance"] / len(fits)) ** 0.5,
        "status": "estimated",
        "complete_df_varies": len(set(degrees)) > 1,
    }


def analyze(
    scenario: Scenario,
    *,
    estimand: str,
    event=None,
    inapplicable=(),
    difference=None,
    strata=None,
    standard=None,
    terms=(),
    contrast=None,
    link="identity",
    exponentiate=False,
    members=None,
    weight=None,
    cluster=None,
    allow_partial=False,
    mass=0.95,
    fit=None,
):
    """Analyze repeated completions on a common scale, then transform the pooled contrast.

    difference=(column,positive,reference). standard fixes the stratum masses.
    cluster is an independent grouping column or two crossed columns (a, b).
    contrast maps numeric terms to coefficient multipliers. fit(rows) receives
    analysis_value and analysis_weight and returns Estimate for the entire set.
    """
    frame = scenario.population
    if isinstance(cluster, (list, tuple)):
        cluster = tuple(cluster)
        if (
            len(cluster) != 2
            or not all(isinstance(c, str) and c.strip() for c in cluster)
            or cluster[0] == cluster[1]
        ):
            raise ValueError("Use two distinct columns for crossed clusters")
    if not estimand.strip() or not 0 < mass < 1:
        raise ValueError("Name the estimand and choose an interval mass strictly between 0 and 1")
    events, excluded = set(), set()
    if frame.levels:
        if event is None:
            raise ValueError("Choose an original event code for a discrete target")
        codes = event if isinstance(event, (list, tuple)) else [event]
        events, excluded = frame.event_partition(codes, inapplicable)
        ordered = [v for v in frame.levels if _category(v) in events]
        event = ordered[0] if len(ordered) == 1 else ordered
        inapplicable = [v for v in frame.levels if _category(v) in excluded]
    if not frame.levels and (event is not None or inapplicable or link == "logit"):
        raise ValueError("Numeric outcomes use their observed scale")
    if difference and (
        len(difference) != 3 or _category(difference[1]) == _category(difference[2])
    ):
        raise ValueError("Supply the grouping column and two distinct levels")
    if (strata is None) != (standard is None):
        raise ValueError("Name the stratum field and its fixed standard together")
    if terms or contrast:
        if (
            not contrast
            or "intercept" in terms
            or len(set(terms)) != len(terms)
            or set(contrast) - {"intercept", *terms}
            or not any(contrast.values())
            or link not in ("logit", "identity")
            or difference
            or strata
        ):
            raise ValueError("Specify an identified regression contrast on one analysis scale")
    elif link != "identity":
        raise ValueError("State the regression contrast for a nonidentity link")
    if fit and (difference or strata or cluster or terms or contrast or scenario.cells):
        raise ValueError("A custom fit must specify its own contrast, groups and sampling variance")
    if exponentiate and not fit and link != "logit":
        raise ValueError("Exponentiate only a declared log-scale quantity")
    all_rows = _members(frame, members)
    selected = set(frame.observed) | set(scenario.completed_keys)
    if scenario.method == "weighted":
        selected &= scenario.chances.keys()
    indices = tuple(i for i, row in enumerate(all_rows) if row["unit_id"] in selected)
    rows = [all_rows[i] for i in indices]
    design = dict(
        event=event,
        event_codes=tuple(_category(v) for v in frame.levels if _category(v) in events),
        inapplicable=tuple(inapplicable),
        inapplicable_codes=tuple(_category(v) for v in inapplicable),
        difference=difference,
        strata=strata,
        standard=standard,
        terms=tuple(terms),
        contrast=contrast,
        link=link,
        exponentiate=exponentiate,
        weight=weight,
        cluster=cluster,
        allow_partial=allow_partial,
        custom=bool(fit),
    )
    refs = list(scenario.references)
    if not fit:
        refs.append("cluster-variance")
        if isinstance(cluster, tuple):
            refs.append("multiway-clustering")
        if contrast:
            refs.append("glm-link")
    w = np.array(
        [
            (_positive(r.get(weight)) if weight else 1.0) / scenario.chances.get(r["unit_id"], 1.0)
            for r in rows
        ]
    )
    sets = []
    incomplete = scenario.unsupported and not allow_partial
    if indices and not incomplete:
        for i in range(len(scenario.repetitions) or 1):
            try:
                values = scenario.original_values(i)
                outside = (
                    tuple(
                        k for k, v in values.items() if k in selected and _category(v) in excluded
                    )
                    if excluded
                    else ()
                )
                omitted = set(outside)
                at = [j for j, r in enumerate(rows) if r["unit_id"] not in omitted]
                if not at:
                    raise ValueError("No applicable observations in this completed data set")
                contributing = [rows[j] for j in at]
                y = np.array(
                    [
                        values[r["unit_id"]]
                        if event is None
                        else float(_category(values[r["unit_id"]]) in events)
                        for r in contributing
                    ],
                    dtype=float,
                )
                weights = w[at]
                if fit:
                    data = [
                        dict(
                            r,
                            analysis_value=float(y[j]),
                            analysis_weight=float(weights[j]),
                            completed_target=values[r["unit_id"]],
                        )
                        for j, r in enumerate(contributing)
                    ]
                    result = fit(data)
                    if not isinstance(result, Estimate):
                        raise TypeError("A custom fit must return Estimate")
                else:
                    point, score, counts = (_coefficient if contrast else _quantity)(
                        y, weights, contributing, design
                    )
                    # Keep all respondents for the sampling design and for estimating
                    # response rates. Inapplicable units have zero direct influence on
                    # the domain ratio. They are not missing responses or non-events.
                    full_score = np.zeros(len(rows))
                    full_score[at] = score
                    u, df, problem, groups = _variance(
                        scenario, all_rows, indices, full_score, cluster
                    )
                    result = Estimate(point, u, df, counts, problem, groups)
                if outside:
                    result = replace(result, inapplicable_keys=outside)
                if not isfinite(result.point):
                    raise ValueError("Nonfinite estimate")
                if result.variance is not None and (
                    not isfinite(result.variance) or result.variance <= 0
                ):
                    result = replace(result, variance=None, problem="invalid_sampling_variance")
                if result.df is not None and (not isfinite(result.df) or result.df <= 0):
                    result = replace(result, df=None, problem="invalid_degrees_of_freedom")
                sets.append(result)
            except (ValueError, ArithmeticError, RuntimeError, np.linalg.LinAlgError) as exc:
                sets.append(str(exc) or type(exc).__name__)
    summary = _summary(sets, estimand, mass)
    summary["restricted_support"] = bool(scenario.unsupported and allow_partial)
    if incomplete:
        summary["status"] = "unsupported"
    if len(sets) > 1 and summary["interval"] is not None:
        refs += ["rubin-pooling", "finite-mi-df"]
    if exponentiate and summary["estimate"] is not None:
        summary["transformed_estimate"] = exp(summary["estimate"])
        summary["transformed_interval"] = (
            [exp(x) for x in summary["interval"]] if summary["interval"] else None
        )
    return Analysis(
        scenario,
        estimand,
        design,
        all_rows,
        indices,
        tuple(sets),
        summary,
        method_references(*refs),
    )


def attainable(analysis: Analysis, *, assumptions, limits=None):
    """Bounds over the eligible frame using the declared, fixed target contributions.

    Inverse response factors and imputed values are deliberately not part of the target.
    For a discrete outcome a missing record may contribute either zero or one.
    For a numeric mean the caller supplies scientifically justified value limits.
    """
    from fractions import Fraction

    from .identification import Interval, linear_bounds

    design = analysis.design
    if design["inapplicable"]:
        raise ValueError(
            "Use Population.event_bounds with explicit applicability for varying denominators"
        )
    if design["custom"] or design["contrast"]:
        raise ValueError("Specify a separate bound for regression or custom estimands")
    event = design["event"]
    if event is None and limits is None:
        raise ValueError("State the admissible outcome interval for a numeric target")
    if event is not None and limits is not None:
        raise ValueError("The range of an event indicator is fixed")
    frame = analysis.scenario.population
    rows = analysis.members
    difference = design["difference"]
    levels, _ = _groups(rows, difference, design["strata"], design["standard"])
    masses = {
        key: Fraction(design["standard"][key]) if design["strata"] else Fraction(1)
        for key in levels
    }
    coefficients = defaultdict(Fraction)
    for key, sides in levels.items():
        for sign, level in [(1, difference[1]), (-1, difference[2])] if difference else [(1, None)]:
            side = sides.get(_category(level), [])
            if not side:
                raise ValueError("Both sides of a difference must be represented")
            weights = [
                Fraction(_positive(rows[i].get(design["weight"])))
                if design["weight"]
                else Fraction(1)
                for i in side
            ]
            factor = sign * masses[key] / sum(masses.values()) / sum(weights)
            for i, w in zip(side, weights, strict=True):
                coefficients[rows[i]["unit_id"]] += factor * w
    constant = Fraction()
    terms = []
    for k, c in coefficients.items():
        value = frame.values[k]
        if value is None:
            lo, hi = limits if event is None else (0, 1)
            terms.append(
                (Interval(k, lo, hi, (frame.positions[k],), str(frame.row(k).get("label") or k)), c)
            )
        elif event is not None:
            constant += c * int(analysis.is_event(value))
        else:
            constant += c * Fraction(value)
    return linear_bounds(
        terms, target=analysis.estimand, assumptions=assumptions, constant=constant
    )
