"""Shared current family-root / adopted society-Area query semantics."""

from collections import Counter

from grammosaic.data.samples.frozen_review_types import GroupOption


def group_options(context, language_keys, society_keys):
    result = []
    for dimension, role, keys in (
        ("family_roots", "language", language_keys),
        ("society_areas", "society", society_keys),
    ):
        counts, labels = Counter(), {}
        for key in keys:
            obj = context[key]
            if role == "language":
                value = obj["classification"].get("language_classification_root_code")
                label = obj["classification"].get("language_classification_root_name")
            else:
                value = obj["area"].get("area")
                label = value
            if value is not None:
                counts[value] += 1
                labels[value] = label
        result.extend(
            GroupOption(key=k, label=labels[k], dimension=dimension, role=role, catalog_members=n)
            for k, n in sorted(counts.items())
        )
    return result


def unknown_groups(scope, options):
    dimensions = {
        "family_roots": "family_roots",
        "society_areas": "society_areas",
        "excluded_family_roots": "family_roots",
        "excluded_society_areas": "society_areas",
    }
    return {
        name: sorted(
            set(getattr(scope, name) or ())
            - {"__unknown__", *(o.key for o in options if o.dimension == dimension)}
        )
        for name, dimension in dimensions.items()
        if getattr(scope, name) is not None
    }


def within_groups(scope, family, area, glottocode=None):
    family = family if family is not None else "__unknown__"
    area = area if area is not None else "__unknown__"
    return (
        (scope.family_roots is None or family in scope.family_roots)
        and (scope.society_areas is None or area in scope.society_areas)
        and family not in (scope.excluded_family_roots or ())
        and area not in (scope.excluded_society_areas or ())
        and (
            scope.glottocodes is None
            or glottocode in scope.glottocodes
            or (family == "__unknown__" and "__unknown__" in scope.glottocodes)
        )
    )
