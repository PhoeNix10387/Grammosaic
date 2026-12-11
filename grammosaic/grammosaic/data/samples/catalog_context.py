"""Retained catalog format version and descriptive coverage counts."""

from collections import Counter

from research_data.source_catalog import MEASUREMENT_SOURCES

CATALOG_CONTEXT_VERSION = "catalog-context-v1"


def catalog_coverage(rows):
    scopes = {
        source: [row for row in rows if row["source"] == source]
        for source in MEASUREMENT_SOURCES
    }
    scopes["wals_members"] = [row for row in scopes["wals"] if not row["catalog_background"]]
    scopes["wals_background"] = [row for row in scopes["wals"] if row["catalog_background"]]
    scopes["ea"] = [
        row for row in scopes["dplace"] if row["society_collection_id"] == "dplace-dataset-ea"
    ]
    return {
        name: dict(
            objects=len(scope),
            native_point_states=dict(Counter(row["native_point"]["state"] for row in scope)),
            analysis_point_methods=dict(Counter(row["analysis_point"]["method"] for row in scope)),
            point_review_candidates=sum(row["point_review_candidate"] is not None for row in scope),
            area_states=dict(Counter(row["area"]["state"] for row in scope)),
            classifications=dict(
                Counter(row["classification"]["language_classification_state"] for row in scope)
            ),
            exact_tree_states=dict(
                Counter(row["exact_tree"]["language_edge_mapping_state"] for row in scope)
            ),
            phylogeny_kinds=dict(Counter(row["phylogeny"]["kind"] for row in scope)),
            phylogeny_reference_types=dict(
                Counter(
                    (row["phylogeny"]["reference_id"] or "catalog_background").split(":", 1)[0]
                    for row in scope
                )
            ),
        )
        for name, scope in scopes.items()
    }
