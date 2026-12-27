"""Read publication relationships. Evidence scope belongs to the source, never the query."""

from __future__ import annotations

import json
from functools import cached_property


class Concordance:
    def __init__(self, db):
        self.db = db

    @cached_property
    def available(self):
        return bool(
            self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_chapters'"
            ).fetchone()
        )

    def chapter(self, document_id, chapter_id):
        if not self.available:
            return None
        row = self.db.execute(
            "SELECT * FROM publication_chapters WHERE document_id=? AND chapter_id=?",
            (document_id, str(chapter_id)),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["chapter"] = json.loads(result.pop("metadata"))
        result["sections"] = json.loads(result["sections"])
        result["measurements"] = [
            dict(var)
            for var in self.db.execute(
                "SELECT source,variable_id,measurement_id,name FROM publication_measurements "
                "WHERE document_id=? AND chapter_id=? ORDER BY variable_id",
                (document_id, str(chapter_id)),
            )
        ]
        return result

    def measurement(self, source, variable_id, *, version=None, section_id=None):
        if not self.available:
            return None
        item = self.db.execute(
            "SELECT * FROM publication_measurements WHERE source=? AND variable_id=?",
            (source, variable_id),
        ).fetchone()
        if item is None:
            return None
        did = item["document_id"]
        location = self.chapter(did, item["chapter_id"])
        if version is not None and version != location["version"]:
            return None
        links = [
            s
            for s in location["sections"]
            if s["scope"] != "other"
            and (s["scope"] == "chapter" or variable_id in s["variable_ids"])
        ]
        if section_id is not None:
            specific = [s for s in links if s.get("section_id") == section_id]
            if not specific:
                return None
            start, end = specific[0]["offset"], specific[0]["end_offset"]
            links = [s for s in links if start <= s["offset"] < end]
        table = next((s for s in links if s["kind"] == "table"), None)
        section = next(
            (s for s in links if s["kind"] == "section" and s["scope"] == "measurement"), None
        )
        group = next((s for s in links if s["scope"] == "group"), None)
        primary = specific[0] if section_id is not None else table or section or group
        return {
            **dict(item),
            "version": location["version"],
            "chapter": location["chapter"],
            "source_document": location["source_document"],
            "chapter_unit_id": location["unit_id"],
            "unit_id": primary["unit_id"] if primary else location["unit_id"],
            "offset": primary["offset"] if primary else location["start_offset"],
            "scope": primary["scope"] if primary else "chapter",
            "kind": primary["kind"] if primary else "chapter",
            "locations": links,
        }

    def related(self, document_id, location):
        """Distinguish chapter membership from the scope of the passage being read."""
        chapter = self.chapter(document_id, location["chapter"]["id"])
        if not chapter:
            return {}
        return {**self.scope(chapter, location), "measurements": chapter["measurements"]}

    @staticmethod
    def scope(chapter, location):
        """A table's explicit link takes precedence over its enclosing section."""
        identity = location.get("unit_id") or location.get("id")
        spans = location.get("spans") or []
        if len(spans) == 1:
            identity = spans[0]["unit_id"]
        sections = chapter["sections"]
        match = next((s for s in sections if s["unit_id"] == identity), None)
        if match is None and location.get("section"):
            match = next((s for s in sections if s.get("section_key") == location["section"]), None)
        return {
            "database": chapter["source"],
            "version": chapter["version"],
            "scope": match["scope"] if match else "chapter",
            "variable_ids": list(match["variable_ids"]) if match else [],
        }

    def overview(self, document_id, chapter_id, *, offset, limit):
        item = self.chapter(document_id, chapter_id)
        if item is None:
            raise KeyError("Unknown publication chapter")
        if offset < 0 or limit <= 0:
            raise ValueError("Invalid chapter range")
        entries = item["sections"]
        return {
            "view": "overview",
            "structure": "chapter_sections",
            "total_units": item["end_offset"] - item["start_offset"],
            "total": len(entries),
            "offset": offset,
            "next_offset": offset + limit if offset + limit < len(entries) else None,
            "entries": [
                {
                    **s,
                    "offset": s["offset"] - item["start_offset"],
                    "end_offset": s["end_offset"] - item["start_offset"],
                }
                for s in entries[offset : offset + limit]
            ],
            "measurements": item["measurements"],
            "chapter": item["chapter"],
        }

    def address(self, query):
        """Return None for topical text and an empty list for a missing explicit address."""
        from research_literature.search.structure import source_address

        parsed = source_address(query)
        if not self.available or parsed is None:
            return None
        kind, database, key = parsed
        if (
            database
            and not self.db.execute(
                "SELECT 1 FROM publication_chapters WHERE source=?", (database,)
            ).fetchone()
        ):
            return None
        if kind == "chapter":
            return [
                self.chapter(r[0], key)
                for r in self.db.execute(
                    "SELECT document_id FROM publication_chapters WHERE source=? AND chapter_id=?",
                    (database, key),
                )
            ]
        sources = self.db.execute(
            "SELECT source FROM publication_measurements WHERE variable_id=? AND "
            "(? IS NULL OR source=?)",
            (key, database, database),
        ).fetchall()
        if not database and (len(sources) != 1):
            return None
        return [self.measurement(r[0], key) for r in sources]

    def catalogue_matches(self, query):
        """Chapter discovery is possible even without the local passage index or encoder."""
        from research_literature.search.structure import normalized

        key = normalized(query)
        matches = {}
        if not key or not self.available:
            return matches
        direct = self.address(query)
        if direct is not None:
            for link in direct:
                record = {
                    k: link[k] for k in ("chapter", "unit_id", "chapter_id", "source", "version")
                }
                if link.get("variable_id"):
                    record.update(
                        variable_id=link["variable_id"], name=link["name"], scope=link["scope"]
                    )
                matches.setdefault(link["document_id"], []).append(record)
            return matches
        sources = {
            r[0] for r in self.db.execute("SELECT DISTINCT source FROM publication_chapters")
        }
        terms = set(key.split()) - sources
        if not terms or all(t.isdigit() for t in terms):
            return matches
        for r in self.db.execute(
            "SELECT c.document_id,c.chapter_id,c.source,c.version,c.unit_id,c.metadata,d.year,"
            "group_concat(m.name,' ') AS names FROM publication_chapters c "
            "JOIN documents d ON d.document_id=c.document_id "
            "LEFT JOIN publication_measurements m ON m.document_id=c.document_id "
            "AND m.chapter_id=c.chapter_id "
            "GROUP BY c.document_id,c.chapter_id ORDER BY c.start_offset"
        ):
            chapter = json.loads(r["metadata"])
            fields = [chapter.get("title"), chapter.get("authors"), r["year"], r["names"]]
            if not terms.issubset(set(normalized(" ".join(str(f) for f in fields if f)).split())):
                continue
            entry = {k: r[k] for k in ("unit_id", "chapter_id", "source", "version")}
            matches.setdefault(r["document_id"], []).append({**entry, "chapter": chapter})
        for entries in matches.values():
            entries.sort(key=lambda e: normalized(e["chapter"]["title"]) != key)
        return matches
