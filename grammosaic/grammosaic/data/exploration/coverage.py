"""Grouped coverage projected only from original context and inspected sample sites."""

from collections import defaultdict

from grammosaic.data.exploration.sampling import UNRESOLVED_REASONS
from grammosaic.data.exploration.types import CoverageDimension


def grouped_coverage(
    observations, sample_sites, sample_variables, *, language_variables, measurement_ids=None
):
    """Project complete populations before pagination; never match or read assets.

    Site indices refer to the caller's unchanged sample_sites. Counts use actual
    languages (family) or societies (Area), not links, observations or Glottocodes.
    A language's variable may be available at any one connection, but its common
    availability must be supported by one complete connection. Indices retain only
    connections supporting the aggregate state, so selection cannot invent support.
    The same function serves live descriptions and complete saved exploration reads.
    """
    variables = set(sample_variables)
    originals = {o.object_key: o for o in observations if o.column_id in variables}
    has_languages = bool(set(language_variables) & variables)
    sites = [s.model_dump() if hasattr(s, "model_dump") else s for s in sample_sites]
    dimensions = []
    for dimension in ("family", "area"):
        groups = defaultdict(lambda: defaultdict(list))
        labels = {}
        for index, site in enumerate(sites):
            domain = (
                "original_language_record"
                if dimension == "family" and has_languages
                else "original_society_record"
            )
            context = next(
                (
                    originals[k]
                    for k in site["object_keys"]
                    if k in originals
                    and originals[k].column_id in variables
                    and originals[k].unit == domain
                ),
                None,
            )
            if context is None:
                continue
            identity = (
                site["language_key"]
                if domain == "original_language_record"
                else site["society_key"]
            )
            if identity is None:
                continue
            key = context.family_root if dimension == "family" else context.society_area
            labels[key] = (
                (context.family_name or key or "未知语系")
                if dimension == "family"
                else (key or "未知 Area")
            )
            groups[key][identity].append(index)
        if dimension == "area" and not groups:
            continue
        rows = []
        for key in sorted(groups, key=lambda k: (k is None, k or "")):
            members = groups[key]
            cells = []
            for variable in [*sample_variables, None]:
                buckets = {
                    state: []
                    for state in ("usable", "unavailable", "unresolved", "excluded_by_selection")
                }
                counts = dict.fromkeys(buckets, 0)
                for indices in members.values():
                    states = {}
                    for index in indices:
                        site = sites[index]
                        if variable is None:
                            value = site["common_usable"]
                            state = (
                                "usable"
                                if value is True
                                else "unresolved"
                                if value is None
                                else "excluded_by_selection"
                                if site["reasons"]
                                and all(
                                    why == "outside_category_selection"
                                    for why in site["reasons"].values()
                                )
                                else "unavailable"
                            )
                        else:
                            why = site["reasons"].get(variable, "usable")
                            state = (
                                "usable"
                                if why == "usable"
                                else "unresolved"
                                if why in UNRESOLVED_REASONS
                                else "excluded_by_selection"
                                if why == "outside_category_selection"
                                else "unavailable"
                            )
                        states[index] = state
                    state = next(
                        s
                        for s in ("usable", "unresolved", "unavailable", "excluded_by_selection")
                        if s in states.values()
                    )
                    counts[state] += 1
                    buckets[state].extend(i for i, s in states.items() if s == state)
                cells.append(
                    dict(
                        column_id=variable,
                        variable_id=(measurement_ids or {}).get(variable, variable),
                        **{s + "_count": n for s, n in counts.items()},
                        **{s + "_site_indices": sorted(v) for s, v in buckets.items()},
                    )
                )
            rows.append(
                dict(
                    key=key,
                    label=labels[key],
                    candidate_count=len(members),
                    common_count=cells[-1]["usable_count"],
                    candidate_site_indices=sorted(
                        i for indices in members.values() for i in indices
                    ),
                    cells=cells,
                )
            )
        dimensions.append(
            CoverageDimension(
                dimension=dimension,
                unit="language" if dimension == "family" and has_languages else "society",
                rows=rows,
            )
        )
    return dimensions
