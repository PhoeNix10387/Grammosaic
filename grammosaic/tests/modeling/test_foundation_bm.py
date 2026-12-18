"""Cross-package check of real reference kinds, independently of application state."""

import json

import numpy as np
import pytest
from research_methods.dependence.phylogeny import basis_covariance, foundation_bm_branch_basis


def test_saved_foundation_resources_build_without_current_tree_or_classification(
    tmp_path, public_data_root
):
    from grammosaic.data.sources.connections import FoundationConnections

    root = public_data_root
    if not (root / "associations/language-society/prepared/data.sqlite").exists():
        pytest.skip("saved foundation associations unavailable")
    connections = FoundationConnections(root)
    refs = connections.references()
    selected = [
        next(r for r in refs if r["kind"] == kind)
        for kind in ("exact_leaf", "grafted_leaf", "group", "independent")
    ]
    ids = [r["reference_id"] for r in selected]
    saved = tmp_path / "phylogeny.json"
    saved.write_text(json.dumps(connections.phylogeny(ids)))
    del connections
    rows = [dict(language_object_key=str(i), phylogeny_reference_id=r) for i, r in enumerate(ids)]
    # No live resource object is provided: the saved context contains every path.
    basis = foundation_bm_branch_basis(json.loads(saved.read_text()), rows)
    assert np.diag(basis_covariance(basis)) == pytest.approx(np.ones(4))
    assert basis["added_branches"] == 1
