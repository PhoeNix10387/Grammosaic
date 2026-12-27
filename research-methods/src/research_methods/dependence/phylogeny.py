"""Exact normalized original-branch BM factor for current relationship models."""

import math

import numpy as np


def bm_branch_basis(paths, depths, frame):
    """Exact unit-variance BM from the fixed original global root.

    ``paths`` maps original leaf IDs to (local node label, depth) sequences; ``depths``
    maps leaf IDs to their original depths. ``frame`` supplies ordered mappings
    with phylogeny_reference_id and donor_glottocode. Repeated references share
    increments, including borrowed observations with the same frozen donor.

    Original positive branches are shared increments across all classifications.
    Zero branches contribute zero; singular kernels need no jitter or fake edges.
    Selecting references never prunes or reroots their original paths.
    """
    if not paths:
        raise ValueError("Original tree has no leaves")
    stable_nodes = {}
    node_depths = {}
    branches = {}
    edge_lengths = {}
    tips = set()
    root = None
    for code in sorted(paths):
        path = paths[code]
        if not path:
            raise ValueError("Original tree leaf has no root path")
        if root is None:
            root = path[0]
        if path[0] != root:
            raise ValueError("Original tree leaves lack one fixed global root")
        parent = None
        seen = set()
        branches[code] = []
        for node, depth in path:
            if node is None or (isinstance(node, str) and not node.strip()) or node in seen:
                raise ValueError("Missing or repeated node on one original tree path")
            seen.add(node)
            if not math.isfinite(depth):
                raise ValueError("Non-finite original tree depth")
            # Intern each full prefix. Equal local labels in different clades
            # have no shared increment, even when depths and branch lengths agree.
            index = stable_nodes.setdefault((parent, node), len(stable_nodes))
            if node_depths.setdefault(index, depth) != depth:
                raise ValueError("Conflicting depths for a shared original tree path")
            if parent is not None:
                length = depth - node_depths[parent]
                if length < 0:
                    raise ValueError("Negative original tree branch")
                edge_lengths[index] = length
                branches[code].append(index)
            parent = index
        if parent in tips:
            raise ValueError("Duplicate original leaf path")
        tips.add(parent)
        if depths.get(code) != path[-1][1]:
            raise ValueError("Original leaf depth disagrees with path")

    if any(parent in tips for parent, _ in stable_nodes):
        raise ValueError("An original leaf path is also an ancestor")

    references = {}
    for row in frame:
        reference = row["phylogeny_reference_id"]
        code = row["donor_glottocode"]
        if reference in references and references[reference] != code:
            raise ValueError("Shared reference has inconsistent donor")
        references[reference] = code
    reference_ids = sorted(references)
    contributions = {}
    for reference in reference_ids:
        code = references[reference]
        if reference.startswith("edge:"):
            if code not in paths:
                raise ValueError("Frozen donor is not an actual tree leaf")
            total = depths[code] - root[1]
            if total <= 0 or not math.isfinite(total):
                raise ValueError("Zero/non-finite original global-root to leaf length")
            weights = {}
            for node in branches[code]:
                if edge_lengths[node] > 0:
                    weights[f"branch:{node}"] = math.sqrt(edge_lengths[node] / total)
            contributions[reference] = weights
        else:
            if code is not None:
                raise ValueError("Group reference unexpectedly has an actual donor leaf")
            contributions[reference] = {f"group:{reference}": 1.0}

    latent_ids = sorted({edge for weights in contributions.values() for edge in weights})
    latent_index = {edge: i for i, edge in enumerate(latent_ids)}
    entries = []
    for i, row in enumerate(frame):
        weights = contributions[row["phylogeny_reference_id"]]
        if not math.isclose(sum(v * v for v in weights.values()), 1.0, abs_tol=1e-10):
            raise ValueError("BM branch factor lacks unit variance")
        for edge, weight in weights.items():
            entries.append((i, latent_index[edge], weight))
    return dict(
        shape=(len(frame), len(latent_ids)),
        entries=entries,
        latent_ids=latent_ids,
        reference_ids=reference_ids,
        root=dict(
            stable_node=stable_nodes[None, root[0]],
            root_depth=root[1],
            full_tree_leaf_count=len(paths),
        ),
        representation="exact_normalized_global_root_branch_increments",
        diagonal_jitter=0,
        added_branches=0,
    )


def basis_covariance(basis):
    """Small fixture/debug covariance; actual execution retains a sparse factor."""
    matrix = np.zeros(basis["shape"])
    for row, column, value in basis["entries"]:
        matrix[row, column] = value
    return matrix @ matrix.T


def foundation_bm_branch_basis(phylogeny, frame):
    """Factor saved foundation paths by explicit reference kind and original root.

    Saved synthetic terminal lengths are used verbatim. Groups and independent
    references have separate unit effects and never acquire tree edges.
    """
    nodes = {node["node_id"]: node for node in phylogeny["nodes"]}
    if len(nodes) != len(phylogeny["nodes"]):
        raise ValueError("Duplicate saved phylogeny node")
    references = {}
    parents = {node["parent_id"] for node in nodes.values()}
    tips = set()
    for leaf in phylogeny["leaves"]:
        ref = leaf["reference_id"]
        if ref in references:
            raise ValueError("Duplicate saved phylogeny reference")
        tip = leaf["node_id"]
        if tip not in nodes or tip in parents or tip in tips:
            raise ValueError("Expected a distinct terminal node for each saved leaf")
        tips.add(tip)
        references[ref] = ("tree", tip)
    for kind in ("group", "independent"):
        for ref in phylogeny[kind + "_references"]:
            identity = ref["reference_id"]
            if identity in references or ref["kind"] != kind:
                raise ValueError("Conflicting saved phylogeny reference kind")
            references[identity] = (kind, None)
    roots = {n["node_id"] for n in nodes.values() if n["parent_id"] is None}
    if nodes and len(roots) != 1:
        raise ValueError("Saved phylogeny lacks one original global root")
    root = next(iter(roots), None)
    if nodes and phylogeny.get("tree", {}).get("root_id", root) != root:
        raise ValueError("Saved phylogeny root differs from original global root")
    contributions = {}
    for row in frame:
        ref = row["phylogeny_reference_id"]
        if ref in contributions:
            continue
        if ref not in references:
            raise ValueError("Reference is absent from saved foundation phylogeny")
        kind, node_id = references[ref]
        if kind != "tree":
            contributions[ref] = {kind + ":" + ref: 1.0}
            continue
        lengths, visited = {}, set()
        while node_id != root:
            if node_id in visited or node_id not in nodes:
                raise ValueError("Incomplete or cyclic saved original root path")
            visited.add(node_id)
            node = nodes[node_id]
            length = float(node["branch_length"])
            if not math.isfinite(length) or length < 0:
                raise ValueError("Negative/non-finite saved branch length")
            if length > 0:
                lengths["branch:" + str(node_id)] = length
            node_id = node["parent_id"]
        total = sum(lengths.values())
        if total <= 0:
            raise ValueError("Zero original global-root to reference length")
        contributions[ref] = {edge: math.sqrt(v / total) for edge, v in lengths.items()}
    latent_ids = sorted({edge for weights in contributions.values() for edge in weights})
    columns = {edge: i for i, edge in enumerate(latent_ids)}
    entries = [
        (i, columns[edge], weight)
        for i, row in enumerate(frame)
        for edge, weight in contributions[row["phylogeny_reference_id"]].items()
    ]
    return dict(
        shape=(len(frame), len(latent_ids)),
        entries=entries,
        latent_ids=latent_ids,
        reference_ids=sorted(contributions),
        root=dict(node_id=root, root_depth=0),
        representation="exact_normalized_global_root_branch_increments",
        diagonal_jitter=0,
        added_branches=sum(bool(n.get("synthetic")) for n in nodes.values()),
    )
