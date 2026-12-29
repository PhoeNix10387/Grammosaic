"""Read source Glottolog languoids and classification with explicit ancestry."""

from __future__ import annotations

import configparser

from .access import _quote, _TableReader


class GlottologReader(_TableReader):
    database = "glottolog"

    def pseudo_roots(self) -> set[str] | None:
        """Return configured pseudo-family IDs, or None without a configuration attachment."""
        attachment = self.metadata["source"].get("attachments", {}).get("config")
        if not attachment:
            return None
        directory = (self.path.parent / attachment).resolve()
        config = directory / "language_types.ini"
        if not config.is_file():
            raise FileNotFoundError(f"Glottolog language type configuration is missing: {config}")
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(config)
        return {
            parser[s]["pseudo_family_id"].strip()
            for s in parser.sections()
            if parser[s].get("pseudo_family_id", "").strip()
        }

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
            filters["glottocode"] = self._selection(glottocodes, "nodes", "glottocode")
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

    def node(self, glottocode: str, *, columns=None) -> dict:
        rows = list(self.table("nodes", columns, {"glottocode": glottocode}))
        if not rows:
            raise ValueError(f"Unknown Glottocode: {glottocode}")
        return rows[0]

    def roots(self):
        return self.table("nodes", filters={"parent_id": None})

    def children(self, glottocode: str):
        self.node(glottocode)
        return self.nodes(parent_id=glottocode)

    def ancestors(self, glottocode: str, *, columns=None):
        """Return ancestors in source root-to-parent order."""
        columns = self._columns("nodes", columns, raw=False)
        codes = self.node(glottocode, columns=["ancestors"])["ancestors"]
        return [self.node(code, columns=columns) for code in codes]

    def subtree(
        self, glottocode: str, *, include_ancestors: bool = True, columns=None
    ) -> dict:
        """Return a connected source subtree and, by default, its ancestral context."""
        root = self.node(glottocode, columns=["root_id", "ancestors"])
        names = self._columns("nodes", columns, raw=False)
        if columns is None:
            # A complete subtree includes a source locator on ancestors as well as descendants.
            names.append("_source_row")
        # Connectivity uses the same rows even if callers only want an attribute.
        fields = list(dict.fromkeys([*names, "glottocode", "parent_id"]))
        projection = ", ".join("n." + _quote(name) for name in fields)
        sql = f"""WITH RECURSIVE descendants(id) AS (
            SELECT ? UNION ALL SELECT n.glottocode FROM nodes n JOIN descendants d ON n.parent_id=d.id)
            SELECT {projection} FROM nodes n JOIN descendants d ON n.glottocode=d.id ORDER BY n._source_row"""
        nodes = list(self._rows("nodes", sql, [glottocode]))
        ancestors = (
            [self.node(code, columns=fields) for code in root["ancestors"]]
            if include_ancestors
            else []
        )
        nodes = ancestors + nodes
        selected = {n["glottocode"] for n in nodes}
        edges = [
            {"parent_id": n["parent_id"], "child_id": n["glottocode"]}
            for n in nodes
            if n["parent_id"] in selected
        ]
        return {
            "root_id": ancestors[0]["glottocode"] if ancestors else glottocode,
            "selected_root_id": glottocode,
            "source_root_id": root["root_id"],
            "ancestor_ids": [n["glottocode"] for n in ancestors],
            "nodes": nodes
            if fields == names
            else [{key: n[key] for key in names} for n in nodes],
            "edges": edges,
        }
