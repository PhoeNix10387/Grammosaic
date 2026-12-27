"""Evaluate estimates and intervals against known truths in independent replications."""

from collections import Counter
from math import isfinite, sqrt
from statistics import mean, stdev

from .completion import typed_identity
from .method_references import method_references


def _average(xs):
    return {
        "n": len(xs),
        "mean": mean(xs) if xs else None,
        "mcse": stdev(xs) / sqrt(len(xs)) if len(xs) > 1 else None,
    }


def calibration(replications, *, estimand, mass=0.95):
    """Evaluate one procedure and mechanism at a time on a common scale.

    Each pair is (known truth, analysis.summary). Record failures, including
    comparisons that could only address a different population, explicitly.
    """
    if not estimand.strip() or not 0 < mass < 1:
        raise ValueError("Specify the evaluation target and nominal coverage")
    errors, covered, width, reported = [], [], [], []
    interval_errors = []
    partial = 0
    outcomes = Counter()
    procedure = None
    compatible = True
    for truth, summary in replications:
        if not isfinite(truth):
            raise ValueError("Each replication needs a known truth")
        outcomes[summary["status"]] += 1
        source = summary.get("procedure")
        if isinstance(source, dict) and "settings" in source:
            if procedure is None:
                procedure = source
            compatible &= (
                typed_identity(source) == typed_identity(procedure)
                and source.get("estimand") == estimand
                and source.get("mass") == mass
            )
        elif summary.get("estimate") is not None:
            compatible = False
        # A restricted support estimate answers a different question. Keep the
        # attempt in the denominator, never score it against the full truth.
        if summary.get("restricted_support"):
            partial += 1
            continue
        point = summary.get("estimate")
        interval = summary.get("interval")
        if point is None:
            if interval is not None:
                raise ValueError("An interval must accompany its estimate")
            continue
        if not isfinite(point):
            raise ValueError("Mark nonfinite runs as failures")
        errors.append(float(point - truth))
        if interval is not None:
            lo, hi = interval
            if not isfinite(lo) or not isfinite(hi) or lo > hi or summary["interval_mass"] != mass:
                raise ValueError("Use finite ordered intervals at the declared mass")
            covered.append(int(lo <= truth <= hi))
            width.append(float(hi - lo))
            interval_errors.append(errors[-1])
        if (v := summary.get("total_variance")) is not None:
            if not isfinite(v) or v < 0:
                raise ValueError("Invalid estimated variance")
            reported.append(float(v))
    n = sum(outcomes.values())
    if not n:
        raise ValueError("Include all planned replications, with a status even on failure")
    return dict(
        estimand=estimand,
        nominal=mass,
        **({"procedure": procedure} if compatible and procedure is not None else {}),
        attempts=n,
        outcomes=dict(outcomes),
        restricted_support=partial,
        without_estimate=n - len(errors),
        without_interval=n - len(covered),
        bias=_average(errors),
        rmse=sqrt(mean(d * d for d in errors)) if errors else None,
        empirical_error_sd=stdev(errors) if len(errors) > 1 else None,
        mean_estimated_variance=_average(reported),
        intervals_covering=sum(covered),
        coverage=_average(covered),
        # A procedure can have excellent conditional coverage by often declining
        # to report intervals. The second fraction includes every planned attempt.
        interval_availability=_average([1] * len(covered) + [0] * (n - len(covered))),
        delivered_and_covered=_average(covered + [0] * (n - len(covered))),
        bias_when_interval_reported=_average(interval_errors),
        width=_average(width),
        method_references=method_references("simulation-performance"),
    )


def paired_calibration(replications, *, estimand, mass=0.95):
    """Compare on matched simulation replicates, never on two success-only means.

    Supply (truth, baseline_summary, candidate_summary) triples on the analysis
    scale. Negative changes in absolute error favor the candidate. A change in
    coverage alone has no preferred direction without the nominal level.
    """
    pairs = list(replications)
    baseline = calibration(((t, a) for t, a, _ in pairs), estimand=estimand, mass=mass)
    candidate = calibration(((t, b) for t, _, b in pairs), estimand=estimand, mass=mass)
    errors, covers, widths = [], [], []
    for truth, a, b in pairs:
        if any(x.get("restricted_support") or x.get("estimate") is None for x in (a, b)):
            continue
        errors.append(abs(b["estimate"] - truth) - abs(a["estimate"] - truth))
        if a.get("interval") is None or b.get("interval") is None:
            continue
        (lo, hi), (low, high) = a["interval"], b["interval"]
        covers.append(int(low <= truth <= high) - int(lo <= truth <= hi))
        widths.append((high - low) - (hi - lo))
    return dict(
        baseline=baseline,
        candidate=candidate,
        absolute_error_change=_average(errors),
        coverage_change=_average(covers),
        width_change=_average(widths),
    )
