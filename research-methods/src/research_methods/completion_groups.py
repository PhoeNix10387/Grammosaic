"""Fixed binary society frame and explicit whole-group extrapolation scenarios."""

from bisect import bisect_left, bisect_right
from collections import defaultdict

import numpy as np
from scipy.special import expit, logit, softmax

from .completion import Draw, Population, Scenario, _paired_sensitivity
from .holdouts import Holdout, link_membership, split_records
from .measurement_values import _category, _finite, _identifier


def event_frontier(population: Population, *, event, threshold=0.5):
    """Count additional events needed among eligible gaps at a fixed denominator."""
    if population.kind != "binary" or not population.values:
        raise ValueError("Supply a nonempty binary society frame")
    population.event_partition([event])
    if not 0 <= _finite(threshold, "threshold") <= 1:
        raise ValueError("Threshold must lie in [0, 1]")
    n = len(population.values)
    m = len(population.missing)
    y = sum(_category(v) == _category(event) for v in population.values.values())

    # Compare the actual reported shares. Decimal reconstruction would treat
    # the float 5/6 as strictly greater than the reported 5/6 endpoint.
    def share(extra):
        return (y + extra) / n

    def required(count):
        return max(count, 0) if count <= m else None

    return dict(
        observed_n=n - m,
        events=y,
        missing_n=m,
        observed_share=y / (n - m) if n > m else None,
        lower=y / n,
        upper=(y + m) / n,
        threshold=threshold,
        minimum_events_to_reach=required(bisect_left(range(m + 1), threshold, key=share)),
        minimum_events_to_exceed=required(bisect_right(range(m + 1), threshold, key=share)),
    )


def _cells(p, group, strata):
    if isinstance(strata, str) or group in strata or len(set(strata)) != len(strata):
        raise ValueError("Supply distinct group and stratum fields")
    p.check_predictors([group, *strata])
    cells = defaultdict(lambda: ([], []))
    members = defaultdict(list)
    for k in sorted(p.values):
        members[_identifier(p.row(k)[group])].append(k)
    for keys in members.values():
        labels = {tuple(_identifier(p.row(k)[f]) for f in strata) for k in keys}
        if len(labels) != 1:
            raise ValueError("Strata must be constant within each group")
        missing = {p.values[k] is None for k in keys}
        if len(missing) > 1:
            raise ValueError("Require wholly observed or wholly missing groups")
        cells[labels.pop()][int(missing.pop())].append(keys)
    return cells.values()


def _means(counts, rho, rng, m):
    # Discrete uniform prior. Sequential beta-binomial likelihood, omitting
    # constants independent of the mean. Stable also near either ICC endpoint.
    grid = (np.arange(1001) + 0.5) / 1001
    ll = np.zeros_like(grid)
    for y, n in counts:
        for x, total in [(grid, y), (1 - grid, n - y)]:
            if total:
                ll += np.log(x)
                for j in range(1, total):
                    ll += np.log((1 - rho) * x + j * rho)
    return rng.choice(grid, size=m, p=softmax(ll))


def _predict(keys, means, rho, uniforms, event, other, draws):
    # Integrate out the shared beta propensity with the Polya urn recursion.
    success = np.zeros(len(means))
    for j, (k, u) in enumerate(zip(keys, uniforms, strict=True)):
        prob = means if not j else ((1 - rho) * means + rho * success) / (1 - rho + j * rho)
        flags = u < prob
        success += flags
        for draw, flag in zip(draws, flags, strict=True):
            draw.values[k] = event if flag else other


def _copy_groups(train, test, rng, draws, unsupported):
    by_size = defaultdict(list)
    for keys in train:
        by_size[len(keys)].append(keys)
    for size in sorted({len(keys) for keys in test}):
        pool = by_size[size]
        recipients = [keys for keys in test if len(keys) == size]
        if len(pool) < 2:
            for keys in recipients:
                unsupported.update(dict.fromkeys(keys, "insufficient_same_size_groups"))
            continue
        for draw in draws:
            weights = rng.dirichlet(np.ones(len(pool)))
            indices = rng.choice(len(pool), size=len(recipients), p=weights)
            for keys, idx in zip(recipients, indices, strict=True):
                donors = rng.permutation(pool[idx]).tolist()
                draw.donors.update(zip(keys, donors, strict=True))


def group_scenarios(
    population: Population,
    *,
    group,
    event,
    rationale,
    seed,
    imputations=30,
    strata=(),
    correlation=0.5,
    sensitivity_log_odds=0.0,
):
    """Model binary responses in unseen society groups under stated exchangeability.

    The intraclass correlation is assumed, never estimated. The donor arm
    independently requires exchangeable members and same-size whole donors.
    """
    p = population
    event_frontier(p, event=event)
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("Explain why extrapolation to unseen society groups is plausible")
    rho = _finite(correlation, "correlation")
    shift = _finite(sensitivity_log_odds, "sensitivity_log_odds")
    if not 0 <= rho <= 1 or type(imputations) is not int or imputations < 2:
        raise ValueError("Specify correlation in [0,1] and at least two repetitions")
    if type(seed) is not int or seed < 0:
        raise ValueError("Supply a nonnegative integer seed")
    if not p.missing:
        raise ValueError("No missing society groups")
    rng, donor_rng = map(np.random.default_rng, np.random.SeedSequence(seed).spawn(2))
    (other,) = (x for x in p.levels if _category(x) != _category(event))
    base, donor, shifted = [tuple(Draw() for _ in range(imputations)) for _ in range(3)]
    blocked, no_donor = {}, {}
    support = []
    for train, test in _cells(p, group, strata):
        # Only strata with gaps use the model. A fully recorded stratum
        # contributes observed outcomes unchanged, regardless of its ICC.
        if not test:
            continue
        support.append(dict(observed_groups=train, missing_groups=test))
        _copy_groups(train, test, donor_rng, donor, no_donor)
        counts = [
            (sum(_category(p.values[k]) == _category(event) for k in keys), len(keys))
            for keys in train
        ]
        reason = None
        if len(train) < 2:
            reason = "insufficient_observed_groups"
        elif rho == 1 and any(0 < y < n for y, n in counts):
            reason = "mixed_group_incompatible_with_perfect_dependence"
        if reason:
            for keys in test:
                blocked.update(dict.fromkeys(keys, reason))
            continue
        means = _means(counts, rho, rng, imputations)
        for keys in test:
            u = rng.random((len(keys), imputations))
            _predict(keys, means, rho, u, event, other, base)
            if shift:
                _predict(keys, expit(logit(means) + shift), rho, u, event, other, shifted)
    for draw in donor:
        draw.values.update({k: p.values[v] for k, v in draw.donors.items()})
    common = dict(
        group=group,
        strata=list(strata),
        event=event,
        rationale=rationale,
        seed=seed,
        imputations=imputations,
        support=support,
    )

    def model(name, delta, draws):
        return Scenario(
            p,
            name,
            dict(
                common,
                correlation=rho,
                adjustable=len(p.missing) - len(blocked),
                log_odds=delta,
                mean_prior="uniform_1001_midpoints",
            ),
            draws if draws[0].values else (),
            blocked,
            references=("beta-binomial", "posterior-completion")
            + (("delta-adjustment",) if delta else ()),
        )

    models = [model("multilevel", 0, base)]
    if shift:
        models.append(model("multilevel_shift", shift, shifted))
    first, *rest = _paired_sensitivity(models)
    copied = Scenario(
        p,
        "group_donor",
        dict(common, match_size=True),
        donor if donor[0].values else (),
        no_donor,
        references=("whole-group-donor", "hot-deck", "bayesian-bootstrap"),
    )
    return first, copied, *rest


def validation_frame(p, *, group, strata, purge_links):
    """The typed outcomes and grouping inputs relevant to leave-group-out scores."""
    return {
        k: dict(
            outcome=_category(p.values[k]),
            cell=[_identifier(p.row(k)[f]) for f in (group, *strata)],
            links=sorted(link_membership(p.row(k), purge_links)[0])
            if p.values[k] is not None
            else None,
        )
        for k in p.values
    }


def validate_groups(population: Population, *, group, purge_links=(), **options):
    """Hold out each known group. Purge entire groups connected by supplied links."""
    p = population
    if type(options.get("seed")) is not int or options["seed"] < 0:
        raise ValueError("Supply a nonnegative integer seed")
    event = options["event"]
    event_frontier(p, event=event)
    _cells(p, group, options.get("strata", ()))
    if isinstance(purge_links, str):
        raise ValueError("Name a sequence of fields containing shared identifiers")
    design = Holdout(name="whole society group", blocks=[group], purge_links=list(purge_links))
    rows = [p.row(k) for k in p.observed]
    splits = split_records(rows, unit=p.key, target=p.target, design=design)
    if splits.ineligible:
        raise ValueError("Resolve unknown group and shared-source identities before scoring")
    folds = []
    for part in splits.partitions:
        removed = {_identifier(rows[i][group]) for i in part.purged}
        train = [rows[i] for i in part.train if _identifier(rows[i][group]) not in removed]
        test = [rows[i] for i in part.test]
        keys = [r[p.key] for r in test]
        masked = Population.from_rows(
            [*train, *({**r, p.target: None} for r in test)],
            kind=p.kind,
            levels=p.levels,
            key=p.key,
            target=p.target,
            status=None,
        )
        truth = [int(_category(p.values[k]) == _category(event)) for k in keys]
        arms = {}
        for arm in group_scenarios(masked, group=group, **options):
            if arm.unsupported:
                arms[arm.method] = dict(unsupported=arm.unsupported)
                continue
            samples = np.array(
                [
                    [_category(d.values[k]) == _category(event) for k in keys]
                    for d in arm.repetitions
                ]
            )
            shares = samples.mean(axis=1)
            arms[arm.method] = dict(
                predicted_share=float(shares.mean()),
                share_error=float(shares.mean() - np.mean(truth)),
                share_sd=float(shares.std(ddof=1)),
                brier=float(np.mean((samples.mean(axis=0) - truth) ** 2)),
            )
        folds.append(
            dict(
                test=keys,
                train=masked.observed,
                purged=[r[p.key] for r in rows if _identifier(r[group]) in removed],
                truth=float(np.mean(truth)),
                methods=arms,
            )
        )
    return dict(
        frame=validation_frame(
            p, group=group, strata=options.get("strata", ()), purge_links=purge_links
        ),
        folds=folds,
        unobserved=p.missing,
        exclusions=dict(p.exclusions),
        levels=list(map(_category, p.levels)),
        group=group,
        purge_links=list(purge_links),
        settings=options,
        key=p.key,
        target=p.target,
    )
