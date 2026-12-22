"""Read published EDGE trees while keeping their source root and branch lengths."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from .access import _TableReader


class EdgeReader(_TableReader):
    """Expose both source trees with explicit tree selection."""

    def trees(self) -> list[dict[str, Any]]:
        """List source names, global roots, sizes and annotation counts."""
        return list(self.table("trees"))

    def languages(
        self,
        language_ids: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        filters = (
            {}
            if language_ids is None
            else {
                "language_id": [language_ids]
                if isinstance(language_ids, str)
                else list(language_ids)
            }
        )
        return self.table("languages", columns, filters)

    def rawtree(self) -> str:
        """Return the complete original NEXUS text, including both trees."""
        return bytes(
            self.connection.execute("SELECT content FROM original_source").fetchone()[0]
        ).decode("utf-8")

    def _tree_rows(self, tree_id, language_ids, columns, node_ids=None):
        catalog = next(self.table("trees", filters={"tree_id": tree_id}), None)
        if catalog is None:
            raise KeyError(f"Unknown EDGE tree: {tree_id}")
        scope = {"tree_id": tree_id}
        if node_ids is not None:
            if language_ids is not None:
                raise ValueError("Select either EDGE language IDs or attachment nodes")
            selected = {node_ids} if isinstance(node_ids, str) else set(node_ids)
            if not selected:
                return catalog, (), [], []
            leaves = list(self.table("leaves", filters={**scope, "node_id": selected}))
        elif language_ids is None:
            return catalog, self.table("nodes", columns, scope), None, None
        else:
            selected = {language_ids} if isinstance(language_ids, str) else set(language_ids)
            if not selected:
                raise ValueError("Select at least one language")
            leaves = list(self.table("leaves", filters={**scope, "language_id": selected}))
            missing = selected - {r["language_id"] for r in leaves}
            if missing:
                raise KeyError(f"Unknown EDGE language IDs: {sorted(missing)}")
            selected = {leaf["node_id"] for leaf in leaves}
        # Only decode annotations and Decimal lengths for the selected root paths.
        paths = {
            node: (parent, row)
            for node, parent, row in self.connection.execute(
                "SELECT node_id, parent_id, _source_row FROM nodes WHERE tree_id = ?",
                (tree_id,),
            )
        }
        if missing := selected.difference(paths):
            raise KeyError(f"Unknown EDGE nodes for {tree_id}: {sorted(missing)}")
        keep = {}
        for current in selected:
            while current is not None and current not in keep:
                parent, row = paths[current]
                keep[current] = row
                current = parent
        nodes = self.table("nodes", columns, {"_source_row": list(keep.values())})
        return catalog, nodes, leaves, list(keep)

    def tree_nodes(self, tree_id: str, language_ids=None, *, columns=None):
        """Return the source tree description and a projection of its rooted nodes."""
        catalog, nodes, _, _ = self._tree_rows(tree_id, language_ids, columns)
        return catalog, nodes

    def tree(
        self, tree_id: str, language_ids: Iterable[str] | None = None,
        *, node_ids: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Read a complete topology or selected tips and every original root path.

        Unary ancestral nodes remain present. No branch lengths are fabricated,
        collapsed, rescaled or re-rooted. Select original Translate tokens as IDs,
        or use node_ids for source tips and internal graft attachment points.
        Explicitly empty node_ids means no attached paths.
        """
        catalog, nodes, leaves, keep = self._tree_rows(tree_id, language_ids, None, node_ids)
        if leaves is None:
            leaves = list(self.table("leaves", filters={"tree_id": tree_id}))
        edge_filters = {"tree_id": tree_id}
        if keep is not None:
            edge_filters["child_id"] = keep
        return {
            "tree": catalog,
            "nodes": list(nodes),
            "edges": list(self.table("edges", filters=edge_filters)),
            "leaves": leaves,
            "source": self.metadata["source"],
        }
