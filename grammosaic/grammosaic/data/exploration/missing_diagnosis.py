"""Compare membership in the exact saved exploration candidate population."""

from collections import Counter, defaultdict

from grammosaic.data.exploration.observation_evidence import (
    excluded_by_categories,
    in_measurement_domain,
    site_exclusions,
)
from grammosaic.data.observation_units import LANGUAGE, SOCIETY
from grammosaic.errors import InvalidInputError

OUTSIDE_BASE = {
    "not_applicable",
    "outside_category_selection",
    "outside_material_scope",
    "outside_saved_measurement_scope",
    "fixed_language_outside_scope",
    "fixed_society_outside_scope",
}


def _counts(states):
    # A clustered endpoint is included if at least one eligible candidate is
    # complete. The mixed count exposes endpoints that also have eligible losses.
    included = sum("included" in state for state in states.values())
    eligible = sum(bool({"included", "not_included"} & state) for state in states.values())
    return dict(
        candidates=len(states),
        eligible=eligible,
        included=included,
        not_included=eligible - included,
        outside_eligible_base=len(states) - eligible,
        mixed=sum({"included", "not_included"} <= state for state in states.values()),
        selected=sum("selected" in state for state in states.values()),
        selected_eligible=sum("selected_eligible" in state for state in states.values()),
        selected_not_included=sum(
            "selected_eligible" in state and "included" not in state for state in states.values()
        ),
    )


def _category(rows, dimension):
    if dimension == "family":
        values = {(row.family_root, row.family_name) for row in rows if row.family_root}
        keys = {key for key, _ in values}
        if len(keys) == 1:
            key = next(iter(keys))
            return key, min((name for _, name in values if name), default=key)
    else:
        areas = {row.society_area for row in rows if row.society_area}
        if len(areas) == 1:
            area = next(iter(areas))
            return area, area
    return None, "未知语系" if dimension == "family" else "未知地区"


def _site_identity(site):
    return site.language_key, site.society_key


def pattern_comparison(exploration, scope, matched):
    """Keep a browsed denominator separate from membership and the eligible base.

    One entry is one original, even when several observations support it. A
    pattern can be outside the user's new denominator and still be inspected.
    A paired sample has two endpoint units, so a single-object base cannot
    silently be applied to that sample.
    """
    summary = exploration.descriptive
    ids = set(summary.sample_column_ids or summary.sample_variables)
    if summary.basis == "language_equal_paired" or (
        scope.base == "column" and scope.column_id not in ids
    ):
        raise InvalidInputError("无法在这份样本中定位所选的参照范围。")
    group = scope.group
    population = summary.sample_sites
    if group:
        if group.dimension in ("family", "area"):
            record = next((
                row for dimension in summary.grouped_coverage
                if dimension.dimension == group.dimension
                for row in dimension.rows if row.key == group.key
            ), None)
            if record is None:
                raise InvalidInputError("原分组在当前样本中不存在。")
            population = [population[index] for index in record.candidate_site_indices]
        else:
            published = defaultdict(set)
            for row in exploration.observations:
                if row.column_id in ids and group.dimension in row.source_groups:
                    published[row.object_key].add(row.source_groups[group.dimension])
            if not published:
                raise InvalidInputError("此来源没有提供所选分组。")

            def group_key(site):
                values = set().union(*(published.get(k, ()) for k in site.object_keys))
                return next(iter(values)) if len(values) == 1 else None

            population = [site for site in population if group_key(site) == group.key]

    def in_base(site):
        if scope.base == "any":
            return any(c not in site.reasons for c in ids)
        return scope.base == "all" or scope.column_id not in site.reasons

    members = {_site_identity(site) for site in population}
    selected = [site for site in matched if _site_identity(site) in members]
    base = [site for site in population if in_base(site)]
    return selected, {
        **scope.model_dump(),
        "unit": summary.candidate_unit,
        "denominator": len(base),
        "joint_in_base": sum(site.common_usable is True for site in base),
        "selected_in_base": sum(in_base(site) for site in selected),
        "selected_in_group": len(selected),
        "pattern_in_all_groups": len(matched),
    }


def diagnose_missing_pattern(exploration, reasons, *, sites=None):
    """Return a compact diagnosis over the saved, unpaginated exploration.

    Compare complete and incomplete candidates on the same eligible base:
    candidates with no recorded scope or structural exclusion. An unobserved
    value or absent fixed pair is insufficient evidence of inapplicability.
    A clustered language or society counts once per group. Source rows identify
    measurement sources represented on that endpoint, so their groups can overlap.
    """
    summary = exploration.descriptive
    if (
        exploration.has_more
        or exploration.offset
        or len(exploration.observations) != exploration.total
    ):
        raise InvalidInputError("Missingness diagnosis requires the full saved exploration.")
    exact = {
        _site_identity(site)
        for site in summary.sample_sites
        if (site.reasons == reasons if reasons else site.common_usable is True)
    }
    if reasons and not exact:
        raise InvalidInputError("Unknown exact missing pattern in the saved exploration.")
    selected = exact if sites is None else {_site_identity(site) for site in sites}
    if not selected <= exact:
        raise InvalidInputError("Selected sites do not belong to the exact missing pattern.")
    columns = set(summary.sample_column_ids or summary.sample_variables)
    originals = defaultdict(list)
    for row in exploration.observations:
        if row.column_id in columns:
            originals[row.object_key].append(row)
    overall = {unit: defaultdict(set) for unit in ("candidate", "language", "society")}
    groups = defaultdict(lambda: defaultdict(set))
    labels = {}
    causes = Counter()
    overlap = Counter()
    origins = {
        "family": "Root of the saved Glottolog classification path.",
        "area": "Saved geographic Area assignment for the original endpoint.",
        "source": "Measurement source and version recorded on the endpoint's observations.",
    }
    for condition in getattr(exploration, "conditions", ()):
        if condition.startswith("observations.family_root: "):
            origins["family"] = condition.removeprefix("observations.family_root: ")
        elif condition.startswith("observations.society_area: "):
            origins["area"] = condition.removeprefix("observations.society_area: ")
    for site in summary.sample_sites:
        identity = _site_identity(site)
        rows = [row for key in site.object_keys for row in originals[key]]
        by_column = defaultdict(list)
        for row in rows:
            by_column[row.column_id].append(row)
        eligible = not OUTSIDE_BASE.intersection(site.reasons.values()) and not any(
            not any(in_measurement_domain(row) and not excluded_by_categories(row) for row in items)
            for items in by_column.values()
        )
        state = set()
        if eligible:
            state.add("included" if site.common_usable is True else "not_included")
        if identity in selected:
            state.add("selected")
            if eligible:
                state.add("selected_eligible")
            details = site_exclusions(site, by_column) if reasons else set()
            causes.update(details)
            overlap[
                len({(reason, detail) for _, reason, detail in details}),
                len({(column, reason, detail) for column, reason, detail in details}),
            ] += 1
        overall["candidate"][identity].update(state)
        for unit, domain, key in (
            ("language", LANGUAGE, site.language_key),
            ("society", SOCIETY, site.society_key),
        ):
            context = [row for row in rows if row.unit == domain]
            if key is None or not context:
                continue
            overall[unit][key].update(state)
            anchor = [row for row in context if row.object_key == key] or context
            categories = [
                (dimension, group_key, label)
                for dimension in ("family", "area")
                for group_key, label in [_category(anchor, dimension)]
            ]
            for source, version in {(row.source, row.source_version) for row in context}:
                categories.append(
                    ("source", (source, version), " ".join(filter(None, (source, version))))
                )
            for dimension, group_key, label in categories:
                group = (dimension, unit, group_key)
                labels[group] = label
                groups[group][key].update(state)

    return dict(
        pattern=dict(reasons),
        sample_column_ids=list(summary.sample_column_ids or summary.sample_variables),
        candidate_unit=summary.candidate_unit,
        basis=summary.basis,
        counts={unit: _counts(states) for unit, states in overall.items()},
        causes=[
            dict(
                column_id=None if column == "__link__" else column,
                reason=reason,
                detail=detail,
                candidates=count,
            )
            for (column, reason, detail), count in sorted(
                causes.items(), key=lambda item: (item[0][0], item[0][1], item[0][2] or "")
            )
        ],
        cause_overlap=[
            dict(distinct_causes=number, column_causes=cells, candidates=count)
            for (number, cells), count in sorted(overlap.items())
        ],
        distribution_origins=origins,
        distributions=[
            dict(
                dimension=dimension,
                unit=unit,
                key=key if dimension != "source" else key[0],
                source_version=key[1] if dimension == "source" else None,
                label=labels[dimension, unit, key],
                **_counts(states),
            )
            for (dimension, unit, key), states in sorted(
                groups.items(), key=lambda item: (*item[0][:2], item[0][2] is None, str(item[0][2]))
            )
        ],
    )
