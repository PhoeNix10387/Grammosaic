"""Read source Glottolog languoids and classification with explicit ancestry."""

from __future__ import annotations

from .access import _TableReader


class GlottologReader(_TableReader):
    def catalog(self) -> dict:
        return {
            "source": "glottolog",
            "counts": {
                name: self.connection.execute(
                    f'SELECT count(*) FROM "{name}"'
                ).fetchone()[0]
                for name in self._tables
            },
            "levels": dict(
                self.connection.execute(
                    "SELECT level, count(*) FROM nodes GROUP BY level"
                )
            ),
            "metadata": self.metadata["source"],
        }

    def nodes(self, *, glottocodes=None, level=None, parent_id=None, columns=None):
        filters = {}
        if glottocodes is not None:
            filters["glottocode"] = (
                [glottocodes] if isinstance(glottocodes, str) else list(glottocodes)
            )
        if level is not None:
            filters["level"] = level
        if parent_id is not None:
            filters["parent_id"] = parent_id
        return self.table("nodes", columns=columns, filters=filters)

    def iso_identifiers(self):
        """Direct ISO 639-3 assignments only; never inherit a parent's identifier."""
        for row in self.connection.execute(
            "SELECT glottocode, json_extract(sections, '$.core.iso639-3') FROM nodes"
        ):
            if row[1]:
                yield row[0], row[1]

    def node(self, glottocode: str) -> dict:
        rows = list(self.nodes(glottocodes=[glottocode]))
        if not rows:
            raise ValueError(f"Unknown Glottocode: {glottocode}")
        return rows[0]

    def roots(self):
        return self.table("nodes", filters={"parent_id": None})

    def children(self, glottocode: str):
        self.node(glottocode)
        return self.nodes(parent_id=glottocode)

    def ancestors(self, glottocode: str):
        """Return ancestors in source root-to-parent order."""
        return [self.node(code) for code in self.node(glottocode)["ancestors"]]

    def subtree(self, glottocode: str, *, include_ancestors: bool = True) -> dict:
        """Return a connected source subtree and, by default, its ancestral context."""
        root = self.node(glottocode)
        sql = """WITH RECURSIVE descendants(id) AS (
            SELECT ? UNION ALL SELECT n.glottocode FROM nodes n JOIN descendants d ON n.parent_id=d.id)
            SELECT n.* FROM nodes n JOIN descendants d ON n.glottocode=d.id ORDER BY n._source_row"""
        nodes = list(self._rows("nodes", sql, [glottocode]))
        ancestors = self.ancestors(glottocode) if include_ancestors else []
        nodes = ancestors + nodes
        selected = {n["glottocode"] for n in nodes}
        edges = [
            {"parent_id": n["parent_id"], "child_id": n["glottocode"]}
            for n in nodes
            if n["parent_id"] in selected
        ]
        return {
            "root_id": ancestors[0]["glottocode"] if ancestors else glottocode,
            "selected_root_id": root["glottocode"],
            "source_root_id": root["root_id"],
            "ancestor_ids": [n["glottocode"] for n in ancestors],
            "nodes": nodes,
            "edges": edges,
        }
