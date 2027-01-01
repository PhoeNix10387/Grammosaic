"""Grouped coverage projected only from original context and inspected sample sites."""

from collections import Counter, defaultdict

from grammosaic.data.exploration.sampling import UNRESOLVED_REASONS, has_source_record
from grammosaic.data.exploration.types import CoverageDimension, ExplorationCoverage


def coverage(rows):
    """Count source rows and their distinct objects before category selection."""
    groups = defaultdict(list)
    for row in rows:
        groups[row.object_key].append(row)
    counts = Counter()
    for originals in groups.values():
        row = originals[0]
        records = sum(has_source_record(r) for r in originals)
        usable = any(r.status == "usable" for r in originals)
        counts.update(
            dict(
                units=1,
                observed_units=records > 0,
                unobserved_units=records == 0,
                units_with_usable_value=usable,
                units_without_usable_value=not usable,
                single_usable_units=len(originals) == 1 and usable,
                multiple_observation_units=records > 1,
                observation_records=records,
                missing_glottocode_units=row.glottocode is None,
                missing_classification_units=row.family_root is None,
                missing_location_units=row.latitude is None or row.longitude is None,
            )
        )
    return ExplorationCoverage(
        **{k: counts[k] for k in ExplorationCoverage.model_fields if k != "status_counts"},
        status_counts=dict(Counter(r.status for r in rows)),
    )


def endpoint_category(rows, identity, dimension):
    """Use the actual endpoint, or the agreed annotation for a cross-source identity."""
    anchor = [row for row in rows if row.object_key == identity] or rows
    if dimension == "family":
        roots = {row.family_root for row in anchor if row.family_root}
        if len(roots) == 1:
            root = next(iter(roots))
            labels = (r.family_name for r in anchor if r.family_root == root and r.family_name)
            return root, min(labels, default=None)
    else:
        areas = {row.society_area for row in anchor if row.society_area}
        if len(areas) == 1:
            area = next(iter(areas))
            return area, area
    return None, None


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
    originals = defaultdict(list)
    for observation in observations:
        if observation.column_id in variables:
            originals[observation.object_key].append(observation)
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
            context = [
                row for k in site["object_keys"] for row in originals[k] if row.unit == domain
            ]
            identity = (
                site["language_key"]
                if domain == "original_language_record"
                else site["society_key"]
            )
            if identity is None or not context:
                continue
            key, label = endpoint_category(context, identity, dimension)
            if label and (key not in labels or label < labels[key]):
                labels[key] = label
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
                    label=labels.get(key) or key or (
                        "未知语系" if dimension == "family" else "未知地区"
                    ),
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
