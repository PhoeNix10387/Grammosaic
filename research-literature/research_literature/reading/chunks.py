"""Read-only located chunks and neighboring source context; no production imports."""

import json
import sqlite3

from research_literature.errors import InvalidQuotation
from research_literature.reading.overview import overview
from research_literature.reading.text import budget, digest, numbered_prefix


def navigation_kind(unit) -> str | None:
    """Use the recorded heading decision, including on older saved units."""
    if unit.get("navigation"):
        return unit["navigation"]
    if unit.get("role") == "marginal":
        return "marginal"
    path = unit.get("section_path")
    last = path[-1] if isinstance(path, (list, tuple)) and path else None
    # Native books may punctuate the heading and mark a contents list as body.
    heading = str(last or "").strip().casefold().rstrip(".。:：")
    if unit.get("role") == "navigation" or heading in {"contents", "table of contents", "目录"}:
        return "heading"
    if unit.get("kind") in {"doc_title", "paragraph_title"}:
        anchor = unit.get("anchor")
        if anchor is not None and anchor == unit.get("section"):
            return "heading"
        if not anchor and last and last == unit.get("text"):
            return "heading"
    return None


def unit_source(source, unit, *, chapter_measurements=None):
    """Resolve a saved unit without opening a catalogue or inheriting another unit's scope.

    The work's first visible unit is an opening address only. A chapter's full
    measurement list is shared by its units and never determines their scope.
    """
    if unit.get("document_id") and source.get("document_id") not in (None, unit["document_id"]):
        raise ValueError("Selected reading belongs to another document")
    for key in ("work_id", "file_sha256", "reading_id", "representation_sha256"):
        if source.get(key) and unit.get(key) and source[key] != unit[key]:
            raise ValueError(f"Selected reading has a different {key}")
    result = dict(source)
    if navigation_kind(unit) == "work":
        result.pop("chapter", None)
        result.pop("publication", None)
        return result
    chapter = unit.get("chapter")
    if not chapter:
        return result
    result["chapter"] = chapter
    key = chapter.get("id")
    same_chapter = key is not None and (source.get("chapter") or {}).get("id") == key
    if not same_chapter:
        result.pop("publication", None)
    if info := unit.get("publication"):
        shared = (chapter_measurements or {}).get(key)
        if shared is None and same_chapter:
            shared = (source.get("publication") or {}).get("measurements")
        result["publication"] = {**info, "measurements": info.get("measurements", shared or [])}
    return result


def located_block(block):
    """A native HTML chapter uses chapter and block anchors, even in a page-indexed shard."""
    if str(block.get("id", "")).startswith("unit:") and (prefix := numbered_prefix(block)):
        block = {**block, "numbered_prefix": prefix}
    if navigation := navigation_kind(block):
        block = {**block, "navigation": navigation}
    chapter = block.get("chapter")
    if not isinstance(chapter, dict) or not chapter:
        return block
    return {
        **{k: v for k, v in block.items() if k not in {"page", "pages", "page_idx"}},
        "chapter": {k: v for k, v in chapter.items() if k != "page_idx"},
        "location_kind": "chapter",
    }


def located_content(content, *, locate=located_block):
    if "hit" not in content:
        return locate(content)
    return {
        **content,
        "hit": locate(content["hit"]),
        **{
            key: [locate(item) for item in content[key]]
            for key in ("adjacent_blocks", "related_units", "chunks")
            if key in content
        },
        **(
            {"reading_span": locate(content["reading_span"])} if content.get("reading_span") else {}
        ),
    }


class ReadingLocations:
    """Resolve each chapter once for the units of one page or reading context."""

    def __init__(self, concordance, document_id, chapter=None):
        self.concordance = concordance
        self.document_id = document_id
        self.chapters = {chapter["chapter_id"]: chapter} if chapter else {}

    @property
    def measurements(self):
        return {key: value["measurements"] for key, value in self.chapters.items() if value}

    def block(self, raw):
        block = located_block(raw)
        if not block.get("chapter"):
            return block
        key = block["chapter"]["id"]
        if key not in self.chapters:
            self.chapters[key] = self.concordance.chapter(self.document_id, key)
        if chapter := self.chapters[key]:
            block["publication"] = self.concordance.scope(chapter, block)
            if (block.get("unit_id") or block.get("id")) == chapter["unit_id"]:
                block["navigation"] = "chapter"
        return block


class ChunkReader:
    def __init__(self, path):
        self.path = path.resolve()
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)

    def close(self):
        self.db.close()

    def overview(self, *, offset=0, limit=40):
        return overview(self.path, offset=offset, limit=limit)

    def get(self, table, identity):
        if table not in {"units", "chunks", "documents"}:
            raise ValueError("Unknown object")
        row = self.db.execute(f"SELECT payload FROM {table} WHERE id=?", (identity,)).fetchone()
        if row is None:
            raise KeyError(identity)
        return json.loads(row[0])

    def quote(self, unit_id, start, end, text_sha256):
        unit = self.get("units", unit_id)
        if digest(unit["text"]) != unit["text_sha256"]:
            raise ValueError("Source text checksum mismatch")
        if text_sha256 != unit["text_sha256"]:
            raise InvalidQuotation("Source text checksum mismatch")
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(unit["text"])
        ):
            raise InvalidQuotation("Invalid quotation offsets")
        fragments = [
            {
                "content_path": segment["path"],
                "start": max(start, segment["start"]) - segment["start"],
                "end": min(end, segment["end"]) - segment["start"],
                "text": unit["text"][max(start, segment["start"]) : min(end, segment["end"])],
            }
            for segment in unit["segments"]
            if max(start, segment["start"]) < min(end, segment["end"])
        ]
        if not fragments:
            raise InvalidQuotation("Quotation covers only a synthetic separator")
        result = {
            "fragments": fragments,
            "continuous_source": len(fragments) == 1
            and fragments[0]["text"] == unit["text"][start:end],
            "text": unit["text"][start:end],
            "document_id": unit["document_id"],
            "representation_sha256": unit["representation_sha256"],
            "file_sha256": unit["file_sha256"],
            "unit_id": unit_id,
            "text_sha256": text_sha256,
            "start": start,
            "end": end,
            "page": unit["page"],
            "bbox": unit["bbox"],
            "anchor": unit["anchor"],
            **{
                k: unit[k]
                for k in ("kind", "role", "section", "section_path", "navigation")
                if k in unit
            },
            "precision": "block",
            "limitations": unit["limitations"],
        }
        if prefix := numbered_prefix(unit):
            result["numbered_prefix"] = prefix
        if unit.get("chapter"):
            result["chapter"] = unit["chapter"]
        return located_block(result)

    def unit_context(self, unit_id):
        row = self.db.execute("SELECT rowid,payload FROM units WHERE id=?", (unit_id,)).fetchone()
        if row is None:
            raise KeyError(unit_id)
        position, payload = row
        hit = json.loads(payload)
        neighbors = []
        for comparison, order, direction in (("<", "DESC", "previous"), (">", "ASC", "next")):
            neighbor = self.db.execute(
                f"SELECT payload FROM units WHERE rowid {comparison} ? "
                f"ORDER BY rowid {order} LIMIT 1",
                (position,),
            ).fetchone()
            if neighbor is not None:
                other = json.loads(neighbor[0])
                if other.get("chapter") == hit.get("chapter"):
                    neighbors.append({**other, "direction": direction})
        return {
            "hit": hit,
            "adjacent_blocks": neighbors,
            "related_units": [],
            "relationship": "neighboring_source_units_not_verified_semantic_link",
        }

    def contents(self, *, offset=0, limit=40):
        """Read a bounded page in persisted source order, decoding only its units.

        Shards insert units in document order; IDs are hashes and carry no order.
        Explicit rowid ordering also avoids depending on SQLite's chosen index.
        """
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        total = self.db.execute("SELECT count(*) FROM units").fetchone()[0]
        units = [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT payload FROM units ORDER BY rowid LIMIT ? OFFSET ?", (limit, offset)
            )
        ]
        return {
            "total": total,
            "offset": offset,
            "units": units,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    def context(self, chunk_id, *, adjacent=False, max_extra_budget=1400):
        chunk = self.get("chunks", chunk_id)
        if chunk["policy"] != "prose-only-v4":
            raise ValueError("Unsupported current source chunk policy")
        if chunk.get("role") == "context" and len(chunk.get("spans", [])) == 1:
            unit = self.get("units", chunk["spans"][0]["unit_id"])
            if navigation := navigation_kind(unit):
                chunk["navigation"] = navigation
        neighbors, deferred, objects, deferred_objects = [], [], [], []
        for link in chunk["related"]:
            unit = self.get("units", link["unit_id"])
            if sum(budget(u["text"]) for u in objects) + budget(unit["text"]) <= 700:
                objects.append(unit)
            else:
                deferred_objects.append(unit["id"])
        for direction in ("previous_id", "next_id") if adjacent else ():
            identity = chunk[direction]
            while identity:
                other = self.get("chunks", identity)
                if other["section"] != chunk["section"] or other.get("chapter") != chunk.get(
                    "chapter"
                ):
                    break
                if other["role"] in {"note", "context"}:
                    identity = other[direction]
                    continue
                if other["role"] == "body":
                    if (
                        sum(c["budget_units"] for c in neighbors) + other["budget_units"]
                        <= max_extra_budget
                    ):
                        neighbors.append({**other, "direction": direction.removesuffix("_id")})
                    else:
                        deferred.append(other["id"])
                break
        return {
            "hit": chunk,
            "reading_span": None,
            "chunks": [chunk],
            "related_units": objects,
            "deferred_context_ids": deferred_objects,
            "adjacent_blocks": neighbors,
            "deferred_neighbor_ids": deferred,
            "relationship": "same_local_section_not_verified_semantic_link",
        }
