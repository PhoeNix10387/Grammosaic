from types import SimpleNamespace as _Tree

import numpy as np
import pytest

from research_methods.dependence.phylogeny import (
    basis_covariance,
    bm_branch_basis,
    foundation_bm_branch_basis,
)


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
    basis = bm_branch_basis(
        tree.paths, tree.depths, [_reference("edge:a", "a"), _reference("edge:b", "b")]
    )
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
        (
            _Tree(paths={"a": ((0, 0), (1, 1)), "b": ((2, 0), (3, 1))}, depths={"a": 1, "b": 1}),
            "fixed global root",
        ),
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
    assert cov[0, 5] == cov[5, 6] == 0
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


def test_same_local_branch_name_under_distinct_parents_shares_only_common_prefix():
    paths = {
        k: tuple(zip(("r", parent, "m", k), (0, 1, 2, 3), strict=True))
        for k, parent in (("a", "p"), ("b", "q"), ("c", "p"))
    }
    frame = [_reference(f"edge:{k}", k) for k in paths]
    depths = dict.fromkeys(paths, 3)
    covariance = basis_covariance(bm_branch_basis(paths, depths, frame))
    assert covariance[0] == pytest.approx([1, 0, 2 / 3])
    with pytest.raises(ValueError, match="leaf depth"):
        bm_branch_basis(paths, {**depths, "a": 4}, frame)
    paths["c"] = (("r", 0), ("p", 1), ("m", 1), ("c", 3))
    with pytest.raises(ValueError, match="Conflicting depths"):
        bm_branch_basis(paths, depths, frame)
    paths["c"] = (("r", 0), ("p", 1), ("p", 1), ("c", 3))
    with pytest.raises(ValueError, match="repeated node"):
        bm_branch_basis(paths, depths, frame)


@pytest.mark.parametrize("lengths", [(3, 3), (2, 3), (3, 2)])
def test_distinct_leaf_codes_require_distinct_terminal_paths(lengths):
    path = (("root", 0), ("stem", 1), ("tip", 2))
    paths = {k: path[:n] for k, n in zip("ab", lengths, strict=True)}
    with pytest.raises(ValueError, match="leaf path"):
        bm_branch_basis(paths, {k: p[-1][1] for k, p in paths.items()}, [_reference("edge:a", "a")])


@pytest.mark.parametrize("node", ["a", "stem"])
def test_saved_leaves_are_distinct_terminal_nodes(node):
    saved = payload()
    saved["leaves"][1]["node_id"] = node
    with pytest.raises(ValueError, match="distinct terminal"):
        foundation_bm_branch_basis(saved, [dict(phylogeny_reference_id="arbitrary-tip")])
