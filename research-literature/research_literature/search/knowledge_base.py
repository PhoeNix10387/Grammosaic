"""The selected, read-only literature foundation and its source-linked search entry."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter, OrderedDict
from contextlib import closing, contextmanager
from copy import deepcopy
from functools import cached_property, lru_cache
from pathlib import Path
from types import MappingProxyType

import numpy as np

from research_literature.catalog.bibliography import doi, doi_conflicts
from research_literature.catalog.concordance import Concordance
from research_literature.catalog.curation import CATEGORIES, PRIORITIES
from research_literature.errors import LiteratureDocumentNotFound, LiteratureUnavailableError
from research_literature.reading.chunks import (
    ChunkReader,
    ReadingLocations,
    located_block,
    located_content,
    unit_source,
)
from research_literature.reading.identity import sha256, text_hash
from research_literature.reading.validation import (
    catalog_signature,
    file_signature,
    validate_catalog,
    validate_file,
)
from research_literature.releases import embedding_path, reading_path, reading_set_digest, selected
from research_literature.releases import inside as _inside
from research_literature.search.catalogue import catalogue_keys
from research_literature.search.index import LiteratureSearchIndex, verify_release


def catalog_content_sha256(path: Path) -> str:
    """Hash catalogue contents, including metadata, independently of SQLite page layout."""
    digest = hashlib.sha256()
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as db:
        for statement in db.iterdump():
            digest.update(statement.encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def _validate_catalog(path, expected, *, force=False):
    try:
        return validate_catalog(path, expected, catalog_content_sha256, force=force)
    except ValueError:
        raise ValueError("Selected catalogue changed; create and audit a new release") from None


def selected_release(root: Path, *, digest=sha256) -> dict:
    """Full manifest-chain validation for maintenance, separate from on-demand reading."""
    root = Path(root).resolve()
    pointer = (root / "current.json").read_bytes()
    folder, release = selected(root, pointer)
    if (
        catalog_content_sha256(_inside(folder, "catalog.sqlite"))
        != release["catalog_content_sha256"]
    ):
        raise ValueError("Selected catalogue changed; create and audit a new release")
    if release.get("empty"):
        if release["readings"] or release.get("search"):
            raise ValueError("Invalid empty release")
        return release
    search = release["search"]
    seen, count = set(), 0
    for item in release["readings"]:
        did = item["document_id"]
        if did in seen:
            raise ValueError("Duplicate selected document")
        seen.add(did)
        for relative, key in (
            (reading_path(item), "reading_id"),
            (embedding_path(search["profile"], item), "embedding_id"),
        ):
            path = _inside(root, relative / "manifest.json")
            if digest(path) != item[key]:
                raise ValueError("Knowledge-base component manifest changed")
            record = json.loads(path.read_bytes())
            if record["document_id"] != did or record["file_sha256"] != item["file_sha256"]:
                raise ValueError("Component belongs to a different document")
            if key == "reading_id" and (
                record["files"]["content.sqlite"] != item["sqlite_sha256"]
                or record["counts"] != item["counts"]
                or record["work_id"] != item["work_id"]
            ):
                raise ValueError("Reading identity differs")
            if key == "embedding_id" and (
                record["profile"] != search["profile"]
                or len(record["rows"]) != item["counts"]["prose_blocks"]
            ):
                raise ValueError("Embedding profile or row count differs")
        count += item["counts"]["prose_blocks"]
    if len(seen) != search["documents"] or count != search["rows"]:
        raise ValueError("Selected document or row coverage mismatch")
    if (root / "current.json").read_bytes() != pointer:
        raise ValueError("Selected knowledge-base pointer changed")
    return release


@lru_cache(maxsize=8)
def _disputed_dois(path: Path, signature: tuple) -> frozenset[str]:
    """Detect collisions across the verified catalogue, independent of filtering or paging."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        conflicts = frozenset(item["doi"] for item in doi_conflicts(db))
    if catalog_signature(path) != signature:
        raise ValueError("Catalogue changed while checking work identities")
    return conflicts


def _immutable(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _immutable(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(map(_immutable, value))
    return value


@lru_cache(maxsize=4)
def _reader_layout(root, pointer, signature):
    """Share only verified addresses. Readers and database handles stay local."""
    folder, release = selected(root, pointer)
    if file_signature(folder / "manifest.json") != signature:
        raise ValueError("Knowledge-base descriptor changed during validation")
    documents = {
        item["document_id"]: item | {"relative_path": str(reading_path(item) / "content.sqlite")}
        for item in release["readings"]
    }
    fingerprint = (
        reading_set_digest(release["readings"]) if release.get("identical_readings") else None
    )
    return folder, _immutable(release), _immutable(documents), fingerprint


class LiteratureKnowledgeBase:
    """Current foundation entry. Query encoding is injected and never loads a model implicitly."""

    def __init__(self, literature_root: Path):
        self.root = Path(literature_root).resolve()
        self._pointer = (self.root / "current.json").read_bytes()
        descriptor = _inside(self.root, json.loads(self._pointer)["release"])
        self.folder, self.release, self.documents, self._reading_digest = _reader_layout(
            self.root, self._pointer, file_signature(descriptor)
        )
        self._catalog_path = _inside(self.folder, "catalog.sqlite")
        self._catalog_stat = _validate_catalog(
            self._catalog_path, self.release["catalog_content_sha256"]
        )
        self._readers = OrderedDict()
        self.catalog = sqlite3.connect(self._catalog_path.as_uri() + "?mode=ro", uri=True)
        self.catalog.row_factory = sqlite3.Row
        self._catalog_version = self.catalog.execute("PRAGMA data_version").fetchone()[0]

    def accepts_reading(self, release: str, document_id: str | None) -> bool:
        """A changed index cannot retire verified identical originals or imply a new search."""
        if json.loads(self._pointer)["sha256"] == release:
            return True
        attested = self.release.get("identical_readings", {}).get(release)
        return bool(attested and document_id in self.documents and attested == self._reading_digest)

    @cached_property
    def concordance(self):
        return Concordance(self.catalog)

    def page_count(self, document_id):
        """Return PDF bounds from the selected reading. Native books have no PDF pages."""
        self.check()
        item = self.documents[document_id]
        path = _inside(self.root, reading_path(item) / "manifest.json")
        validate_file(path, item["reading_id"], sha256)
        record = json.loads(path.read_bytes())
        if record["document_id"] != document_id or record["file_sha256"] != item["file_sha256"]:
            raise ValueError("Reading pagination belongs to another document")
        if record.get("location_kind") == "chapter" or record.get("source_format") == "html":
            return None
        pages = record["pages"]
        if type(pages) is not int or pages < 1:
            raise ValueError("Missing reading pagination")
        return pages

    def measurement_source(self, source, variable_id, *, version=None, section_id=None):
        """Resolve an explicit publication binding, never a similarity match."""
        self.check()
        link = self.concordance.measurement(
            source, variable_id, version=version, section_id=section_id
        )
        if not link:
            return None
        item = self.documents.get(link["document_id"])
        if not item or not self.availability(link["document_id"], include_search=False)["readable"]:
            return None
        source_info = self._source(item)
        return {
            **link,
            "title": source_info["title"],
            "year": source_info["year"],
            "work_id": item["work_id"],
            "reading_id": item["reading_id"],
            "file_sha256": item["file_sha256"],
            "release": json.loads(self._pointer)["sha256"],
        }

    @cached_property
    def index(self):
        self.check()
        if not self._search_files[0]:
            raise LiteratureUnavailableError(
                "Literature search index is not installed; catalogue and text remain available"
            )
        return LiteratureSearchIndex(self.folder, selected_search=self.release["search"])

    @cached_property
    def _search_files(self):
        keyword = bool(
            self.release.get("search") and _inside(self.folder, "search.sqlite").is_file()
        )
        return keyword, bool(keyword and _inside(self.folder, "vectors.npy").is_file())

    def availability(
        self, document_id: str | None, *, include_search=True, include_identity=False
    ) -> dict:
        """Installed capabilities within the caller's checked catalogue snapshot."""
        row = (
            self.catalog.execute(
                "SELECT source_path,sha256 FROM documents WHERE document_id=?", (document_id,)
            ).fetchone()
            if document_id
            else None
        )
        path = _inside(self.root, row["source_path"]) if row and row["source_path"] else None
        file_available = bool(path and path.is_file())
        item = self.documents.get(document_id)
        if item and row and item["file_sha256"] != row["sha256"]:
            raise ValueError("Selected document content identity changed")
        readable = bool(item and _inside(self.root, item["relative_path"]).is_file())
        basic = {"file_available": file_available, "readable": readable}
        if include_identity and row:
            if row["sha256"]:
                basic["file_sha256"] = row["sha256"]
            if path and path.suffix:
                basic["source_format"] = path.suffix.removeprefix(".").lower()
        if not include_search:
            return basic
        keyword, semantic = self._search_files if readable else (False, False)
        searchable_text = bool(readable and item.get("counts", {}).get("prose_blocks", 0) > 0)
        return {
            **basic,
            "keyword_searchable": searchable_text and keyword,
            "semantic_searchable": searchable_text and semantic,
        }

    def installed_coverage(self):
        """Check installation paths. No verification of postings, vectors or model runtime."""
        self.check()
        counts = Counter()
        for did, record in self.documents.items():
            installed = self.availability(did)
            counts.update(key for key, available in installed.items() if available)
            if installed["keyword_searchable"]:
                counts["rows"] += record["counts"]["prose_blocks"]
        self.check()
        return {
            "release": self.release["id"],
            "documents": self.catalog.execute("SELECT count(*) FROM documents").fetchone()[0],
            "selected_readings": len(self.documents),
            "readable_documents": counts["readable"],
            "lexical_documents": counts["keyword_searchable"],
            "lexical_rows": counts["rows"],
            "hybrid_documents": counts["semantic_searchable"],
            "hybrid_artifacts_present": self._search_files[1],
            "hybrid_runtime_checked": False,
            "index_verified": False,
        }

    def holdings(self):
        """Summarize works without loading their abstracts or curation histories."""
        self.check()
        categories, priorities, availability = Counter(), Counter(), Counter()
        for did, priority, labels in self.catalog.execute(
            "SELECT s.selected_document_id,c.priority,json_extract(c.record,'$.categories') "
            "FROM works w LEFT JOIN work_classifications c USING(work_id) "
            "LEFT JOIN work_selections s USING(work_id)"
        ):
            categories.update(json.loads(labels or "[]") or ["unclassified"])
            priorities[priority or "unclassified"] += 1
            availability.update(self.availability(did))
        self.check()
        return {
            "work_count": priorities.total(),
            "categories": dict(categories),
            "priorities": dict(priorities),
            "availability_counts": {
                key: availability[key]
                for key in (
                    "file_available",
                    "readable",
                    "keyword_searchable",
                    "semantic_searchable",
                )
            },
        }

    def document_source(self, document_id: str) -> dict:
        """Read selected-file metadata without requiring parsed text or an index."""
        self.check()
        row = self.catalog.execute(
            "SELECT d.sha256 FROM documents d JOIN work_selections s "
            "ON s.selected_document_id=d.document_id AND s.work_id=d.work_id "
            "WHERE d.document_id=?",
            (document_id,),
        ).fetchone()
        if row is None:
            raise LiteratureDocumentNotFound("Document is not selected in the catalogue")
        return self._source({"document_id": document_id, "file_sha256": row["sha256"]})

    def check(self):
        if (self.root / "current.json").read_bytes() != self._pointer:
            raise ValueError("Selected knowledge-base pointer changed")
        version = self.catalog.execute("PRAGMA data_version").fetchone()[0]
        if self._catalog_signature() != self._catalog_stat or version != self._catalog_version:
            self._catalog_stat = _validate_catalog(
                self._catalog_path,
                self.release["catalog_content_sha256"],
                force=version != self._catalog_version,
            )
            self._catalog_version = version

    @cached_property
    def _conflicts(self):
        return _disputed_dois(self._catalog_path, self._catalog_stat)

    def _doi_status(self, identifier):
        if (code := doi(identifier)) and code in self._conflicts:
            return {"doi_conflict": True}
        return {}

    def _catalog_signature(self):
        return catalog_signature(self._catalog_path)

    @contextmanager
    def reader(self, document_id: str):
        """Only checksum-bound shards in the selected release are readable."""
        self.check()
        item = self.documents.get(document_id)
        if item is None:
            self.document_source(document_id)
            raise LiteratureUnavailableError(
                "Selected literature text is not installed; catalogue metadata remains available"
            )
        path = _inside(self.root, item["relative_path"])
        if not path.is_file():
            raise LiteratureUnavailableError(
                "Selected literature text is not installed; catalogue metadata remains available"
            )
        try:
            signature = validate_file(path, item["sqlite_sha256"], sha256)
        except ValueError:
            old = self._readers.pop(document_id, None)
            if old:
                old[1].close()
            raise ValueError("Selected chunk shard changed") from None
        old = self._readers.get(document_id)
        if old is not None and old[0] != signature:
            self._readers.pop(document_id)[1].close()
            old = None
        if old is None:
            self._readers[document_id] = (signature, ChunkReader(path))
        self._readers.move_to_end(document_id)
        while len(self._readers) > 8:
            self._readers.popitem(last=False)[1][1].close()
        yield self._readers[document_id][1]

    def _work_scope(
        self,
        categories: list[str] | None,
        work_ids: list[str] | None,
        priority: str | None = None,
    ) -> tuple[str, list]:
        """One catalogue scope: categories are alternatives; work selection intersects them."""
        if categories is not None and (
            not isinstance(categories, list)
            or any(
                not isinstance(category, str) or category not in CATEGORIES
                for category in categories
            )
        ):
            raise ValueError("Unknown literature category")
        if priority is not None and priority not in PRIORITIES:
            raise ValueError("Unknown literature priority")
        if work_ids is not None and (
            not isinstance(work_ids, list)
            or any(not isinstance(work_id, str) for work_id in work_ids)
        ):
            raise ValueError("Literature work_ids must be a list of strings")
        clauses, parameters = [], []
        if categories is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM work_classification_categories cc "
                "WHERE cc.work_id=w.work_id AND cc.category IN "
                "(SELECT value FROM json_each(?)))"
            )
            parameters.append(json.dumps(categories))
        if work_ids is not None:
            clauses.append("w.work_id IN (SELECT value FROM json_each(?))")
            parameters.append(json.dumps(work_ids))
        if priority is not None:
            clauses.append("c.priority=?")
            parameters.append(priority)
        return " AND ".join(clauses) or "1", parameters

    def catalogue(
        self,
        query: str = "",
        priority: str | None = None,
        *,
        categories: list[str] | None = None,
        work_ids: list[str] | None = None,
    ) -> list[dict]:
        """Work identities, version decisions and classifications; not evidence synthesis."""
        return self.catalogue_page(
            query, priority, categories=categories, work_ids=work_ids, limit=None
        )["items"]

    def catalogue_page(
        self,
        query="",
        priority=None,
        *,
        categories=None,
        work_ids=None,
        offset=0,
        limit=30,
        prefer_p1=False,
    ):
        """Stable page within a release. Recheck availability only for requested works."""
        if offset < 0 or (limit is not None and limit < 1):
            raise ValueError("Invalid catalogue page")
        self.check()
        scope, parameters = self._work_scope(categories, work_ids, priority)
        keys, chapters, fields = catalogue_keys(
            self._catalog_path,
            self._catalog_stat,
            query.strip(),
            scope,
            tuple(parameters),
            prefer_p1,
        )
        page = keys[offset : None if limit is None else offset + limit]
        result = []
        for row in self.catalog.execute(
            "SELECT w.work_id,w.payload,c.record,s.canonical_work_id,"
            "s.selected_document_id,s.status FROM json_each(?) p "
            "JOIN works w ON w.work_id=p.value "
            "LEFT JOIN work_classifications c USING(work_id) "
            "LEFT JOIN work_selections s USING(work_id) ORDER BY p.key",
            (json.dumps(page),),
        ):
            metadata = json.loads(row["payload"])
            classification = json.loads(row["record"]) if row["record"] else {}
            matched = deepcopy(chapters.get(row["selected_document_id"], []))
            result.append(
                {
                    "work_id": row["work_id"],
                    "metadata": metadata,
                    **self._doi_status(metadata.get("doi")),
                    "classification": classification,
                    **({"matched_by": list(fields[row["work_id"]])} if fields else {}),
                    **({"matched_chapters": matched} if matched else {}),
                    "canonical_work_id": row["canonical_work_id"],
                    "document_id": row["selected_document_id"],
                    "status": row["status"],
                    **self.availability(row["selected_document_id"], include_identity=True),
                }
            )
        self.check()
        return {"items": result, "total": len(keys), "offset": offset}

    def read(self, document_id: str, identity: str, *, kind="chunks", adjacent=True) -> dict:
        with self.reader(document_id) as reader:
            value = (
                reader.context(identity, adjacent=adjacent)
                if kind == "chunks"
                else reader.get(kind, identity)
            )
        return self._located_read(self.documents[document_id], value)

    def _located_read(self, item, value):
        locations = ReadingLocations(self.concordance, item["document_id"])
        value = located_content(value, locate=locations.block)
        source = unit_source(
            self._source(item), value.get("hit", value), chapter_measurements=locations.measurements
        )
        return {"source": source, "content": value}

    def reading_context(self, document_id: str, identity: str) -> dict:
        with self.reader(document_id) as reader:
            value = (
                reader.unit_context(identity)
                if identity.startswith("unit:")
                else reader.context(identity, adjacent=True)
            )
        return self._located_read(self.documents[document_id], value)

    def contents(
        self, document_id: str, *, offset=0, limit=40, view="units", chapter_id=None
    ) -> dict:
        """Observed reading entries or ordered source units, both explicitly paginated."""
        if view not in {"overview", "units"}:
            raise ValueError("Unknown literature contents view")
        with self.reader(document_id) as reader:
            if chapter_id is None:
                page = (reader.overview if view == "overview" else reader.contents)(
                    offset=offset, limit=limit
                )
                chapter = None
            else:
                chapter = self.concordance.chapter(document_id, chapter_id)
                if not chapter:
                    raise KeyError("Unknown publication chapter")
                if offset < 0 or limit <= 0:
                    raise ValueError("Invalid chapter range")
                if view == "overview":
                    page = self.concordance.overview(
                        document_id, chapter_id, offset=offset, limit=limit
                    )
                else:
                    start = chapter["start_offset"]
                    total = chapter["end_offset"] - start
                    units = (
                        reader.contents(offset=start + offset, limit=min(limit, total - offset))[
                            "units"
                        ]
                        if offset < total
                        else []
                    )
                    page = {
                        "offset": offset,
                        "total": total,
                        "next_offset": offset + limit if offset + limit < total else None,
                        "units": units,
                    }
        source = self._source(self.documents[document_id])
        locations = ReadingLocations(self.concordance, document_id, chapter)
        if chapter:
            source = unit_source(
                source,
                locations.block({"chapter": chapter["chapter"]}),
                chapter_measurements=locations.measurements,
            )
        if view == "overview":
            page["entries"] = [located_block(entry) for entry in page["entries"]]
        else:
            page["units"] = [locations.block(unit) for unit in page["units"]]
            if not chapter and locations.measurements:
                page["chapter_measurements"] = locations.measurements
        return {"source": source, **page}

    def quote(self, document_id, unit_id, start, end, text_sha256):
        with self.reader(document_id) as reader:
            quote = reader.quote(unit_id, start, end, text_sha256)
        reading = self._located_read(self.documents[document_id], quote)
        return {**reading["content"], "source": reading["source"]}

    def close(self) -> None:
        for _, reader in self._readers.values():
            reader.close()
        self._readers.clear()
        if "index" in self.__dict__:
            self.index.close()
        self.catalog.close()

    def __enter__(self) -> LiteratureKnowledgeBase:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _source(self, hit: dict) -> dict:
        row = self.catalog.execute(
            "SELECT d.work_id,d.sha256,d.source_path,d.title,d.authors,d.year,"
            "d.doi,d.venue,c.record,w.payload "
            "FROM documents d JOIN works w USING(work_id) "
            "LEFT JOIN work_classifications c USING(work_id) "
            "WHERE d.document_id=?",
            (hit["document_id"],),
        ).fetchone()
        if (
            row is None
            or ("work_id" in hit and row["work_id"] != hit["work_id"])
            or row["sha256"] != hit["file_sha256"]
        ):
            raise ValueError("Search hit no longer matches catalogue identity")
        path = _inside(self.root, row["source_path"])
        source_format = path.suffix.removeprefix(".").lower()
        source = {
            "work_id": row["work_id"],
            "document_id": hit["document_id"],
            "file_sha256": row["sha256"],
            "source_path": str(path),
            "source_format": source_format,
            "title": row["title"],
            "authors": json.loads(row["authors"]),
            "year": row["year"],
            "doi": row["doi"],
            **self._doi_status(row["doi"]),
            "venue": row["venue"],
            "classification": {
                key: value
                for key, value in (json.loads(row["record"]) if row["record"] else {}).items()
                if key in {"categories", "priority", "reason"}
            },
        }
        metadata = json.loads(row["payload"])
        for key in ("edition", "isbn", "publisher", "volume", "issue", "pages"):
            if metadata.get(key):
                source[key] = metadata[key]
        if reading_id := self.documents.get(hit["document_id"], {}).get("reading_id"):
            source["reading_id"] = reading_id
        if source_format == "pdf":
            source["pdf_path"] = str(path)
            source["location_kind"] = "page"
        elif source_format == "html":
            source["location_kind"] = "chapter"
        return source

    def hit(self, ordinal: int, *, adjacent: bool = False) -> dict:
        hit = self.index.get(ordinal)
        with self.reader(hit["document_id"]) as with_chunk:
            context = with_chunk.context(hit["chunk_id"], adjacent=adjacent)
        block = context["hit"]
        if (
            block["id"] != hit["chunk_id"]
            or block["document_id"] != hit["document_id"]
            or block.get("pages", []) != hit["pages"]
            or block.get("section_path", []) != hit["section_path"]
            or block["search_text"] != hit["text"]
            or text_hash(hit["text"]) != hit["text_sha256"]
        ):
            raise ValueError("Search hit and source chunk differ")
        reading = self._located_read(hit, context)
        context, source = reading["content"], reading["source"]
        if source.get("location_kind") == "chapter":
            hit = {k: v for k, v in hit.items() if k not in {"page", "pages"}}
        for key in ("role", "navigation", "publication"):
            if key in context["hit"]:
                hit[key] = context["hit"][key]
        return {"hit": hit, "source": source, "context": context}

    def _retrieve(self, search, limit, *, categories, work_ids, priority, trace):
        """Apply explicit catalogue filters before channel candidate selection."""
        self.check()
        scope, parameters = self._work_scope(categories, work_ids, priority)
        selected = None
        if categories is not None or work_ids is not None or priority is not None:
            scoped = self.catalog.execute(
                "SELECT w.work_id,s.selected_document_id FROM works w "
                "LEFT JOIN work_classifications c USING(work_id) "
                "LEFT JOIN work_selections s USING(work_id) "
                f"WHERE {scope} ORDER BY w.work_id",
                parameters,
            ).fetchall()
            selected = [row[0] for row in scoped]
            if selected and not any(row[1] in self.documents for row in scoped):
                trace["status"] = "no_selected_text"
                return []
        if limit <= 0 or selected == [] or self.release.get("empty"):
            return []
        return search(selected)[:limit]

    @cached_property
    def preferred_works(self):
        return {
            row[0]
            for row in self.catalog.execute(
                "SELECT work_id FROM work_classifications WHERE priority='P1'"
            )
        }

    def _find(
        self,
        query,
        limit,
        *,
        vector,
        categories,
        work_ids,
        priority,
        prefer_p1,
        group_by,
        chapter_id,
        literal=False,
        trace=None,
        force_semantic=False,
    ):
        from functools import cache

        from research_literature.search.retrieval import materialize, retrieve

        if trace is None:
            trace = {}
        trace.clear()
        trace.update(channels=[], status="not_run")
        if self.release.get("empty"):
            trace["status"] = "empty_library"
        if callable(vector):
            vector = cache(vector)
        ranked = self._retrieve(
            lambda scope: retrieve(
                self,
                query,
                limit,
                scope,
                vector=vector,
                chapter_id=chapter_id,
                group_by=group_by,
                prefer_p1=prefer_p1,
                literal=literal,
                trace=trace,
                force_semantic=force_semantic,
            ),
            limit,
            trace=trace,
            categories=categories,
            work_ids=work_ids,
            priority=priority,
        )
        if trace["channels"]:
            trace["status"] = "matches" if ranked else "no_matches"
        return [materialize(self, item) for item in ranked]

    def lexical(
        self,
        query: str,
        limit: int = 20,
        *,
        categories: list[str] | None = None,
        work_ids: list[str] | None = None,
        priority: str | None = None,
        chapter_id: str | None = None,
        group_by: str = "passage",
        prefer_p1: bool = False,
        literal: bool = False,
        trace: dict | None = None,
    ) -> list[dict]:
        return self._find(
            query,
            limit,
            vector=None,
            trace=trace,
            literal=literal,
            categories=categories,
            work_ids=work_ids,
            priority=priority,
            chapter_id=chapter_id,
            group_by=group_by,
            prefer_p1=prefer_p1,
        )

    def hybrid(
        self,
        query: str,
        vector,
        limit: int = 20,
        *,
        categories: list[str] | None = None,
        work_ids: list[str] | None = None,
        priority: str | None = None,
        chapter_id: str | None = None,
        group_by: str = "passage",
        prefer_p1: bool = False,
        trace: dict | None = None,
        force_semantic: bool = False,
    ) -> list[dict]:
        """Pass a query vector or a zero-argument supplier, called only for open searches."""
        return self._find(
            query,
            limit,
            vector=vector,
            trace=trace,
            force_semantic=force_semantic,
            categories=categories,
            work_ids=work_ids,
            priority=priority,
            chapter_id=chapter_id,
            group_by=group_by,
            prefer_p1=prefer_p1,
        )

    def rerank(self, query, hits, scorer, *, instruction=None) -> list[dict]:
        """Score source-bound hit text with an injected callable, retaining retrieval metadata."""
        hits = list(hits)
        if not hits:
            return []
        documents = [item["hit"]["text"] for item in hits]
        scores = scorer(query, documents, instruction=instruction)
        try:
            scores = np.asarray(list(scores), dtype=float)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Reranker scores must be finite numbers") from exc
        if scores.shape != (len(hits),):
            raise ValueError("Reranker score count must match hit count")
        if not np.isfinite(scores).all():
            raise ValueError("Reranker scores must be finite numbers")
        ordered = sorted(range(len(hits)), key=lambda i: -scores[i])
        return [
            hits[i]
            | {"ranking": dict(hits[i].get("ranking", {}), relevance_score=float(scores[i]))}
            for i in ordered
        ]

    def verify_index(self) -> dict:
        self.check()
        return verify_release(self.folder)


def material_metadata(root: Path, work_id: str, release: str) -> dict:
    """Read catalogue metadata bound to the current release, without opening the index or text."""
    root = Path(root).resolve()
    pointer = (root / "current.json").read_bytes()
    with LiteratureKnowledgeBase(root) as library:
        row = library.catalog.execute(
            "SELECT w.payload,s.* FROM works w "
            "LEFT JOIN work_selections s USING(work_id) WHERE w.work_id=?",
            (work_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Work is not in the selected catalogue")
        metadata = json.loads(row["payload"])
        document_id = row["selected_document_id"]
        if not library.accepts_reading(release, document_id):
            raise ValueError("Source release changed")
        file_sha256 = None
        if document_id is not None:
            source = library.document_source(document_id)
            if source["work_id"] != work_id:
                raise ValueError("Selected document differs from catalogue work")
            metadata = source
            file_sha256 = source["file_sha256"]
        availability = library.availability(document_id)
        doi_status = library._doi_status(metadata.get("doi"))
        canonical = dict(row).get("canonical_work_id")
        reading_id = library.documents.get(document_id, {}).get("reading_id")
        library.check()
        if (root / "current.json").read_bytes() != pointer:
            raise ValueError("Source release changed during reading")
    return dict(
        work_id=work_id,
        canonical_work_id=canonical or work_id,
        reading_id=reading_id,
        release=release,
        document_id=document_id,
        title=metadata["title"],
        authors=metadata.get("authors", []),
        year=metadata.get("year"),
        doi=metadata.get("doi"),
        file_sha256=file_sha256,
        **doi_status,
        **availability,
    )
