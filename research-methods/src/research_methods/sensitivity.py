"""Descriptive contrasts across explicitly supplied sample scenarios."""

from collections import Counter
from dataclasses import dataclass, replace
from math import fsum, isfinite

from .contrast_support import concentration, observed_sides
from .contributions import _allocated_rows, _member_key
from .measurement_values import _category, _cluster_key, _identifier, _native
from .method_references import method_references
from .results import Calculation
from .sampling import _estimated_series, _frame_binding, draw_units, resampling_interval


@dataclass(frozen=True)
class _Row:
    unit_key: str | tuple
    value: float | None
    weight: float
    group: tuple
    language_id: str | None
    assignment_key: str | None
    observed_value: tuple
    observation: str | tuple | None


def _outcome_code(value, empty_string_is_category):
    """Only an explicitly declared outcome alphabet may include the empty string."""
    value = _native(value)
    if empty_string_is_category and isinstance(value, str) and value == "":
        return _category(value)
    return _identifier(value)


def _validate_target(statistic, category, contrast, empty_string_is_category):
    if statistic not in ("mean", "proportion"):
        raise ValueError("Sensitivity supports a mean or fixed-code proportion")
    if type(empty_string_is_category) is not bool or (
        empty_string_is_category and statistic != "proportion"
    ):
        raise ValueError("Declare empty_string_is_category=True only for a proportion")
    if statistic == "proportion":
        _outcome_code(category, empty_string_is_category)
    elif category is not None:
        raise ValueError("A category code applies only to proportion sensitivity")
    if contrast is not None and (
        not isinstance(contrast, (tuple, list))
        or len(contrast) != 2
        or len(set(map(_identifier, contrast))) != 2
    ):
        raise ValueError("A contrast requires two distinct group codes in reference order")


def _index_rows(rows, statistic, category, empty_string_is_category):
    indexed = {}
    event = _category(category) if statistic == "proportion" else None
    for row in rows:
        key = _member_key(row["unit_key"])
        if key in indexed:
            raise ValueError("Sensitivity requires unique nonempty unit keys in each scenario")
        language_id, group = row.get("language_id"), row.get("group")
        assignment = row.get("assignment_key")
        if any(
            item is not None and (not isinstance(item, str) or not item.strip())
            for item in (language_id, assignment)
        ):
            raise ValueError("Language and assignment identifiers must be nonempty strings")
        if group is not None:
            _identifier(group)
        weight = float(row["weight"])
        if not isfinite(weight) or weight < 0:
            raise ValueError("Sensitivity weights must be finite and nonnegative")
        observed_value = _native(row["value"])
        value = None
        if observed_value is not None:
            if statistic == "mean":
                if not isinstance(observed_value, (int, float)) or isinstance(observed_value, bool):
                    raise ValueError("Mean sensitivity requires finite numeric values")
                observed_value = value = float(observed_value)
                if not isfinite(value):
                    raise ValueError("Mean sensitivity requires finite numeric values")
            else:
                value = float(_outcome_code(observed_value, empty_string_is_category) == event)
        indexed[key] = _Row(
            key,
            value,
            weight,
            _category(group),
            language_id,
            assignment,
            _category(observed_value),
            _member_key(row["outcome_observation"])
            if row.get("outcome_observation") is not None
            else None,
        )
    return dict(sorted(indexed.items(), key=lambda item: _cluster_key(item[0])))


def _check_selected_types(scenarios, category, contrast):
    """Detect accidental text selectors without rejecting a real zero in one scenario."""

    def check(selected, available):
        for code in selected:
            if _category(code) not in available and any(
                str(v) == str(code) for _, v in available if v is not None
            ):
                raise ValueError(
                    f"Code {code!r} only matches the display text. "
                    "Supply the original code with its observed type."
                )

    if category is not None:
        check([category], {row.observed_value for data in scenarios for row in data.values()})
    if contrast is not None:
        check(contrast, {row.group for data in scenarios for row in data.values()})


def _finite_sum(values):
    try:
        total = fsum(values)
    except (OverflowError, ValueError):
        return None
    return total if isfinite(total) else None


def _estimate(
    rows, contrast, multiplicities=None, *, proportion=False, fixed_reference=False, members=None
):
    groups = (_category(None),) if contrast is None else tuple(map(_identifier, contrast))
    weights = {group: [] for group in groups}
    observed = Counter()
    events = Counter()
    for row in rows:
        group = groups[0] if contrast is None else row.group
        if row.value is None or group not in weights:
            continue
        if multiplicities is None:
            observed[group] += 1
            events[group] += int(proportion and row.value == 1)
        if row.weight == 0:
            continue
        count = (
            1
            if multiplicities is None or (fixed_reference and group == groups[0])
            else multiplicities.get(row.language_id, 0)
        )
        if count:
            weights[group].append((row.value, row.weight, count))
            if members is not None:
                members.append(
                    dict(
                        unit_key=row.unit_key,
                        weight=row.weight,
                        value=row.observed_value[1],
                        group=group[1],
                        language_id=row.language_id,
                        assignment_key=row.assignment_key,
                        observation=row.observation,
                    )
                )

    estimates = []
    origin = min((v for members in weights.values() for v, _, _ in members), key=abs, default=0)
    if any((v < 0) != (origin < 0) for members in weights.values() for v, _, _ in members):
        origin = 0
    deviations = []
    for group, members in weights.items():
        deviation = None
        if members:
            scale = max(weight for _, weight, _ in members)
            scaled = [(v, weight / scale * n) for v, weight, n in members]
            total = fsum(weight for _, weight in scaled)
            deviation = fsum((v - origin) * (weight / total) for v, weight in scaled)
        deviations.append(deviation)
        estimate = dict(
            group=group[1],
            estimate=origin + deviation if deviation is not None else None,
            contributing_units=len(members),
        )
        if multiplicities is None:
            estimate.update(
                observed_units=observed[group],
                observed_event_count=events[group] if proportion else None,
                weighted_numerator=_finite_sum(v * weight for v, weight, _ in members),
                weight_denominator=_finite_sum(weight for _, weight, _ in members),
            )
        estimates.append(estimate)

    value = estimates[0]["estimate"]
    if contrast is not None:
        value = _difference(*deviations)
    return dict(
        estimate=value,
        status="estimated" if value is not None else "insufficient_support",
        groups=estimates,
    )


def _difference(before, after):
    return None if before is None or after is None else _finite_sum([after, -before])


def _contrast_members(
    rows, known, positions, contrast, *, proportion, observation, minimum, require_disjoint
):
    """Keep the actual row contributions separate from a distinct-observation check."""
    indexed = {i: known[_member_key(rows[i]["unit_key"])] for i in positions}
    result = _estimate(indexed.values(), contrast, proportion=proportion)
    sides = set(map(_identifier, contrast))
    excluded = {"other_group": [], "missing_value": [], "zero_weight": []}
    active = []
    for i, row in indexed.items():
        if row.group not in sides:
            excluded["other_group"].append(i)
        elif row.value is None:
            excluded["missing_value"].append(i)
        elif row.weight == 0:
            excluded["zero_weight"].append(i)
        else:
            active.append(i)
    for side in result["groups"]:
        code = _identifier(side["group"])
        side["rows"] = [i for i in active if indexed[i].group == code]
        if proportion:
            side["event_rows"] = [i for i in side["rows"] if indexed[i].value == 1]
    support = observed_sides(
        [rows[i]["group"] for i in active],
        [
            _member_key(rows[i]["unit_key"]) if observation == "unit_key" else rows[i][observation]
            for i in active
        ],
        contrast=contrast,
        minimum=minimum,
        require_disjoint=require_disjoint,
    )
    support.update(minimum=minimum, require_disjoint=require_disjoint)
    support["positions"] = [active[i] for i in support["positions"]]
    return result, active, support, excluded


def estimate_contrast(
    allocation,
    *,
    statistic,
    contrast,
    observation,
    category=None,
    positions=None,
    empty_string_is_category=False,
):
    """Estimate comparison minus reference, retaining the allocated weight of every row.

    Both sets of positions address the original frame. An observation may occur
    on both sides. Its overlap is descriptive and does not filter the estimate.
    """
    if contrast is None:
        raise ValueError("Supply reference and comparison groups")
    if not isinstance(observation, str) or not observation.strip():
        raise ValueError("Specify the observation column for overlap counts")
    _validate_target(statistic, category, contrast, empty_string_is_category)
    contrast = tuple(map(_native, contrast))
    records, scope = _allocated_rows(allocation, positions)
    known = _index_rows(records.values(), statistic, category, empty_string_is_category)
    _check_selected_types((known,), category, contrast)
    result, active, support, excluded = _contrast_members(
        records,
        known,
        scope["selected_rows"],
        contrast,
        proportion=statistic == "proportion",
        observation=observation,
        minimum=1,
        require_disjoint=True,
    )
    scope["excluded_rows"].update(excluded)
    return dict(
        **result,
        **scope,
        statistic=statistic,
        category=_native(category),
        **({"empty_string_is_category": True} if empty_string_is_category else {}),
        contrast=contrast,
        direction="comparison_minus_reference",
        rows=active,
        observation=observation,
        observations=support,
    )


def _decompose(before, after, baseline_estimate, alternative_estimate, contrast, *, proportion):
    shared = sorted(before.keys() & after.keys(), key=_cluster_key)
    support = dict(
        shared=shared,
        baseline_only=sorted(before.keys() - after.keys(), key=_cluster_key),
        alternative_only=sorted(after.keys() - before.keys(), key=_cluster_key),
        assignment_changed=[
            key
            for key in shared
            if before[key].assignment_key != after[key].assignment_key
            and before[key].assignment_key is not None
            and after[key].assignment_key is not None
        ],
        value_changed=[
            key for key in shared if before[key].observed_value != after[key].observed_value
        ],
        outcome_observation_changed=[
            key for key in shared if before[key].observation != after[key].observation
        ],
        group_changed=[key for key in shared if before[key].group != after[key].group],
        weight_changed=[key for key in shared if before[key].weight != after[key].weight],
        language_cluster_changed=[
            key for key in shared if before[key].language_id != after[key].language_id
        ],
    )
    base_shared = _estimate([before[key] for key in shared], contrast, proportion=proportion)
    reassigned = _estimate(
        [replace(after[key], weight=before[key].weight) for key in shared],
        contrast,
        proportion=proportion,
    )
    reweighted = _estimate(
        [replace(before[key], weight=after[key].weight) for key in shared],
        contrast,
        proportion=proportion,
    )
    alt_shared = _estimate([after[key] for key in shared], contrast, proportion=proportion)
    removed = _difference(baseline_estimate, base_shared["estimate"])
    added = _difference(alt_shared["estimate"], alternative_estimate)
    membership = None if removed is None or added is None else _finite_sum((removed, added))

    def ordered(first, middle, last):
        one, two = _difference(first, middle), _difference(middle, last)
        return {
            "status": "estimated"
            if one is not None and two is not None
            else ("no_shared_units" if not shared else "insufficient_support"),
            "first_delta": one,
            "second_delta": two,
        }

    start, end = base_shared["estimate"], alt_shared["estimate"]
    values_first = ordered(start, reassigned["estimate"], end)
    weights_first = ordered(start, reweighted["estimate"], end)
    # The interaction is the change in the effect of replacing values/grouping
    # when evaluated with the new instead of the original weights.
    interaction = _difference(values_first["first_delta"], weights_first["second_delta"])
    if not shared:
        status = "no_shared_units"
    elif membership is None:
        status = "insufficient_support"
    elif values_first["status"] != weights_first["status"]:
        status = "one_order_only"
    else:
        status = values_first["status"]
    return support, dict(
        status=status,
        baseline_shared=base_shared,
        alternative_values_and_groups_with_baseline_weights=reassigned,
        alternative_shared=alt_shared,
        remove_baseline_only_delta=removed,
        baseline_values_and_groups_with_alternative_weights=reweighted,
        values_and_groups_then_weights=values_first,
        weights_then_values_and_groups=weights_first,
        interaction_delta=interaction,
        add_alternative_only_delta=added,
        membership_delta=membership,
    )


def _endpoint(rows, contrast, fixed_reference):
    groups = tuple(map(_identifier, contrast)) if contrast is not None else (None,)
    # Partition each input separately, before pooling the two random frames.
    # A fixed arm still contributes to the estimate and its weight denominator.
    arms = {group: {} for group in groups}
    excluded = {"other_group": [], "missing_group": [], "missing_value": [], "zero_weight": []}
    for key, row in rows.items():
        group = row.group if contrast is not None else None
        if group not in arms:
            excluded["missing_group" if row.group[1] is None else "other_group"].append(row)
        elif row.value is None:
            excluded["missing_value"].append(row)
        elif row.weight == 0:
            excluded["zero_weight"].append(row)
        else:
            arms[group][key] = row

    active = {}
    support = []
    languages = []
    for i, (group, members) in enumerate(arms.items()):
        units = {r.language_id for r in members.values()}
        observations = {r.observation for r in members.values()}
        fixed = fixed_reference and i == 0
        mass = concentration(
            [r.language_id for r in members.values()],
            weights=[r.weight for r in members.values()],
        )
        support.append(
            dict(
                group=group[1] if group is not None else None,
                contributing_rows=len(members),
                weight_denominator=_finite_sum(r.weight for r in members.values()),
                observations=len(observations) if None not in observations else None,
                languages=mass["groups"],
                unknown_language_rows=mass["unknown_rows"],
                largest_language_share=mass["largest_share"],
                fixed=fixed,
            )
        )
        languages.append(units - {None})
        if not fixed:
            active.update(members)
    shared = len(languages[0] & languages[1]) if contrast is not None else None
    included = set.union(*languages)
    scope = dict(
        input_rows=len(rows),
        input_weight=_finite_sum(r.weight for r in rows.values()),
        contributing_rows=sum(map(len, arms.values())),
        contributing_weight=_finite_sum(r.weight for arm in arms.values() for r in arm.values()),
        contributing_languages=len(included),
        excluded={
            reason: dict(
                rows=len(records),
                weight=_finite_sum(r.weight for r in records),
                shared_languages=len(included.intersection(r.language_id for r in records)),
            )
            for reason, records in excluded.items()
        },
    )
    return active, dict(arms=support, shared_languages=shared, weight_scope=scope)


def _bootstrap_frame(left, right, *, fixed=False):
    """Keep both contributions at one address for every aligned original unit."""
    frame = []
    for key in sorted(left.keys() | right.keys(), key=_cluster_key):
        record = dict(unit_key=key)
        if not fixed:
            record["language_id"] = (left.get(key) or right[key]).language_id
        for name, data in (("baseline", left), ("alternative", right)):
            if row := data.get(key):
                if fixed:
                    record[name + "_language_id"] = row.language_id
                record.update(
                    {
                        name + "_value": row.observed_value[1],
                        name + "_weight": row.weight,
                        name + "_group": row.group[1],
                        name + "_observation": row.observation,
                    }
                )
        frame.append(record)
    return frame


def _failed_endpoint(name, estimate):
    if estimate["estimate"] is not None:
        return ""
    arms = estimate["groups"]
    labels = ("reference", "comparison") if len(arms) == 2 else ("sample",)
    absent = [
        label for label, arm in zip(labels, arms, strict=True) if not arm["contributing_units"]
    ]
    return name + "." + ("+".join(absent) if absent else "nonfinite")


def _clustered_bootstrap(
    before,
    after,
    contrast,
    replicates,
    seed,
    confidence_level,
    *,
    fixed_reference,
    keep_draws,
    calculation,
):
    left, a = _endpoint(before, contrast, fixed_reference)
    right, b = _endpoint(after, contrast, fixed_reference)
    endpoints = {"baseline": a, "alternative": b}
    ids = [{r.language_id for r in data.values()} for data in (left, right)]
    contributing = ids[0] | ids[1]
    counts = {
        key: [arm["languages"] for arm in side["arms"] if not arm["fixed"]]
        for key, side in endpoints.items()
    }
    counts["delta"] = counts["baseline"] + counts["alternative"]
    cluster_by_observation = {}
    shared_observations = set()
    for side in (left, right):
        for row in side.values():
            if row.observation is not None:
                cluster = cluster_by_observation.setdefault(row.observation, row.language_id)
                if cluster != row.language_id:
                    shared_observations.add(row.observation)
    result = dict(
        method="paired_language_cluster_percentile",
        references=method_references("bootstrap"),
        requested_replicates=replicates,
        seed=seed,
        confidence_level=confidence_level,
        clusters=len(contributing - {None}),
        observations_across_clusters=len(shared_observations),
        endpoint_clusters={
            name: len(keys - {None}) for name, keys in zip(endpoints, ids, strict=True)
        },
        support=endpoints,
        reference_mode="fixed" if fixed_reference else "resampled" if contrast else None,
    )
    if None in contributing:
        blocked = "missing_language_cluster"
    elif any(left[k].language_id != right[k].language_id for k in left.keys() & right.keys()):
        blocked = "changed_language_cluster"
    elif shared_observations:
        blocked = "observation_across_language_clusters"
    elif not contributing:
        blocked = "insufficient_language_clusters"
    else:
        blocked = None

    estimates = {name: [] for name in counts}
    failures = {name: [] for name in counts}
    if not blocked:
        frame = _bootstrap_frame(left, right)
        plan = draw_units(
            frame,
            unit="language_id",
            quota=len(contributing),
            repeats=replicates,
            seed=seed,
            replacement=True,
            generator="PCG64",
        )
        if calculation is not None:
            calculation["randomness"] = {
                key: plan.design[key] for key in ("generator", "seed", "repeats")
            }
        # The cluster bootstrap samples the union of languages with replacement.
        # It has no stratum allocation. Weight construction belongs to the caller.
        plan.design["references"] = result["references"]
        # A language can have several aligned records. Count its first record
        # only. The whole set of rows travels together on each selection.
        leaders = {u["rows"][0]: u["unit"] for u in plan.units}
        for draw in plan.draws:
            multiplicity = Counter(leaders[i] for i in draw.rows if i in leaders)
            pair = [
                _estimate(rows.values(), contrast, multiplicity, fixed_reference=fixed_reference)
                for rows in (before, after)
            ]
            base, alternative = (outcome["estimate"] for outcome in pair)
            estimates["baseline"].append(base)
            estimates["alternative"].append(alternative)
            estimates["delta"].append(_difference(base, alternative))
            if keep_draws:
                missing = []
                for name, outcome in zip(endpoints, pair, strict=True):
                    failure = _failed_endpoint(name, outcome)
                    failures[name].append(failure)
                    if failure:
                        missing.append(failure)
                failures["delta"].append("|".join(missing) or "delta.nonfinite")
    for name, values in estimates.items():
        diagnostic = resampling_interval(
            values,
            independent_counts=counts[name],
            confidence_level=confidence_level,
            identical=name == "delta" and before == after,
        )
        if blocked:
            diagnostic["interpretation"] = blocked
        result[name] = diagnostic
    if blocked:
        status = blocked
    elif min(counts["delta"]) < 2:
        status = "insufficient_language_clusters"
    elif result["delta"]["successful_replicates"] < 2:
        status = "insufficient_estimable_replicates"
    else:
        status = "estimated" if result["delta"]["interval"] else result["delta"]["interpretation"]
    result["status"] = status
    if keep_draws and not blocked:
        series = {}
        for name, entries in estimates.items():
            series[name] = _estimated_series(
                plan,
                (
                    v if v is not None else why
                    for v, why in zip(entries, failures[name], strict=True)
                ),
            )
        result["trace"] = dict(frame=frame, series=series)
        if fixed_reference:
            ref = _identifier(contrast[0])
            result["trace"]["fixed"] = _bootstrap_frame(
                *(
                    {
                        k: r
                        for k, r in rows.items()
                        if r.group == ref and r.value is not None and r.weight > 0
                    }
                    for rows in (before, after)
                ),
                fixed=True,
            )
    return result


def compare_sensitivity(
    baseline,
    alternatives,
    *,
    target_key,
    statistic="mean",
    category=None,
    empty_string_is_category=False,
    contrast=None,
    bootstrap_replicates=0,
    seed=0,
    confidence_level=0.95,
    fixed_reference=False,
    keep_draws=False,
    keep_calculation=False,
):
    """Compare fixed-target means or fixed-code proportions across scenarios.

    Supply row mappings with unit_key, value, weight and optional language_id,
    group and assignment_key. Use a stable unit identity across reassignments.
    Set empty_string_is_category=True only for a declared empty outcome code.
    A contrast is (reference_group, comparison_group). fixed_reference=True
    conditions on the first group's observed value in each scenario. A
    bootstrap endpoint's support.weight_scope counts the input and contributing
    records before sampling, including a fixed reference. The supplied weights
    are never reallocated after filtering. Shared languages count known IDs
    only and do not establish how the caller originally allocated the weights.
    With keep_draws=True, bootstrap.trace retains the aligned frame and three
    SamplingSeries objects for inspection or export. See docs/sensitivity.md.
    keep_calculation=True retains point contributions for each endpoint.
    Each alternative also records its paired bootstrap settings if sampled.
    """
    if not isinstance(target_key, str) or not target_key:
        raise ValueError("Sensitivity requires a fixed target key")
    _validate_target(statistic, category, contrast, empty_string_is_category)
    category = _native(category)
    if contrast is not None:
        contrast = tuple(map(_native, contrast))
    if type(fixed_reference) is not bool or (fixed_reference and contrast is None):
        raise ValueError("A fixed reference requires an explicit two-arm contrast")
    if type(keep_draws) is not bool or (keep_draws and not bootstrap_replicates):
        raise ValueError("Retaining draws requires a positive bootstrap replicate count")
    if type(keep_calculation) is not bool:
        raise ValueError("Use a boolean to request calculation evidence")
    if type(bootstrap_replicates) is not int or bootstrap_replicates < 0:
        raise ValueError("Bootstrap replicates must be a nonnegative integer")
    if type(seed) is not int or seed < 0:
        raise ValueError("Bootstrap seed must be a nonnegative integer")
    if not isfinite(confidence_level) or not 0 < confidence_level < 1:
        raise ValueError("Bootstrap confidence level must be between zero and one")
    if any(not isinstance(key, str) or not key for key in alternatives):
        raise ValueError("Sensitivity requires named alternatives")

    before = _index_rows(baseline, statistic, category, empty_string_is_category)
    indexed = {
        key: _index_rows(rows, statistic, category, empty_string_is_category)
        for key, rows in sorted(alternatives.items())
    }
    _check_selected_types((before, *indexed.values()), category, contrast)
    proportion = statistic == "proportion"

    def endpoint(rows):
        members = [] if keep_calculation else None
        result = _estimate(rows.values(), contrast, proportion=proportion, members=members)
        if keep_calculation:
            definition = dict(target_key=target_key, name=statistic, weighting="scenario_supplied")
            if proportion:
                definition.update(
                    category=category, empty_string_is_category=empty_string_is_category
                )
            if contrast:
                definition.update(
                    reference=contrast[0],
                    comparison=contrast[1],
                    direction="comparison_minus_reference",
                )
            result["calculation"] = Calculation(statistic=definition, members=members).model_dump(
                mode="json", exclude_none=True
            )
        return result

    baseline_result = endpoint(before)
    comparisons = {}
    for scenario_id, after in indexed.items():
        alternative = endpoint(after)
        support, decomposition = _decompose(
            before,
            after,
            baseline_result["estimate"],
            alternative["estimate"],
            contrast,
            proportion=proportion,
        )
        comparisons[scenario_id] = dict(
            **alternative,
            delta=_difference(baseline_result["estimate"], alternative["estimate"]),
            support=support,
            decomposition=decomposition,
            bootstrap=_clustered_bootstrap(
                before,
                after,
                contrast,
                bootstrap_replicates,
                seed,
                confidence_level,
                fixed_reference=fixed_reference,
                keep_draws=keep_draws,
                calculation=alternative.get("calculation"),
            )
            if bootstrap_replicates
            else None,
        )
        if keep_calculation and (boot := comparisons[scenario_id]["bootstrap"]):
            alternative["calculation"]["interval"] = {
                key: boot[key] for key in ("method", "reference_mode", "confidence_level")
            }
        if keep_draws and (trace := comparisons[scenario_id]["bootstrap"].get("trace")):
            item = comparisons[scenario_id]
            boot = item["bootstrap"]
            fixed = _frame_binding(trace["fixed"]) if "fixed" in trace else None
            for key, series in trace["series"].items():
                if "fixed" in trace:
                    series.design["fixed_rows"] = trace["fixed"]
                    series.design["fixed_frame"] = fixed
                observed = {
                    "baseline": baseline_result["estimate"],
                    "alternative": alternative["estimate"],
                    "delta": item["delta"],
                }[key]
                series.design["inference"] = dict(
                    statistic=statistic,
                    category=category,
                    contrast=contrast,
                    target_key=target_key,
                    endpoint=key,
                    observed=observed,
                    confidence_level=confidence_level,
                    reference_mode=boot["reference_mode"],
                    support=boot["support"] if key == "delta" else {key: boot["support"][key]},
                    **boot[key],
                )
    return dict(
        estimand=dict(
            target_key=target_key,
            statistic=statistic,
            category=category,
            **({"empty_string_is_category": True} if empty_string_is_category else {}),
            contrast=(
                dict(reference_group=contrast[0], comparison_group=contrast[1])
                if contrast is not None
                else None
            ),
            weighting="scenario_supplied",
            delta_direction="alternative_minus_baseline",
        ),
        baseline=baseline_result,
        alternatives=comparisons,
    )
