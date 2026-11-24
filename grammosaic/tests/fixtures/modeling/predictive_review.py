"""Deterministic shared-language predictive summary example."""

from research_methods.models.binary.predictive import summarize_predictive_review
from research_methods.models.binary.predictive_types import LANGUAGE_BERNOULLI_REPLICATION_LAW


def request(**overrides):
    rows = [
        dict(
            language_object_key="b",
            society_object_key="s1",
            weight=0.5,
            y=1,
            family_root="f",
            society_area_label="A",
            source={"id": "original"},
        ),
        dict(
            language_object_key="b",
            society_object_key="s2",
            weight=0.5,
            y=1,
            family_root="f",
            society_area_label="B",
        ),
        dict(
            language_object_key="a",
            society_object_key="s3",
            weight=1.0,
            y=0,
            family_root=None,
            society_area_label="A",
        ),
    ]
    values = dict(
        kind="posterior",
        input_id="frozen-input",
        result_id="original-result",
        contributions=rows,
        probability_draws=[[0.5, 0.5, 0.0], [0.3, 0.3, 1.0]],
        replication_law=LANGUAGE_BERNOULLI_REPLICATION_LAW,
        replication_version="v1",
        components=["fixed", "phylogeny", "space"],
        seed=42,
        draw_count=2,
        replicated_language_y=[[0, 1], [1, 0]],
        nominal_terms={"x": ["one", "two", "one"]},
        provenance={"original_spec": "bound-v3"},
    )
    values.update(overrides)
    return summarize_predictive_review(**values)
