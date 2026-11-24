import numpy as np
import pytest

from grammosaic.data.samples.phylogeny import _Tree
from research_methods.dependence.phylogeny import basis_covariance, bm_branch_basis


def _reference(reference, donor=None):
    return {"phylogeny_reference_id": reference, "donor_glottocode": donor}


def _tree():
    # a/b and c may belong to different Glottolog families. The original
    # global tree, not those labels, defines their shared evolution.
    return _Tree(
        paths={
            "a": ((0, 0), (1, 2), (2, 3), (3, 5)),
            "b": ((0, 0), (1, 2), (2, 3), (4, 6)),
            "c": ((0, 0), (1, 2), (5, 7)),
            "d": ((0, 0), (6, 4)),
        },
        depths={"a": 5, "b": 6, "c": 7, "d": 4},
    )


def test_global_root_shared_paths_and_independent_group_references():
    frame = [
        _reference("edge:1", "a"),
        _reference("edge:1", "a"),
        _reference("edge:2", "b"),
        _reference("edge:3", "c"),
        _reference("edge:4", "d"),
        _reference("family:F"),
        _reference("isolate:X"),
        _reference("isolate:Y"),
    ]
    basis = bm_branch_basis(_tree().paths, _tree().depths, frame)
    covariance = basis_covariance(basis)
    assert basis["representation"] == "exact_normalized_global_root_branch_increments"
    assert covariance.shape == (8, 8)  # Responses sharing a donor stay separate.
    assert basis["root"] == {"stable_node": 0, "root_depth": 0, "full_tree_leaf_count": 4}
    assert covariance[0, 2] == pytest.approx(3 / np.sqrt(30))
    assert covariance[0, 3] == pytest.approx(2 / np.sqrt(35))
    assert covariance[0, 1] == pytest.approx(1)
    assert np.diag(covariance) == pytest.approx(np.ones(8))
    assert covariance[0, 4] == 0  # The two original root branches share no increments.
    assert covariance[0, 5] == 0
    assert covariance[6, 7] == 0
    # Actual single-leaf references retain their original branch, not a fake singleton.
    assert "branch:6" in basis["latent_ids"]
    assert not any("singleton" in value for value in basis["latent_ids"])


def test_subsets_preserve_original_global_root_paths_and_covariance():
    tree = _tree()
    full = [_reference(f"edge:{code}", code) for code in "abcd"]
    covariance = basis_covariance(bm_branch_basis(tree.paths, tree.depths, full))
    subset = bm_branch_basis(tree.paths, tree.depths, [full[1], full[0]])
    assert basis_covariance(subset) == pytest.approx(covariance[np.ix_([1, 0], [1, 0])])
    assert subset["root"]["root_depth"] == 0
    single = bm_branch_basis(tree.paths, tree.depths, [full[0]])
    assert len(single["latent_ids"]) == 3
    assert basis_covariance(single)[0, 0] == pytest.approx(1)


def test_zero_original_branches_keep_singular_kernel_without_jitter():
    tree = _Tree(
        paths={
            "a": ((0, 0), (1, 2), (2, 4), (3, 4)),
            "b": ((0, 0), (1, 2), (2, 4), (4, 4)),
            "c": ((0, 0), (1, 2), (5, 5)),
        },
        depths={"a": 4, "b": 4, "c": 5},
    )
    basis = bm_branch_basis(tree.paths, tree.depths, [_reference("edge:a", "a"), _reference("edge:b", "b")])
    assert basis_covariance(basis) == pytest.approx(np.ones((2, 2)))
    assert len(basis["latent_ids"]) == 2
    assert basis["diagonal_jitter"] == basis["added_branches"] == 0


@pytest.mark.parametrize(
    ("tree", "message"),
    [
        (_Tree(paths={}, depths={}), "no leaves"),
        (_Tree(paths={"a": ((0, 0), (1, 0))}, depths={"a": 0}), "global-root"),
        (_Tree(paths={"a": ((0, 0), (1, -1))}, depths={"a": -1}), "Negative"),
        (_Tree(paths={"a": ((0, 0), (1, float("nan")))}, depths={"a": 1}), "Non-finite"),
        (_Tree(paths={"a": ((0, 0), (1, 1)), "b": ((2, 0), (3, 1))},
               depths={"a": 1, "b": 1}), "fixed global root"),
    ],
)
def test_invalid_original_tree_fails(tree, message):
    with pytest.raises(ValueError, match=message):
        bm_branch_basis(tree.paths, tree.depths, [_reference("edge:a", "a")])


@pytest.mark.parametrize(
    "frame",
    [
        [_reference("edge:missing", "missing")],
        [_reference("family:F", "a")],
        [_reference("edge:a", "a"), _reference("edge:a", "b")],
    ],
)
def test_invalid_reference_fails(frame):
    with pytest.raises(ValueError):
        bm_branch_basis(_tree().paths, _tree().depths, frame)
