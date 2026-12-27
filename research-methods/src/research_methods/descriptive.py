"""Weighted empirical distributions on explicitly supplied observations."""

from collections import defaultdict
from math import fsum, isclose, isfinite, sqrt

from .centering import fit_center
from .measurement_values import _check_key_collisions, _identifier


def inverse_empirical_quantile(values, p):
    """First observed value reaching p, with explicit caller-owned record weights."""
    if not 0 <= p <= 1:
        raise ValueError("Quantile probability must be between zero and one")
    values = list(values)
    if any(not isfinite(w) or w < 0 for _, w in values):
        raise ValueError("Quantile weights must be finite and nonnegative")
    values = sorted((v, w) for v, w in values if w > 0)
    if not values:
        return None
    if p == 1:
        return values[-1][0]
    scale = max(weight for _, weight in values)
    cutoff = p * fsum(weight / scale for _, weight in values)
    # A large family split into many small equal shares must still reach
    # its exact boundary. Compensate the prefix, not just the total.
    running = correction = 0.0
    for value, weight in values:
        addend = weight / scale - correction
        updated = running + addend
        correction = (updated - running) - addend
        running = updated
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
    weight = fsum(w for _, w in rows)
    result = dict(
        kind=kind, valid_units=len(rows), weight=weight, numeric=None, histogram=[], categories=[]
    )
    if kind == "continuous":
        values = sorted((float(v), w) for v, w in rows if w > 0)

        def quantile(p):
            return inverse_empirical_quantile(values, p)

        fitted = fit_center(*zip(*values, strict=True)) if values else None
        if values:
            low, high = values[0][0], values[-1][0]
            count = min(10, max(1, int(sqrt(len(values))))) if low < high else 1
            width = (high - low) / count if low < high else 0
            bins = [
                dict(lower=low + i * width, upper=low + (i + 1) * width, weight=0.0)
                for i in range(count)
            ]
            by_bin = [[] for _ in bins]
            for value, w in values:
                index = min(count - 1, int((value - low) / width)) if width else 0
                by_bin[index].append(w)
            for entry, masses in zip(bins, by_bin, strict=True):
                entry["weight"] = fsum(masses)
            result["histogram"] = bins
        result["numeric"] = dict(
            minimum=values[0][0] if values else None,
            maximum=values[-1][0] if values else None,
            q25=quantile(0.25),
            median=quantile(0.5),
            q75=quantile(0.75),
            mean=fitted.mean if fitted else None,
            standard_deviation=fitted.sd if fitted else None,
        )
    else:
        by_value = defaultdict(list)
        for value, w in rows:
            by_value[_identifier(value)].append(w)
        counts = {code: fsum(masses) for code, masses in by_value.items()}
        labels = {_identifier(k): str(v) for k, v in (category_labels or {}).items()}
        declared_order = (
            list(map(_identifier, category_order)) if category_order is not None else []
        )
        ranks = set(declared_order)
        ranked = len(ranks) == len(declared_order) and all(
            code in ranks for code, mass in counts.items() if mass > 0
        )
        display_order = declared_order or list(map(_identifier, display_order))
        order = list(
            dict.fromkeys([code for code in display_order if code in counts] + sorted(counts))
        )
        cumulative = 0
        categories = []
        for code in order:
            cumulative += counts[code]
            categories.append(
                dict(
                    code=code[1],
                    label=labels.get(code, str(code[1])),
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


class WeightedContingency:
    """A cross-tabulation indexed by positions in the supplied sequence of triples."""

    def __init__(self, rows):
        weights = []
        cells, by_row, by_column = defaultdict(list), defaultdict(list), defaultdict(list)
        for i, (x, y, w) in enumerate(rows):
            if not isfinite(w) or w < 0:
                raise ValueError("Contingency weights must be finite and nonnegative")
            x, y = _identifier(x), _identifier(y)
            weights.append(w)
            cells[x, y].append(i)
            by_row[x].append(i)
            by_column[y].append(i)
        self._positions = {key: tuple(v) for key, v in cells.items()}
        self._rows = {key: tuple(v) for key, v in by_row.items()}
        self._columns = {key: tuple(v) for key, v in by_column.items()}
        self._weights = {k: fsum(weights[i] for i in v) for k, v in cells.items()}
        _check_key_collisions((k[1] for k in by_row), "Row totals")
        _check_key_collisions((k[1] for k in by_column), "Column totals")
        self.row_totals = {k[1]: fsum(weights[i] for i in v) for k, v in by_row.items()}
        self.column_totals = {k[1]: fsum(weights[i] for i in v) for k, v in by_column.items()}
        self.total = fsum(weights)
        self._size = len(weights)

    def indices(self, *, row=None, column=None):
        """Omit either condition for a margin, or both for the full denominator."""
        if row is None and column is None:
            return range(self._size)
        if row is None:
            return self._columns.get(_identifier(column), ())
        if column is None:
            return self._rows.get(_identifier(row), ())
        return self._positions.get((_identifier(row), _identifier(column)), ())

    def cell(self, row, column):
        """Read a single cell without constructing the Cartesian product."""
        x, y = _identifier(row), _identifier(column)
        numerator = self._weights.get((x, y), 0.0)
        r = self.row_totals[x[1]] if x in self._rows else None
        c = self.column_totals[y[1]] if y in self._columns else None
        return dict(
            row=x[1],
            column=y[1],
            weight=numerator,
            joint_proportion=numerator / self.total if self.total else None,
            row_proportion=numerator / r if r else None,
            column_proportion=numerator / c if c else None,
        )

    def table(self, row_order=(), column_order=()):
        # Presentation order cannot remove a cell from the denominator.
        rows = dict.fromkeys([*map(_identifier, row_order), *self._rows])
        columns = dict.fromkeys([*map(_identifier, column_order), *self._columns])
        return [self.cell(x[1], y[1]) for x in rows for y in columns]


def weighted_contingency(rows, row_order, column_order):
    """Return ordered cells for explicit (row code, column code, weight) records."""
    return WeightedContingency(rows).table(row_order, column_order)
