"""Summarize caller-supplied joint probability draws and shared-language replications.

Only the current relationship-model language-Bernoulli law is supported. Group summaries do not
change its shared language outcome or define an information ESS.
"""

import json
from collections import defaultdict
from copy import deepcopy
from typing import Literal

import numpy as np

from ...predictive import summarize_draws
from .predictive_types import (
    LANGUAGE_BERNOULLI_REPLICATION_LAW,
    LanguageProbability,
    PredictiveDistribution,
    PredictiveGroup,
    PredictiveReview,
    ProbabilityHistogram,
)


def predictive_distribution(draws, observed=None):
    return PredictiveDistribution(**summarize_draws(draws, observed))


def summarize_predictive_review(
    *,
    kind: Literal["prior", "posterior"],
    input_id: str,
    contributions,
    probability_draws,
    replication_law: str,
    replication_version: str,
    components,
    seed: int,
    draw_count: int,
    result_id: str | None = None,
    replicated_language_y=None,
    nominal_terms=None,
    provenance=None,
    continuous_terms=None,
    phylogeny_basis=None,
    nominal_labels=None,
    stop_requested=lambda: False,
) -> PredictiveReview:
    """Keep original row order; Y columns must follow sorted distinct language keys.

    ``nominal_terms`` maps caller-selected nominal term IDs to original values aligned
    with contributions. Unknown family/Area values remain visible as None groups.
    """
    if kind not in {"prior", "posterior"} or not input_id:
        raise ValueError("A prior/posterior kind and original input identity are required")
    if kind == "posterior" and not result_id:
        raise ValueError("Posterior prediction requires its original result identity")
    if kind == "prior" and result_id is not None:
        raise ValueError("Prior prediction must not bind a fitted result")
    if not replication_law or not replication_version:
        raise ValueError("Actual replication law and version are required")
    components = tuple(components)
    if not components or len(set(components)) != len(components):
        raise ValueError("Actual distinct model components are required")
    if set(components) - {"fixed", "phylogeny", "space", "family"}:
        raise ValueError("Unknown model component")
    rows = deepcopy(tuple(contributions))
    if not rows:
        raise ValueError("Frozen contributions must be nonempty")
    by_language = defaultdict(list)
    for i, row in enumerate(rows):
        if not row.get("language_object_key"):
            raise ValueError("Original language identities are required")
        by_language[row["language_object_key"]].append(i)
    languages = tuple(sorted(by_language))
    weights = np.asarray([r["weight"] for r in rows], dtype=float)
    observed_rows = np.asarray([r["y"] for r in rows], dtype=float)
    if not np.isfinite(weights).all() or not np.isin(observed_rows, [0, 1]).all():
        raise ValueError("Finite original weights and binary observed language Y are required")
    for indices in by_language.values():
        if not np.allclose(weights[indices], 1 / len(indices), rtol=0, atol=1e-12):
            raise ValueError("Weights must retain original equal 1/n language contributions")
        if len(set(observed_rows[indices])) != 1:
            raise ValueError("A language must share one observed Y across contributions")
        if len({rows[i].get("family_root") for i in indices}) != 1:
            raise ValueError("A language must retain one frozen family root")
    probabilities = np.asarray(probability_draws, dtype=float)
    if (
        probabilities.shape != (draw_count, len(rows))
        or draw_count < 1
        or not np.isfinite(probabilities).all()
        or np.any((probabilities < 0) | (probabilities > 1))
    ):
        raise ValueError("Joint probabilities must have shape draws x contributions in [0,1]")
    if replication_law != LANGUAGE_BERNOULLI_REPLICATION_LAW:
        raise ValueError("Only the current relationship-model replication law is supported")
    for indices in by_language.values():
        if not np.allclose(
            probabilities[:, indices], probabilities[:, indices[:1]], rtol=0, atol=1e-12
        ):
            raise ValueError(
                "Relationship-model probabilities must be shared language-level predictions"
            )
    language_p = np.column_stack(
        [
            np.average(probabilities[:, by_language[k]], axis=1, weights=weights[by_language[k]])
            for k in languages
        ]
    )
    language_y = np.asarray([observed_rows[by_language[k][0]] for k in languages])
    nominal = deepcopy({k: tuple(v) for k, v in (nominal_terms or {}).items()})
    if any(len(v) != len(rows) for v in nominal.values()):
        raise ValueError("Nominal term values must align with original contributions")
    warnings = [
        (
            "The relationship model uses one shared probability "
            "and one Bernoulli outcome per language; "
            "society rows retain membership, not independent outcomes."
        ),
        "Predictive tail fractions are descriptive, not calibrated p-values.",
    ]
    groups = []
    replicated = None
    if replicated_language_y is None:
        warnings.append(
            "No replicated language Y supplied: probabilities only, no observed-data check."
        )
    else:
        replicated = np.asarray(replicated_language_y)
        if (
            replicated.shape != (draw_count, len(languages))
            or not np.isin(replicated, [0, 1]).all()
        ):
            raise ValueError("Replicated Y must be binary draws x sorted distinct languages")
        language_index = {k: i for i, k in enumerate(languages)}

        def add_group(dimension, value, indices, variable=None):
            keys = tuple(sorted({rows[i]["language_object_key"] for i in indices}))
            language_unit = dimension in {"overall", "family"}
            if language_unit:
                cols = [language_index[k] for k in keys]
                draws = replicated[:, cols].mean(axis=1)
                observed = float(language_y[cols].mean())
                denominator = len(cols)
            else:
                cols = [language_index[rows[i]["language_object_key"]] for i in indices]
                denominator = float(weights[indices].sum())
                draws = np.sum(replicated[:, cols] * weights[indices], axis=1) / denominator
                observed = float(np.sum(observed_rows[indices] * weights[indices]) / denominator)
            groups.append(
                PredictiveGroup(
                    dimension=dimension,
                    variable_id=variable,
                    value=value,
                    unit="language" if language_unit else "weighted_society_contribution",
                    denominator_kind=(
                        "distinct_languages"
                        if language_unit
                        else "original_contribution_weight_sum"
                    ),
                    denominator=denominator,
                    language_object_keys=keys,
                    society_object_keys=tuple(
                        sorted(
                            {
                                rows[i]["society_object_key"]
                                for i in indices
                                if rows[i]["society_object_key"] is not None
                            }
                        )
                    ),
                    contribution_indices=tuple(indices),
                    event_fraction=predictive_distribution(draws, observed),
                )
            )

        add_group("overall", None, list(range(len(rows))))
        strata = [
            ("family", None, [r.get("family_root") for r in rows]),
            ("society_area", None, [r.get("society_area_label") for r in rows]),
        ]
        strata.extend(("nominal_x", k, v) for k, v in nominal.items())
        for dimension, variable, values in strata:
            buckets = defaultdict(list)
            originals = {}
            memberships = defaultdict(set)
            for i, value in enumerate(values):
                token = json.dumps(value, sort_keys=True, allow_nan=False)
                buckets[token].append(i)
                originals[token] = value
                memberships[rows[i]["language_object_key"]].add(token)
            for token, indices in sorted(buckets.items()):
                add_group(dimension, originals[token], indices, variable)
            if any(len(v) > 1 for v in memberships.values()):
                warnings.append(
                    f"{dimension}:{variable or ''} groups overlap in languages; "
                    "do not treat group rates as independent or sum language counts."
                )
    edges = np.linspace(0, 1, 11)
    review = PredictiveReview(
        kind=kind,
        input_id=input_id,
        result_id=result_id,
        status="probabilities_only" if replicated is None else "replicated_data_check",
        model_scope=("full_model"),
        components=components,
        replication_law=replication_law,
        replication_version=replication_version,
        seed=seed,
        draw_count=draw_count,
        language_object_keys=languages,
        language_count=len(languages),
        contribution_count=len(rows),
        weight_sum=float(weights.sum()),
        joint_probability_draws=tuple(tuple(float(v) for v in row) for row in probabilities),
        language_probabilities=tuple(
            LanguageProbability(
                language_object_key=k,
                contribution_indices=tuple(by_language[k]),
                probability=predictive_distribution(language_p[:, i]),
                within_language_probability_range=predictive_distribution(
                    np.ptp(probabilities[:, by_language[k]], axis=1)
                ),
            )
            for i, k in enumerate(languages)
        ),
        probability_histogram=ProbabilityHistogram(
            edges=tuple(edges),
            denominator=len(languages),
            counts_by_draw=tuple(
                tuple(int(v) for v in np.histogram(p, bins=edges)[0]) for p in language_p
            ),
        ),
        extreme_probability_bounds=(0.05, 0.95),
        extreme_probability_share=predictive_distribution(
            ((language_p <= 0.05) | (language_p >= 0.95)).mean(axis=1)
        ),
        replicated_language_y=(
            tuple(tuple(int(v) for v in row) for row in replicated)
            if replicated is not None
            else None
        ),
        groups=tuple(groups),
        contributions=rows,
        nominal_terms=nominal,
        provenance=deepcopy(provenance or {}),
        warnings=tuple(warnings),
    )

    from .predictive_summaries import derive_checks

    return review.model_copy(
        update={
            "checks": derive_checks(
                review,
                continuous_terms=continuous_terms,
                phylogeny_basis=phylogeny_basis,
                nominal_labels=nominal_labels,
                stop_requested=stop_requested,
            )
        }
    )


def shared_language_replications(contributions, probability_draws, *, seed):
    """Generate one shared Bernoulli outcome per language under the relationship model."""
    probabilities = np.asarray(probability_draws, dtype=float)
    keys = sorted({row["language_object_key"] for row in contributions})
    if probabilities.ndim != 2 or probabilities.shape[1] != len(contributions):
        raise ValueError("Joint draws must align with frozen contributions")
    if not np.isfinite(probabilities).all() or np.any((probabilities < 0) | (probabilities > 1)):
        raise ValueError("Invalid joint probabilities")
    averages = []
    for key in keys:
        indices = [i for i, row in enumerate(contributions) if row["language_object_key"] == key]
        weights = np.array([contributions[i]["weight"] for i in indices])
        if not np.allclose(weights, 1 / len(indices), atol=1e-12, rtol=0):
            raise ValueError("Frozen language weights must remain equal 1/n")
        if len({contributions[i]["y"] for i in indices}) != 1:
            raise ValueError("Original language Y must be shared")
        if not np.allclose(
            probabilities[:, indices], probabilities[:, indices[:1]], atol=1e-12, rtol=0
        ):
            raise ValueError("Relationship-model probabilities must be shared within language")
        averages.append(probabilities[:, indices[0]])
    return np.random.default_rng(seed).binomial(1, np.column_stack(averages))
