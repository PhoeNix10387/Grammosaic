"""Saved foundation BM keeps root paths, graft lengths and distinct effects."""

import numpy as np
import pytest
from research_methods.dependence.phylogeny import (
    basis_covariance,
    foundation_bm_branch_basis,
)


def payload():
    return dict(
        nodes=[
            dict(node_id="root", parent_id=None, branch_length=None),
            dict(node_id="stem", parent_id="root", branch_length="2"),
            dict(node_id="a", parent_id="stem", branch_length="3"),
            dict(node_id="b", parent_id="stem", branch_length="5"),
            dict(node_id="new", parent_id="stem", branch_length="4", synthetic=True),
        ],
        leaves=[
            dict(node_id=n, reference_id=r)
            for n, r in [("a", "arbitrary-tip"), ("b", "another-tip"), ("new", "arbitrary-graft")]
        ],
        group_references=[dict(reference_id="group-x", kind="group")],
        independent_references=[dict(reference_id="independent-x", kind="independent")],
    )


def test_saved_paths_grafts_shared_references_and_separate_effects():
    refs = [
        "arbitrary-tip",
        "arbitrary-tip",
        "another-tip",
        "arbitrary-graft",
        "arbitrary-graft",
        "group-x",
        "group-x",
        "independent-x",
        "independent-x",
    ]
    rows = [dict(phylogeny_reference_id=r) for r in refs]
    basis = foundation_bm_branch_basis(payload(), rows)
    cov = basis_covariance(basis)
    assert np.diag(cov) == pytest.approx(np.ones(len(rows)))
    assert cov[0, 1] == pytest.approx(1)
    assert cov[3, 4] == pytest.approx(1)
    assert cov[0, 2] == pytest.approx(2 / np.sqrt(5 * 7))
    assert cov[0, 3] == pytest.approx(2 / np.sqrt(5 * 6))
    assert cov[5, 6] == pytest.approx(1)
    assert cov[7, 8] == pytest.approx(1)
    assert cov[0, 5] == cov[5, 7] == cov[0, 7] == 0
    assert basis["added_branches"] == 1
    sub = foundation_bm_branch_basis(payload(), [rows[3], rows[0]])
    assert basis_covariance(sub) == pytest.approx(cov[np.ix_([3, 0], [3, 0])])


def test_group_only_has_no_tree_or_fake_branches():
    saved = dict(
        nodes=[],
        leaves=[],
        group_references=[dict(reference_id="x", kind="group")],
        independent_references=[],
    )
    basis = foundation_bm_branch_basis(saved, [dict(phylogeny_reference_id="x")])
    assert basis_covariance(basis) == pytest.approx(np.ones((1, 1)))
    assert basis["added_branches"] == 0


@pytest.mark.parametrize("length", ["-1", "nan", "inf"])
def test_invalid_saved_length_is_rejected(length):
    saved = payload()
    saved["nodes"][2]["branch_length"] = length
    with pytest.raises(ValueError, match="branch length"):
        foundation_bm_branch_basis(saved, [dict(phylogeny_reference_id="arbitrary-tip")])


def test_saved_foundation_resources_build_without_current_tree_or_classification(tmp_path):
    from pathlib import Path

    from grammosaic.data.samples.foundation_context import freeze_foundation_context
    from grammosaic.data.sources.connections import FoundationConnections
    from grammosaic.modeling.methods.relationship_runtime import build_phylogeny

    root = Path(__file__).resolve().parents[3] / "research-data"
    if not (root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation associations unavailable")
    connections = FoundationConnections(root)
    refs = connections.references()
    selected = [
        next(r for r in refs if r["kind"] == kind)
        for kind in ("exact_leaf", "grafted_leaf", "group", "independent")
    ]
    ids = [r["reference_id"] for r in selected]
    frozen = freeze_foundation_context(
        tmp_path / "context",
        objects=[dict(object_key=str(i), classification={}) for i in range(4)],
        sources={},
        references=selected,
        phylogeny=connections.phylogeny(ids),
        classification_nodes=[],
        provenance={},
    )
    rows = [dict(language_object_key=str(i), phylogeny_reference_id=r) for i, r in enumerate(ids)]
    # No live resource object is provided: the saved context contains every path.
    basis, families = build_phylogeny(frozen, rows)
    assert families == dict.fromkeys(["0", "1", "2", "3"])
    assert np.diag(basis_covariance(basis)) == pytest.approx(np.ones(4))
    assert basis["added_branches"] == 1


def test_predictive_distance_includes_grafts_by_saved_kind_without_prefix_inference():
    from tests.fixtures.modeling.predictive_review import request

    rows = [dict(r) for r in request().contributions]
    for row in rows:
        kind = "grafted_leaf" if row["language_object_key"] == "b" else "exact_leaf"
        row.update(
            phylogeny_reference_id="arbitrary-" + row["language_object_key"],
            phylogeny_reference_kind=kind,
            language_phylogeny=dict(
                match_kind=(
                    "parent_language_reference" if kind == "grafted_leaf" else "exact_leaf"
                )
            ),
        )
    check = next(
        c
        for c in request(
            contributions=rows, phylogeny_basis=np.array([[1.0, 0], [1.0, 0], [0.0, 1.0]])
        ).checks
        if c.kind == "phylogenetic_disagreement"
    )
    assert check.status == "available"
    assert check.support["eligible_language_count"] == 2
    assert check.support["borrowed_language_count"] == 1
    assert check.support["grafted_language_count"] == 1
