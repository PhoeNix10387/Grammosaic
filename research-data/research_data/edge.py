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

    def tree(
        self, tree_id: str, language_ids: Iterable[str] | None = None
    ) -> dict[str, Any]:
        """Read a complete topology or selected tips and every original root path.

        Unary ancestral nodes remain present. No branch lengths are fabricated,
        collapsed, rescaled or re-rooted. Select original Translate tokens as IDs.
        """
        catalog = next(self.table("trees", filters={"tree_id": tree_id}), None)
        if catalog is None:
            raise KeyError(f"Unknown EDGE tree: {tree_id}")
        nodes = list(self.table("nodes", filters={"tree_id": tree_id}))
        leaves = list(self.table("leaves", filters={"tree_id": tree_id}))
        edges = list(self.table("edges", filters={"tree_id": tree_id}))
        if language_ids is not None:
            selected = (
                {language_ids} if isinstance(language_ids, str) else set(language_ids)
            )
            missing = selected - {r["language_id"] for r in leaves}
            if missing:
                raise KeyError(f"Unknown EDGE language IDs: {sorted(missing)}")
            if not selected:
                raise ValueError("Select at least one language")
            leaves = [r for r in leaves if r["language_id"] in selected]
            by_id = {r["node_id"]: r for r in nodes}
            keep = set()
            for leaf in leaves:
                current = leaf["node_id"]
                while current is not None and current not in keep:
                    keep.add(current)
                    current = by_id[current]["parent_id"]
            nodes = [r for r in nodes if r["node_id"] in keep]
            edges = [r for r in edges if r["child_id"] in keep]
        return {
            "tree": catalog,
            "nodes": nodes,
            "edges": edges,
            "leaves": leaves,
            "source": self.metadata["source"],
        }
