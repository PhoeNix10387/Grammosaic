"""Weighted empirical distributions on explicitly supplied observations."""

from collections import defaultdict
from math import isclose, isfinite, sqrt


def inverse_empirical_quantile(values, p):
    """First observed value reaching p, with explicit caller-owned record weights."""
    values = list(values)
    if any(not isfinite(w) or w < 0 for _, w in values):
        raise ValueError("Quantile weights must be finite and nonnegative")
    values = sorted((v, w) for v, w in values if w > 0)
    if not values:
        return None
    if p == 1:
        return values[-1][0]
    scale = max(weight for _, weight in values)
    values = [(value, weight / scale) for value, weight in values]
    cutoff = p * sum(weight for _, weight in values)
    running = 0.0
    for value, weight in values:
        running += weight
        if running >= cutoff or isclose(running, cutoff, rel_tol=1e-15):
            return value
    return None


def weighted_distribution(
    kind, rows, *, category_labels=None, display_order=(), category_order=None
):
    """Describe explicit (value, weight) rows without selecting or interpreting records.

    Category order is scientific evidence for ordinal cumulative proportions;
    display_order alone only controls presentation. Weights are caller-owned.
    """
    if kind not in {"continuous", "ordinal", "nominal"}:
        raise ValueError("Unknown distribution kind")
    rows = list(rows)
    if any(not isfinite(w) or w < 0 for _, w in rows):
        raise ValueError("Distribution weights must be finite and nonnegative")
    if kind == "continuous" and any(not isfinite(float(v)) for v, _ in rows):
        raise ValueError("Continuous distribution values must be finite")
    weight = sum(w for _, w in rows)
    result = dict(
        kind=kind, valid_units=len(rows), weight=weight, numeric=None, histogram=[], categories=[]
    )
    if kind == "continuous":
        values = sorted((float(v), w) for v, w in rows if w > 0)

        def quantile(p):
            return inverse_empirical_quantile(values, p)

        mean = sum(v * w for v, w in values) / weight if weight else None
        if values:
            low, high = values[0][0], values[-1][0]
            count = min(10, max(1, int(sqrt(len(values))))) if low < high else 1
            width = (high - low) / count if low < high else 0
            bins = [
                dict(lower=low + i * width, upper=low + (i + 1) * width, weight=0.0)
                for i in range(count)
            ]
            for value, w in values:
                index = min(count - 1, int((value - low) / width)) if width else 0
                bins[index]["weight"] += w
            result["histogram"] = bins
        result["numeric"] = dict(
            minimum=values[0][0] if values else None,
            maximum=values[-1][0] if values else None,
            q25=quantile(0.25),
            median=quantile(0.5),
            q75=quantile(0.75),
            mean=mean,
            standard_deviation=sqrt(sum(w * (v - mean) ** 2 for v, w in values) / weight)
            if weight
            else None,
        )
    else:
        counts = defaultdict(float)
        for value, w in rows:
            counts[str(value)] += w
        labels = {str(k): str(v) for k, v in (category_labels or {}).items()}
        declared_order = list(map(str, category_order)) if category_order is not None else []
        ranks = set(declared_order)
        ranked = len(ranks) == len(declared_order) and all(
            code in ranks for code, mass in counts.items() if mass > 0
        )
        display_order = declared_order or [str(code) for code in display_order]
        order = list(
            dict.fromkeys([code for code in display_order if code in counts] + sorted(counts))
        )
        cumulative = 0
        categories = []
        for code in order:
            cumulative += counts[code]
            categories.append(
                dict(
                    code=code,
                    label=labels.get(code, code),
                    weight=counts[code],
                    proportion=counts[code] / weight if weight else None,
                    cumulative_proportion=cumulative / weight
                    # Source row order is a display order, not scientific ordinal evidence.
                    if kind == "ordinal" and weight and ranked and code in ranks
                    else None,
                )
            )
        result["categories"] = categories
    return result


def weighted_contingency(rows, row_order, column_order):
    """Return ordered cells for explicit (row code, column code, weight) records."""
    cells, row_weights, column_weights = defaultdict(float), defaultdict(float), defaultdict(float)
    total_weight = 0
    for x, y, w in rows:
        if not isfinite(w) or w < 0:
            raise ValueError("Contingency weights must be finite and nonnegative")
        x, y = str(x), str(y)
        cells[x, y] += w
        row_weights[x] += w
        column_weights[y] += w
        total_weight += w
    # Ordering the axes cannot remove a cell whose weight is in the denominator.
    row_codes = dict.fromkeys([*map(str, row_order), *row_weights])
    column_codes = dict.fromkeys([*map(str, column_order), *column_weights])
    return [
        dict(
            row=x,
            column=y,
            weight=cells[x, y],
            joint_proportion=cells[x, y] / total_weight if total_weight else None,
            row_proportion=cells[x, y] / row_weights[x] if row_weights[x] else None,
            column_proportion=cells[x, y] / column_weights[y] if column_weights[y] else None,
        )
        for x in row_codes
        for y in column_codes
    ]
