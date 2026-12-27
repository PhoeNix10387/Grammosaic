"""Descriptive reads of unique original values and installed fixed correspondences."""

from collections import Counter, defaultdict

from research_methods.descriptive import weighted_contingency, weighted_distribution

from grammosaic.data.exploration.coverage import grouped_coverage
from grammosaic.data.exploration.formation import pair_coverage
from grammosaic.data.exploration.measurement_reading import display_codes, numeric_definition
from grammosaic.data.exploration.sampling import (
    object_source,
    reason,
    sample_variables,
    select_sample,
)
from grammosaic.data.exploration.types import (
    CommonLanguageCategories,
    DescriptiveDistribution,
    DescriptiveSummary,
    MissingCauseGroup,
)


def distribution(
    card, rows, excluded=0, reasons=None, measurement=None, interpretations=(), column_id=None
):
    measurement = measurement or card
    kind = (
        "continuous"
        if numeric_definition(measurement, interpretations)
        else "ordinal"
        if measurement.value_domain.declared_scale == "ordinal"
        else "nominal"
    )
    order = measurement.value_domain.category_order
    if kind != "continuous":
        rows = list(rows)
        display_codes((v for v, _ in rows), measurement.id)
        display_codes((c.code for c in measurement.value_domain.categories), measurement.id)
        rows = [(str(v), w) for v, w in rows]
        if order is not None:
            order = list(map(str, order))
    summary = weighted_distribution(
        kind,
        rows,
        category_labels={str(c.code): c.label for c in measurement.value_domain.categories},
        display_order=[str(c.code) for c in measurement.value_domain.categories],
        category_order=order,
    )
    return DescriptiveDistribution(
        variable_id=card.id,
        column_id=column_id or card.id,
        excluded_units=excluded,
        exclusion_reasons=reasons or {},
        **summary,
    )


def _common_language_categories(variable, points, rows, variable_id):
    # A cross-source sample's language_key may be a Glottocode or the matching
    # anchor. Use the original record bound to this variable on each complete link.
    codes_by_language = {
        point["object_keys"][variable]: str(point["values"][variable]) for point in points
    }
    family_codes = defaultdict(set)
    unassigned = 0
    for key, code in codes_by_language.items():
        root = rows[key][0].family_root
        if root is None:
            unassigned += 1
        else:
            family_codes[root].add(code)
    mixed_roots = sorted(root for root, codes in family_codes.items() if len(codes) > 1)
    return CommonLanguageCategories(
        variable_id=variable_id,
        column_id=variable,
        language_counts_by_code=dict(sorted(Counter(codes_by_language.values()).items())),
        named_families_with_one_code=len(family_codes) - len(mixed_roots),
        named_families_with_multiple_codes=len(mixed_roots),
        mixed_family_roots=mixed_roots,
        unassigned_languages=unassigned,
    )


def original_distributions(variables, observations, selected):
    """Count each original once per displayed column, independent of link multiplicity."""
    by_id = {variable.column_id: variable for variable in variables}
    measurements = {identity: variable.measurement for identity, variable in by_id.items()}
    rows = {v: defaultdict(list) for v in by_id}
    for observation in observations:
        rows[observation.column_id][observation.object_key].append(observation)
    singles = []
    for v in selected:
        reasons = Counter(reason(r) for r in rows[v].values())
        valid = [(r[0].value, 1.0) for r in rows[v].values() if reason(r) == "usable"]
        singles.append(
            distribution(
                measurements[v],
                valid,
                sum(reasons.values()) - reasons["usable"],
                {k: n for k, n in reasons.items() if k != "usable"},
                measurement=measurements.get(v),
                column_id=v,
                interpretations=by_id[v].adopted_interpretations or [by_id[v].interpretation],
            )
        )
    return singles, rows


def describe(variables, observations, query, assets, *, sample=None):
    by_id = {variable.column_id: variable for variable in variables}
    measurements = {identity: variable.measurement for identity, variable in by_id.items()}

    def is_numeric(identifier):
        return numeric_definition(
            measurements[identifier],
            by_id[identifier].adopted_interpretations or [by_id[identifier].interpretation],
        )

    selected = query.column_ids or query.variables
    required = sample_variables(query)
    singles, rows = original_distributions(variables, observations, selected)
    sample = sample if sample is not None else select_sample(
        variables,
        observations,
        required,
        assets,
        society_collection_id=query.society_collection_id,
        matching_language_source=query.matching_language_source,
    )
    points = sample["members"]
    languages = [v for v in required if by_id[v].unit == "original_language_record"]
    societies = [v for v in required if by_id[v].unit == "original_society_record"]
    conditions = [
        "Single-variable distributions use each variable's own unique usable original records.",
        "Pair and common-sample summaries require all sample_variables to be uniquely usable.",
        "Declared ordinal source measurements retain category counts without cumulative "
        "proportions until an explicit scientific category order is available.",
        "Quantiles use the weighted inverse empirical CDF without interpolation; "
        "standard deviation describes the weighted population (no inferential correction).",
        "Family composition uses unique languages for language descriptions and source "
        "society language annotations for society-only descriptions; unknown roots stay unknown.",
        "Area composition uses installed society assignments; unknown Areas stay unknown.",
        "Common language category counts use each measurement's codes and count each original "
        "language once. Family variation uses only observed codes within assigned roots.",
    ]
    pair = None
    if len(selected) == 2:
        a, b = selected
        continuous = [v for v in selected if is_numeric(v)]
        pair = dict(
            variables=[by_id[v].variable_id for v in selected], column_ids=selected, points=points
        )
        if not continuous:
            pair["kind"] = "category_category"
            pair["cells"] = weighted_contingency(
                [(str(p["values"][a]), str(p["values"][b]), p["weight"]) for p in points],
                row_order=[c.code for c in singles[0].categories],
                column_order=[c.code for c in singles[1].categories],
            )
        elif len(continuous) == 1:
            pair["kind"] = "category_continuous"
            numeric = continuous[0]
            category = b if numeric == a else a
            groups = defaultdict(list)
            for p in points:
                groups[str(p["values"][category])].append((p["values"][numeric], p["weight"]))
            pair["groups"] = [
                dict(
                    category=k,
                    distribution=distribution(
                        measurements[numeric],
                        values,
                        measurement=measurements.get(numeric),
                        column_id=numeric,
                        interpretations=by_id[numeric].adopted_interpretations
                        or [by_id[numeric].interpretation],
                    ),
                )
                for k, values in sorted(groups.items())
            ]
        else:
            pair["kind"] = "continuous_continuous"
    originals_by_key = {o.object_key: o for o in observations}
    family_weights = defaultdict(float)
    family_units = defaultdict(set)
    family_variable = (
        next(
            v
            for v in languages
            if object_source(by_id[v], observations) == sample["matching"]["language_source"]
        )
        if sample["matching"]
        else (languages or societies)[0]
    )
    for point in points:
        # Family counts use unique language identities for language descriptions;
        # society-only descriptions count original societies' published annotations.
        original = originals_by_key[point["object_keys"][family_variable]]
        family = (original.family_root, original.family_name)
        family_weights[family] += point["weight"]
        family_units[family].add(point["language_key"] if languages else point["society_key"])
    area_weights = defaultdict(float)
    area_units = defaultdict(set)
    if societies:
        for point in points:
            original = originals_by_key[point["object_keys"][societies[0]]]
            area_weights[original.society_area] += point["weight"]
            area_units[original.society_area].add(original.object_key)
    summary = DescriptiveSummary(
        area_composition=[
            dict(area=a, units=len(area_units[a]), weight=w)
            for a, w in sorted(area_weights.items(), key=lambda item: item[0] or "")
        ],
        common_language_categories=[
            _common_language_categories(v, points, rows[v], by_id[v].variable_id)
            for v in languages
            if not is_numeric(v)
        ],
        variables=singles,
        sample_variables=sample["sample_variables"],
        sample_column_ids=sample["sample_column_ids"],
        matching=sample["matching"],
        basis=sample["basis"],
        candidate_unit=sample["candidate_unit"],
        pair_coverage=pair_coverage(sample),
        missing_pattern_unit=sample["missing_pattern_unit"],
        sample_sites=sample["sample_sites"],
        grouped_coverage=grouped_coverage(
            observations,
            sample["sample_sites"],
            required,
            language_variables=languages,
            measurement_ids={v: by_id[v].variable_id for v in required},
        ),
        common_member_keys=sample["common_member_keys"],
        **sample["counts"],
        family_composition=[
            dict(root=k[0], name=k[1], units=len(family_units[k]), weight=w)
            for k, w in sorted(family_weights.items(), key=lambda item: item[0][0] or "")
        ],
        missing_patterns=sample["missing_patterns"],
        pair=pair,
        conditions=conditions,
    )

    attach_missing_causes(summary, observations)
    return summary


def attach_missing_causes(summary, observations):
    """Partition the existing sites using reasons actually recorded for failed measurements."""
    from grammosaic.data.exploration.missing_records import (
        missing_cause_lookup,
        missing_site_causes,
    )
    from grammosaic.data.exploration.observation_evidence import site_exclusions

    if not summary.missing_patterns:
        return
    details = missing_cause_lookup(observations)
    columns = set(summary.sample_column_ids or summary.sample_variables)
    by_object = defaultdict(list)
    for row in observations:
        if row.column_id in columns:
            by_object[row.object_key].append(row)
    groups = defaultdict(Counter)
    extras = defaultdict(lambda: defaultdict(Counter))
    for site in summary.sample_sites:
        if not site.reasons:
            continue
        pattern_key = tuple(sorted(site.reasons.items()))
        detail = missing_site_causes(site, details)
        groups[pattern_key][tuple(sorted(detail.items()))] += 1
        by_column = defaultdict(list)
        for key in site.object_keys:
            for row in by_object[key]:
                by_column[row.column_id].append(row)
        additional = {
            (column, reason) for column, reason, _ in site_exclusions(site, by_column)
            if reason != site.reasons.get(column)
        }
        for column, cause in additional:
            extras[pattern_key][column][cause] += 1
    for pattern in summary.missing_patterns:
        pattern_key = tuple(sorted(pattern.reasons.items()))
        counts = groups[pattern_key]
        if pattern_key in extras and sum(counts.values()) == pattern.units:
            pattern.additional_exclusions = {
                col: dict(values) for col, values in extras[pattern_key].items()
            }
        if any(counts) and sum(counts.values()) == pattern.units:
            pattern.cause_groups = [
                MissingCauseGroup(reasons=dict(signature), units=n)
                for signature, n in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            ]
