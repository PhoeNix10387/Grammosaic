"""Nested donor comparisons for a prespecified event on one observation per unit."""

from collections import Counter
from collections.abc import Mapping
from statistics import mean

from .auxiliary_support import Auxiliary, eligible_auxiliaries
from .holdouts import Holdout, split_records
from .imputation import donor_distribution, fit_donor_model
from .imputation_validation import _reliability
from .measurement_values import _identifier, _label, _native, _present


def source_evidence(row, *, target, predictors, isolation):
    """Pool work identities across columns, including candidates used only in selection."""
    if isolation not in ("target", "all"):
        raise ValueError("Choose target or all bibliography isolation")
    works = row.get("bibliography", {})
    if not isinstance(works, Mapping):
        raise ValueError("Map each measurement to a list of bibliographic work keys")
    incomplete = row.get("incomplete_bibliography", ())
    if not isinstance(incomplete, (tuple, list, set, frozenset)) or not all(
        isinstance(k, str) for k in incomplete
    ):
        raise ValueError("Supply a collection of incomplete bibliography column names")
    evidence = {}
    missing = []
    pooled = set()
    for name in [target, *predictors]:
        if name != target and not _present(row["predictors"].get(name)):
            continue
        keys = works.get(name, [])
        if keys is None:
            keys = []
        if not isinstance(keys, (tuple, list)) or any(
            not isinstance(k, str) or not k.strip() for k in keys
        ):
            raise ValueError("Supply lists of nonempty bibliographic work keys")
        evidence[name] = sorted({k.strip() for k in keys})
        if not keys or name in incomplete:
            missing.append(name)
        if name == target or isolation == "all":
            pooled.update(evidence[name])
    unresolved = target in missing or (isolation == "all" and missing)
    return dict(bibliography=evidence, missing=missing, purge=[] if unresolved else sorted(pooled))


def source_overlap(evidence, *, train, test):
    """Return known cross-side work matches even under target-only isolation."""
    seen = {key for uid in train for keys in evidence[uid]["bibliography"].values() for key in keys}
    shared = {}
    for uid in test:
        matches = {
            name: sorted(overlap)
            for name, keys in evidence[uid]["bibliography"].items()
            if (overlap := seen.intersection(keys))
        }
        if matches:
            shared[uid] = matches
    return shared


def _binary_training(training):
    rows = tuple(training)
    if any(type(r["target"]) is not int or r["target"] not in (0, 1) for r in rows):
        raise ValueError("Encode training events as integer 0 or 1")
    return rows


def select_auxiliary(training, *, kinds, required_predictors, inner, seed):
    """Rank both rules on the same inner baseline population with binary Brier loss."""
    strict = fit_donor_model(
        _binary_training(training),
        target_kind="binary",
        predictor_kinds=kinds,
        required_predictors=required_predictors,
        selection="training_ranked",
        selection_design=inner,
        selection_seed=seed,
    )
    audit = dict(strict.selection)
    n = audit["baseline_supported_count"]
    best, added = 0.0, None
    for score in audit["candidate_scores"]:
        count = score["supported_count"]
        # Binary multiclass loss counts the two complementary outcomes.
        gain = (
            (score["paired_baseline"] - score["paired_loss"]) * count / (2 * n) if count else None
        )
        score["strategy_gain"] = gain
        score["strict_eligible"] = count >= 2 and count == n
        score["strategy_eligible"] = count >= 2
        score["strict_exclusion"] = (
            "insufficient_pairs" if count < 2 else "incomplete_support" if count < n else None
        )
        if count >= 2 and gain > best:
            best, added = gain, score["predictor"]
    audit.update(added=added, strategy_gain=best)
    return audit


def forecast_auxiliary(training, blind, *, kinds, selection):
    """Fit fixed, strict and fallback policies once. Blind inputs contain predictors only."""
    training = _binary_training(training)
    required = selection["required_predictors"]
    added = selection["added"]

    def fit(columns):
        return fit_donor_model(
            training, target_kind="binary", predictor_kinds={k: kinds[k] for k in columns}
        )

    base = fit(required)
    strict = fit(selection["selected_predictors"])
    extended = fit([*required, added]) if added else None
    prefix = "blind-"
    while any(key.startswith(prefix) for key in base.observed_training_ids):
        prefix += "-"
    for i, predictors in enumerate(blind):
        request = dict(unit_id=f"{prefix}{i}", predictors=predictors)

        def probability(model, request=request):
            response = donor_distribution(model, request)
            donors = response["donors"]
            return (mean(d["value"] for d in donors) if donors else None, response["reason"])

        fixed, reason = probability(base)
        full, strict_reason = probability(strict)
        point = fixed
        if fixed is None:
            source = "unsupported"
        elif extended is None:
            source = "no_selection"
        else:
            extra, reason = probability(extended)
            source = "fallback" if extra is None else "expanded"
            if extra is not None:
                point = extra
        yield dict(
            base=fixed,
            strict=full,
            strict_reason=strict_reason,
            point=point,
            added=added,
            source=source,
            reason=reason,
        )


def score_auxiliary(cases):
    """Aggregate repeated held-out appearances and count distinct original units separately."""
    cases = list(cases)
    scored = [r for r in cases if r["point"] is not None]
    expanded = [r for r in scored if r["source"] == "expanded"]
    strict = [r for r in cases if r["strict"] is not None]
    paired = [r for r in strict if r["base"] is not None]
    counts = Counter(r["source"] for r in cases)

    def loss(rows, key):
        return mean((r[key] - r["y"]) ** 2 for r in rows) if rows else None

    def change(rows, key):
        return loss(rows, key) - loss(rows, "base") if rows else None

    def bias(key):
        return mean(r[key] - r["y"] for r in scored) if scored else None

    def distinct(rows):
        return len({r["unit_id"] for r in rows})

    return dict(
        held_out=len(cases),
        distinct_held_out=distinct(cases),
        scored=len(scored),
        distinct_scored=distinct(scored),
        expanded=len(expanded),
        fallback=counts["fallback"],
        no_selection=counts["no_selection"],
        unsupported=counts["unsupported"],
        coverage=len(scored) / len(cases) if cases else None,
        fallback_rate=counts["fallback"] / len(cases) if cases else None,
        strict_scored=len(strict),
        strict_paired=len(paired),
        strict_brier=loss(strict, "strict"),
        strict_change=change(paired, "strict"),
        baseline_brier=loss(scored, "base"),
        strategy_brier=loss(scored, "point"),
        paired_change=change(scored, "point"),
        expanded_change=change(expanded, "point"),
        expanded_baseline_brier=loss(expanded, "base"),
        expanded_brier=loss(expanded, "point"),
        observed_rate=mean(r["y"] for r in scored) if scored else None,
        baseline_bias=bias("base"),
        strategy_bias=bias("point"),
        baseline_rate=mean(r["base"] for r in scored) if scored else None,
        strategy_rate=mean(r["point"] for r in scored) if scored else None,
        strict_calibration=_reliability((r["strict"], r["y"]) for r in strict),
        baseline_calibration=_reliability((r["base"], r["y"]) for r in scored),
        strategy_calibration=_reliability((r["point"], r["y"]) for r in scored),
    )


def _scope(design):
    spec = Holdout.model_validate(design)
    if set(spec.blocks + spec.within + spec.purge_links) & {"bibliography", "predictors", "_works"}:
        raise ValueError("Use separate grouping and link columns")
    return spec.model_copy(update=dict(purge_links=[*spec.purge_links, "_works"]))


def compare_auxiliary_predictions(
    rows, *, target, event, nominations, required_predictors, outer, inner, seeds, isolation
):
    """Evaluate policies on identical outer folds. Only held-out predictions reach scoring."""
    if isolation not in ("target", "all"):
        raise ValueError("Choose target or all bibliography isolation")
    if isinstance(required_predictors, str):
        raise ValueError("Supply a list of required predictors")
    required = sorted(set(required_predictors))
    outer, inner = _scope(outer), _scope(inner)
    if set(outer.purge_links) - set(inner.purge_links):
        raise ValueError("Preserve all outer purge links during training selection")
    seeds = list(seeds)
    if (
        not seeds
        or any(type(s) is not int or s < 0 for s in seeds)
        or len(set(seeds)) != len(seeds)
    ):
        raise ValueError("Supply distinct nonnegative integer seeds")
    nominations = {k: Auxiliary.model_validate(v) for k, v in nominations.items()}
    kinds, excluded = eligible_auxiliaries(nominations, target)
    if set(required) - set(kinds):
        raise ValueError("Require only eligible predictors")
    event_key = _identifier(event)
    records, evidence = [], {}
    for row in rows:
        uid = _label(row["unit_id"], "unit_id")
        if uid is None or uid in evidence:
            raise ValueError("Supply distinct original unit IDs")
        info = source_evidence(row, target=target, predictors=kinds, isolation=isolation)
        evidence[uid] = info
        y = row["target"]
        predictors = {k: row["predictors"].get(k) for k in kinds}
        records.append(
            {
                **row,
                "target": int(_identifier(y) == event_key) if _present(y) else None,
                "predictors": {k: v if _present(v) else None for k, v in predictors.items()},
                "_works": info["purge"],
            }
        )
    cases, folds, withheld = [], [], []
    for seed in seeds:
        split = split_records(records, unit="unit_id", target="target", design=outer, seed=seed)
        withheld.extend(
            dict(seed=seed, unit_id=records[i]["unit_id"], reason=reason)
            for i, reason in split.ineligible.items()
        )
        for fold, part in enumerate(split.partitions):
            training = [records[i] for i in part.train]
            selection = select_auxiliary(
                training, kinds=kinds, required_predictors=required, inner=inner, seed=seed + fold
            )
            predictions = list(
                forecast_auxiliary(
                    training,
                    [records[i]["predictors"] for i in part.test],
                    kinds=kinds,
                    selection=selection,
                )
            )
            held = [
                dict(
                    seed=seed, fold=fold, unit_id=records[i]["unit_id"], y=records[i]["target"], **p
                )
                for i, p in zip(part.test, predictions, strict=True)
            ]
            cases.extend(held)
            membership = {
                k: [records[i]["unit_id"] for i in getattr(part, k)]
                for k in ("train", "test", "purged", "no_training_peer")
            }
            folds.append(
                dict(
                    seed=seed,
                    fold=fold,
                    **membership,
                    selection=selection,
                    shared_works=source_overlap(
                        evidence, train=membership["train"], test=membership["test"]
                    ),
                    summary=score_auxiliary(held),
                )
            )
    return dict(
        summary=score_auxiliary(cases),
        cases=cases,
        folds=folds,
        excluded=excluded,
        withheld=withheld,
        evidence=evidence,
        design=dict(
            target=target,
            event=_native(event),
            seeds=seeds,
            isolation=isolation,
            required_predictors=required,
            outer=outer.model_dump(),
            inner=inner.model_dump(),
            nominations={k: v.model_dump() for k, v in nominations.items()},
        ),
    )
