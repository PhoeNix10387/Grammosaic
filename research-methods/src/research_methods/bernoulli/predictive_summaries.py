"""Fixed-design statistics from saved shared-language responses; never sample or fit."""

from itertools import combinations
from math import fsum

import numpy as np

from .predictive_types import PredictiveCheck


def weighted_bins(values, weights, *, separate_zero=False):
    """At most five bins, including a distinct zero bin; equal values never split."""
    values, weights = np.asarray(values, float), np.asarray(weights, float)
    if (
        not len(values)
        or not np.isfinite(values).all()
        or not np.isfinite(weights).all()
        or np.any(weights <= 0)
    ):
        raise ValueError("Finite values and positive bin weights required")
    active = values > 0 if separate_zero else np.ones(len(values), bool)
    cuts = []
    if active.any():
        unique, inverse = np.unique(values[active], return_inverse=True)
        mass = np.bincount(inverse, weights=weights[active])
        cuts = sorted(
            set(
                float(
                    unique[min(np.searchsorted(np.cumsum(mass), q * mass.sum()), len(unique) - 1)]
                )
                for q in (
                    [0.25, 0.5, 0.75]
                    if separate_zero and np.any(values == 0)
                    else [0.2, 0.4, 0.6, 0.8]
                )
            )
        )
        cuts = [v for v in cuts if v < unique[-1]]
    bins = []
    if separate_zero and np.any(values == 0):
        bins.append(np.flatnonzero(values == 0))
    if active.any():
        labels = np.searchsorted(cuts, values, side="left")
        bins.extend(np.flatnonzero(active & (labels == i)) for i in range(len(cuts) + 1))
    return [indices for indices in bins if len(indices)]


def derive_checks(
    review,
    *,
    continuous_terms=None,
    phylogeny_basis=None,
    nominal_labels=None,
    stop_requested=lambda: False,
):
    from .predictive import predictive_distribution

    checks = []
    nominal_labels = nominal_labels or {}

    def add(
        kind,
        suffix,
        label,
        unit,
        draws=None,
        observed=None,
        support=None,
        variable=None,
        reason=None,
        definition="",
    ):
        support = dict(support or {})
        statistic = (
            predictive_distribution(np.asarray(draws), observed) if draws is not None else None
        )
        if statistic is not None:
            support["observed_minus_median"] = observed - statistic.median
        checks.append(
            PredictiveCheck(
                check_id=f"{kind}:{suffix}",
                kind=kind,
                status="unavailable" if reason else "available",
                label=label,
                unit=unit,
                statistic=statistic,
                support=support,
                variable_id=variable,
                unavailable_reason=reason,
                definition=definition,
            )
        )

    if review.replicated_language_y is None:
        return ()
    rows = review.contributions
    keys = review.language_object_keys
    index = {k: i for i, k in enumerate(keys)}
    rep = np.asarray(review.replicated_language_y)
    first = [language.contribution_indices[0] for language in review.language_probabilities]
    y = np.asarray([rows[i]["y"] for i in first], dtype=float)
    weights = np.asarray([r["weight"] for r in rows], dtype=float)
    cols = np.array([index[r["language_object_key"]] for r in rows])
    for variable in review.nominal_terms:
        groups = [
            g for g in review.groups if g.dimension == "nominal_x" and g.variable_id == variable
        ]
        for (ai, a), (bi, b) in combinations(enumerate(groups), 2):
            label_a = nominal_labels.get(variable, {}).get(str(a.value), str(a.value))
            label_b = nominal_labels.get(variable, {}).get(str(b.value), str(b.value))
            add(
                "category_contrast",
                f"{variable}:{ai}:{bi}",
                f"{label_a} − {label_b}",
                "rate_difference",
                np.array(a.event_fraction.draws) - b.event_fraction.draws,
                a.event_fraction.observed - b.event_fraction.observed,
                dict(
                    category_a=a.value,
                    category_b=b.value,
                    category_a_label=label_a,
                    category_b_label=label_b,
                    category_a_index=ai,
                    category_b_index=bi,
                    denominator_a=a.denominator,
                    denominator_b=b.denominator,
                    language_count=len(set(a.language_object_keys + b.language_object_keys)),
                ),
                variable,
                definition="Weighted category rate A minus B in each shared replication.",
            )
    for variable, term in (continuous_terms or {}).items():
        values = np.asarray(term["values"], float)
        if values.shape != weights.shape or not np.isfinite(values).all():
            raise ValueError("Continuous values must align with frozen contributions")
        for bi, indices in enumerate(weighted_bins(values, weights)):
            mass = weights[indices]
            denominator = float(mass.sum())
            add(
                "continuous_bin",
                f"{variable}:{bi}",
                f"{variable}: {values[indices].min():g}–{values[indices].max():g}",
                "event_fraction",
                (rep[:, cols[indices]] * mass).sum(axis=1) / denominator,
                float((y[cols[indices]] * mass).sum() / denominator),
                dict(
                    lower=float(values[indices].min()),
                    upper=float(values[indices].max()),
                    transform=term.get("transform", "identity"),
                    denominator=denominator,
                    language_count=len(set(cols[indices])),
                    contribution_count=len(indices),
                    unit=term.get("unit"),
                ),
                variable,
                definition="Fixed weighted X bin; social contributions share language Y.",
            )
    for dimension in ("family", "society_area"):
        groups = [g for g in review.groups if g.dimension == dimension and g.value is not None]
        support = dict(
            group_count=len(groups),
            single_language_group_count=sum(len(g.language_object_keys) == 1 for g in groups),
            area_source="frozen society Area" if dimension == "society_area" else None,
            area_sources=(
                {
                    "assignment_methods": sorted(
                        {
                            r["society_area"]["method"]
                            for r in rows
                            if (r.get("society_area") or {}).get("method")
                        }
                    ),
                    "area_sources": sorted(
                        {
                            e["source"]
                            for r in rows
                            for e in (r.get("society_area") or {}).get("evidence_chain", [])
                            if e.get("source") and "/Area" in e.get("fields", [])
                        }
                    ),
                    "coordinate_sources": sorted(
                        {
                            e["source"]
                            for r in rows
                            for e in (r.get("society_area") or {}).get("evidence_chain", [])
                            if e.get("source")
                            and any(f in {"/Latitude", "/Longitude"} for f in e.get("fields", []))
                        }
                    ),
                }
                if dimension == "society_area"
                else {}
            ),
        )
        if len(groups) < 2:
            add(
                "group_dispersion",
                dimension,
                dimension,
                "weighted_rate_variance",
                support=support,
                reason="Fewer than two known groups",
                definition="Denominator-weighted variance of group rates.",
            )
            continue
        mass = np.array([g.denominator for g in groups])
        rates = np.array([g.event_fraction.draws for g in groups])
        observed = np.array([g.event_fraction.observed for g in groups])
        statistic = ((rates - np.average(rates, axis=0, weights=mass)) ** 2 * mass[:, None]).sum(
            axis=0
        ) / mass.sum()
        support.update(
            denominator=float(mass.sum()),
            single_language_group_fraction=support["single_language_group_count"] / len(groups),
        )
        add(
            "group_dispersion",
            dimension,
            dimension,
            "weighted_rate_variance",
            statistic,
            float(np.average((observed - np.average(observed, weights=mass)) ** 2, weights=mass)),
            support,
            definition=(
                "Denominator-weighted variance of observed-design group rates, "
                "including singleton groups; not explained variance."
            ),
        )

    # Aggregate pair contributions into fixed bins. Chunked draw calculation avoids S×N×N arrays.
    def curve(kind, distances, masses, left, right, support, definition):
        if not distances:
            add(
                kind,
                "unavailable",
                kind,
                "disagreement_fraction",
                support=support,
                reason="No eligible distinct-language pairs in frozen inputs",
                definition=definition,
            )
            return
        distances = np.array(distances)
        masses = np.array(masses)
        left = np.array(left)
        right = np.array(right)
        for bi, indices in enumerate(weighted_bins(distances, masses, separate_zero=True)):
            if stop_requested():
                raise InterruptedError("Predictive summary derivation stopped")
            den = float(masses[indices].sum())
            result = np.zeros(len(rep))
            obs = 0.0
            for start in range(0, len(indices), 4096):
                if stop_requested():
                    raise InterruptedError("Predictive summary derivation stopped")
                chunk = indices[start : start + 4096]
                w = masses[chunk]
                result += ((rep[:, left[chunk]] != rep[:, right[chunk]]) * w).sum(axis=1)
                obs += float(((y[left[chunk]] != y[right[chunk]]) * w).sum())
            pairs = set(zip(left[indices].tolist(), right[indices].tolist(), strict=True))
            add(
                kind,
                str(bi),
                f"{kind}: {distances[indices].min():g}–{distances[indices].max():g}",
                "disagreement_fraction",
                result / den,
                obs / den,
                dict(
                    support,
                    lower=float(distances[indices].min()),
                    upper=float(distances[indices].max()),
                    pair_count=len(pairs),
                    pair_weight_sum=den,
                    language_count=len(set(left[indices]) | set(right[indices])),
                ),
                definition=definition,
            )

    distances = []
    masses = []
    left = []
    right = []
    eligible = []
    borrowed = set()
    grafted = set()
    if phylogeny_basis is not None:
        from scipy.sparse import csr_matrix, issparse

        sparse = issparse(phylogeny_basis)
        basis = (csr_matrix if sparse else np.asarray)(phylogeny_basis, dtype=float)
        if (
            basis.ndim != 2
            or basis.shape[0] != len(rows)
            or not basis.shape[1]
            or not np.isfinite(basis.data if sparse else basis).all()
        ):
            raise ValueError("Finite frozen phylogenetic basis must align with contributions")
        differing = basis != basis[np.asarray(first)[cols]]
        if differing.nonzero()[0].size:
            raise ValueError("A language must share one frozen phylogenetic basis row")
        for li, (k, ri) in enumerate(zip(keys, first, strict=True)):
            reference = rows[ri].get("phylogeny_reference_id") or ""
            phylogeny = rows[ri].get("language_phylogeny") or {}
            kind = rows[ri].get("phylogeny_reference_kind") or phylogeny.get("kind")
            if kind in {"exact_leaf", "grafted_leaf", "parent_language_reference"} or (
                kind is None and reference.startswith("edge:")
            ):
                eligible.append((li, ri))
                if kind == "grafted_leaf":
                    grafted.add(k)
                if (
                    phylogeny.get("match_kind") == "parent_language_reference"
                    or kind == "parent_language_reference"
                    or (
                        kind is None
                        and rows[ri].get("donor_glottocode")
                        and rows[ri].get("language_glottocode") != rows[ri].get("donor_glottocode")
                    )
                ):
                    borrowed.add(k)
        for pair_index, ((li, ri), (lj, rj)) in enumerate(combinations(eligible, 2)):
            if pair_index % 4096 == 0 and stop_requested():
                raise InterruptedError("Predictive summary derivation stopped")
            delta = basis[ri] - basis[rj]
            distances.append(float(delta.multiply(delta).sum() if sparse else delta @ delta))
            masses.append(1.0)
            left.append(li)
            right.append(lj)
    curve(
        "phylogenetic_disagreement",
        distances,
        masses,
        left,
        right,
        dict(
            distance_unit="squared normalized BM model phylogenetic distance",
            eligible_language_count=len(eligible),
            excluded_language_count=len(keys) - len(eligible),
            borrowed_language_count=len(borrowed),
            grafted_language_count=len(grafted),
            missing_pair_weight=len(keys) * (len(keys) - 1) / 2 - len(distances),
        ),
        (
            "Squared distance from frozen normalized BM basis; "
            "independent group substitutes excluded; zero/shared references kept together."
        ),
    )
    distances = []
    masses = []
    left = []
    right = []
    missing_weights = []

    def coordinate(row):
        point = row.get("society_point") or {}
        lat = point.get("latitude", row.get("latitude"))
        lon = point.get("longitude", row.get("longitude"))
        if lat is None or lon is None:
            return None
        lat, lon = float(lat), float(lon)
        if not np.isfinite([lat, lon]).all() or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError("Invalid frozen society coordinates")
        return np.radians([lat, lon])

    points = [coordinate(r) for r in rows]
    for pair_index, (i, j) in enumerate(combinations(range(len(rows)), 2)):
        if pair_index % 4096 == 0 and stop_requested():
            raise InterruptedError("Predictive summary derivation stopped")
        if cols[i] == cols[j]:
            continue
        if points[i] is None or points[j] is None:
            missing_weights.append(float(weights[i] * weights[j]))
            continue
        a, b = points[i], points[j]
        h = (
            np.sin((a[0] - b[0]) / 2) ** 2
            + np.cos(a[0]) * np.cos(b[0]) * np.sin((a[1] - b[1]) / 2) ** 2
        )
        weight = float(weights[i] * weights[j])
        distances.append(float(6371.0088 * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))))
        masses.append(weight)
        left.append(min(cols[i], cols[j]))
        right.append(max(cols[i], cols[j]))
    curve(
        "spatial_disagreement",
        distances,
        masses,
        left,
        right,
        dict(
            distance_unit="km",
            coordinate_source="frozen adopted society coordinates",
            missing_pair_weight=fsum(missing_weights),
        ),
        (
            "Great-circle society distances weighted by original language contributions; "
            "same-language pairs excluded, missing coordinate weight never renormalized."
        ),
    )
    return tuple(checks)
