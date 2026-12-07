"""The selected, read-only literature foundation and its source-linked search entry."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import OrderedDict
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path

import numpy as np

from research_literature.catalog.curation import CATEGORIES, PRIORITIES
from research_literature.errors import LiteratureDocumentNotFound, LiteratureUnavailableError
from research_literature.reading.chunks import ChunkReader, located_block, located_content
from research_literature.reading.identity import sha256, text_hash
from research_literature.reading.validation import (
    catalog_signature,
    validate_catalog,
    validate_file,
)
from research_literature.search.index import LiteratureSearchIndex, verify_release


def _inside(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Knowledge-base path must be relative")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("Knowledge-base path escapes the literature root")
    return resolved


def _component(root: Path, item: dict) -> tuple[Path, dict]:
    path = _inside(root, item["manifest"])
    if sha256(path) != item["sha256"]:
        raise ValueError(f"Knowledge-base component manifest changed: {path}")
    return path.parent, json.loads(path.read_text())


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


def _selected_descriptor(root: Path, *, reuse_validation=False) -> dict:
    """Bind the catalogue independently of optional reading and search assets."""
    root = Path(root).resolve()
    pointer = json.loads((root / "current.json").read_text())
    path = _inside(root, pointer["release"])
    if sha256(path) != pointer["sha256"]:
        raise ValueError("Knowledge-base release descriptor changed")
    release = json.loads(path.read_text())
    if release.get("schema") != "literature-knowledge-base-v1" or release.get("status") != "locked":
        raise ValueError("Unsupported knowledge-base release")
    if reuse_validation:
        _validate_catalog(root / "catalog.sqlite", release["catalog_content_sha256"])
    elif catalog_content_sha256(root / "catalog.sqlite") != release["catalog_content_sha256"]:
        raise ValueError("Selected catalogue changed; create and audit a new release")
    return release


def selected_release(root: Path) -> dict:
    """Explicit full-chain validation for maintenance; ordinary readers load what they use."""
    root = Path(root).resolve()
    release = _selected_descriptor(root)
    if release.get("empty"):
        return release | {"_components": {}}
    components = {}
    for name in ("parsed", "chunks", "embeddings", "search"):
        components[name] = _component(root, release[name])
    parsed, chunks, embeddings, search = (components[name][1] for name in components)
    if parsed["status"] != "complete" or parsed.get("pending_document_ids"):
        raise ValueError("Selected parse is incomplete")
    if any(x["status"] != "complete_not_selected" for x in (chunks, embeddings, search)):
        raise ValueError("Selected downstream component is incomplete")
    parse_by_id = {x["document_id"]: x for x in parsed["documents"]}
    chunk_ids = [x["document_id"] for x in chunks["documents"]]
    embedding_ids = [x["document_id"] for x in embeddings["documents"]]
    if len(parse_by_id) != len(parsed["documents"]) or set(chunk_ids) != set(parse_by_id):
        raise ValueError("Selected parse/chunk document set differs")
    if chunk_ids != embedding_ids or len(chunk_ids) != len(set(chunk_ids)):
        raise ValueError("Selected chunk/embedding document order differs")
    if len(chunk_ids) != search["documents"]:
        raise ValueError("Selected document identity mismatch")
    for chunk in chunks["documents"]:
        parsed_doc = parse_by_id[chunk["document_id"]]
        chosen = parsed_doc["versions"][parsed_doc["preferred"]] + "/document.json"
        if (
            chunk["file_sha256"] != parsed_doc["file_sha256"]
            or chunk["preferred"] != parsed_doc["preferred"]
            or chunk["parse_sha256"] != parsed_doc["files"][chosen]["sha256"]
        ):
            raise ValueError("Selected chunk/parse identity mismatch")
    if search["chunk_manifest_sha256"] != release["chunks"]["sha256"]:
        raise ValueError("Search/chunk release mismatch")
    if search["embedding_manifest_sha256"] != release["embeddings"]["sha256"]:
        raise ValueError("Search/embedding release mismatch")
    if search["profile"] != embeddings["profile"] or search["rows"] != sum(
        x["row_count"] for x in embeddings["documents"]
    ):
        raise ValueError("Selected retrieval profile or row coverage mismatch")
    if any(
        left["file_sha256"] != right["file_sha256"]
        for left, right in zip(chunks["documents"], embeddings["documents"], strict=True)
    ):
        raise ValueError("Chunk/embedding PDF identity mismatch")
    return release | {"_components": components}


class LiteratureKnowledgeBase:
    """Current foundation entry. Query encoding is injected and never loads a model implicitly."""

    def __init__(self, literature_root: Path):
        self.root = Path(literature_root).resolve()
        self.release = _selected_descriptor(self.root, reuse_validation=True)
        self._components = {}
        self._readers = OrderedDict()
        self.catalog = sqlite3.connect(
            (self.root / "catalog.sqlite").as_uri() + "?mode=ro", uri=True
        )
        self.catalog.row_factory = sqlite3.Row
        self._pointer = (self.root / "current.json").read_bytes()
        self._catalog_stat = _validate_catalog(
            self.root / "catalog.sqlite",
            self.release["catalog_content_sha256"],
        )
        self._catalog_version = self.catalog.execute("PRAGMA data_version").fetchone()[0]

    def component(self, name: str):
        """Return a selected component when installed; malformed assets remain errors."""
        if name not in self._components:
            item = self.release.get(name)
            if item is None or not _inside(self.root, item["manifest"]).is_file():
                self._components[name] = None
            else:
                self._components[name] = _component(self.root, item)
        return self._components[name]

    @cached_property
    def documents(self):
        component = self.component("chunks")
        if component is None:
            return {}
        self._chunks, manifest = component
        return {item["document_id"]: item for item in manifest["documents"]}

    def _search_component(self):
        component = self.component("search")
        if component is not None:
            manifest = component[1]
            if manifest["chunk_manifest_sha256"] != self.release["chunks"]["sha256"]:
                raise ValueError("Search/chunk release mismatch")
        return component

    @cached_property
    def index(self):
        self.check()
        component = self._search_component()
        if component is None:
            raise LiteratureUnavailableError(
                "Literature search index is not installed; catalogue and text remain available"
            )
        if not (component[0] / "index.sqlite").is_file():
            raise LiteratureUnavailableError(
                "Literature search database is not installed; catalogue and text remain available"
            )
        return LiteratureSearchIndex(component[0])

    @cached_property
    def _search_files(self):
        search = self._search_component()
        keyword = bool(search and (search[0] / "index.sqlite").is_file())
        return keyword, bool(keyword and (search[0] / "vectors.npy").is_file())

    def availability(self, document_id: str | None, *, include_search=True) -> dict:
        """Installed capabilities within the caller's checked catalogue snapshot."""
        row = (
            self.catalog.execute(
                "SELECT source_path,sha256 FROM documents WHERE document_id=?", (document_id,)
            ).fetchone()
            if document_id
            else None
        )
        file_available = bool(row and _inside(self.root, row["source_path"]).is_file())
        item = self.documents.get(document_id)
        if item and row and item["file_sha256"] != row["sha256"]:
            raise ValueError("Selected document content identity changed")
        readable = bool(item and _inside(self._chunks, item["relative_path"]).is_file())
        basic = {"file_available": file_available, "readable": readable}
        if not include_search:
            return basic
        keyword, semantic = self._search_files if readable else (False, False)
        searchable_text = bool(readable and item["counts"]["prose_blocks"] > 0)
        return {
            **basic,
            "keyword_searchable": searchable_text and keyword,
            "semantic_searchable": searchable_text and semantic,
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
                self.root / "catalog.sqlite",
                self.release["catalog_content_sha256"],
                force=version != self._catalog_version,
            )
            self._catalog_version = version

    def _catalog_signature(self):
        return catalog_signature(self.root / "catalog.sqlite")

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
        path = _inside(self._chunks, item["relative_path"])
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
        self.check()
        scope, parameters = self._work_scope(categories, work_ids, priority)
        result = []
        for row in self.catalog.execute(
            "SELECT w.work_id,w.payload,c.record,s.canonical_work_id,"
            "s.selected_document_id,s.status FROM works w "
            "LEFT JOIN work_classifications c USING(work_id) "
            "LEFT JOIN work_selections s USING(work_id) "
            f"WHERE {scope} ORDER BY w.work_id",
            parameters,
        ):
            metadata = json.loads(row["payload"])
            classification = json.loads(row["record"]) if row["record"] else {}
            if query.casefold() not in json.dumps(metadata, ensure_ascii=False).casefold():
                continue
            result.append(
                {
                    "work_id": row["work_id"],
                    "metadata": metadata,
                    "classification": classification,
                    "canonical_work_id": row["canonical_work_id"],
                    "document_id": row["selected_document_id"],
                    "status": row["status"],
                    **self.availability(row["selected_document_id"]),
                }
            )
        return result

    def read(self, document_id: str, identity: str, *, kind="chunks", adjacent=True) -> dict:
        with self.reader(document_id) as reader:
            value = (
                reader.context(identity, adjacent=adjacent)
                if kind == "chunks"
                else reader.get(kind, identity)
            )
        return self._located_read(self.documents[document_id], value)

    def _located_read(self, item, value):
        source = self._source(item, location=value.get("hit", value))
        if source.get("location_kind") == "chapter":
            value = located_content(value)
        return {"source": source, "content": value}

    def reading_context(self, document_id: str, identity: str) -> dict:
        with self.reader(document_id) as reader:
            value = (
                reader.unit_context(identity)
                if identity.startswith("unit:")
                else reader.context(identity, adjacent=True)
            )
        return self._located_read(self.documents[document_id], value)

    def contents(self, document_id: str, *, offset=0, limit=40, view="units") -> dict:
        """Observed reading entries or ordered source units, both explicitly paginated."""
        if view not in {"overview", "units"}:
            raise ValueError("Unknown literature contents view")
        with self.reader(document_id) as reader:
            page = (reader.overview if view == "overview" else reader.contents)(
                offset=offset, limit=limit
            )
        source = self._source(self.documents[document_id])
        if source.get("location_kind") == "chapter":
            key = "entries" if view == "overview" else "units"
            page[key] = [located_block(unit) for unit in page[key]]
        return {"source": source, **page}

    def quote(self, document_id, unit_id, start, end, text_sha256):
        with self.reader(document_id) as reader:
            quote = reader.quote(unit_id, start, end, text_sha256)
        return {**quote, "source": self._source(self.documents[document_id], location=quote)}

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

    def _source(self, hit: dict, *, location: dict | None = None) -> dict:
        row = self.catalog.execute(
            "SELECT d.work_id,d.sha256,d.source_path,d.title,d.authors,d.year,d.doi,d.venue,c.record "
            "FROM documents d LEFT JOIN work_classifications c USING(work_id) "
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
            "venue": row["venue"],
            "classification": {
                key: value
                for key, value in (json.loads(row["record"]) if row["record"] else {}).items()
                if key in {"categories", "priority", "reason"}
            },
        }
        if source_format == "pdf":
            source["pdf_path"] = str(path)
            source["location_kind"] = "page"
        elif source_format == "html":
            source["location_kind"] = "chapter"
            if location and location.get("chapter"):
                source["chapter"] = {k: v for k, v in location["chapter"].items() if k != "page_idx"}
        return source

    def hit(self, ordinal: int, *, adjacent: bool = False) -> dict:
        hit = self.index.get(ordinal)
        with self.reader(hit["document_id"]) as with_chunk:
            context = with_chunk.context(hit["chunk_id"], adjacent=adjacent)
        block = context["hit"]
        if (
            block["id"] != hit["chunk_id"]
            or block["document_id"] != hit["document_id"]
            or block["search_text"] != hit["text"]
            or text_hash(hit["text"]) != hit["text_sha256"]
        ):
            raise ValueError("Search hit and source chunk differ")
        reading = self._located_read(hit, context)
        context, source = reading["content"], reading["source"]
        if source.get("location_kind") == "chapter":
            hit = {k: v for k, v in hit.items() if k not in {"page", "pages"}}
        return {"hit": hit, "source": source, "context": context}

    def _retrieve(self, search, limit, *, categories, work_ids, priority):
        """Apply explicit catalogue filters before channel candidate selection."""
        self.check()
        scope, parameters = self._work_scope(categories, work_ids, priority)
        selected = None
        if categories is not None or work_ids is not None or priority is not None:
            selected = [
                row[0]
                for row in self.catalog.execute(
                    "SELECT w.work_id FROM works w "
                    "LEFT JOIN work_classifications c USING(work_id) "
                    f"WHERE {scope} ORDER BY w.work_id",
                    parameters,
                )
            ]
        if limit <= 0 or selected == [] or self.release.get("empty"):
            return []
        return search(selected)[:limit]

    def lexical(
        self,
        query: str,
        limit: int = 20,
        *,
        categories: list[str] | None = None,
        work_ids: list[str] | None = None,
        priority: str | None = None,
    ) -> list[dict]:
        ranked = self._retrieve(
            lambda scope: [
                {"ordinal": ordinal}
                for ordinal, _score in self.index.lexical(query, limit, work_ids=scope)
            ],
            limit,
            categories=categories,
            work_ids=work_ids,
            priority=priority,
        )
        return [self.hit(item["ordinal"]) for item in ranked]

    def hybrid(
        self,
        query: str,
        vector: np.ndarray,
        limit: int = 20,
        *,
        categories: list[str] | None = None,
        work_ids: list[str] | None = None,
        priority: str | None = None,
    ) -> list[dict]:
        ranked = self._retrieve(
            lambda scope: self.index.hybrid(query, vector, limit, work_ids=scope),
            limit,
            categories=categories,
            work_ids=work_ids,
            priority=priority,
        )
        return [self.hit(item["ordinal"]) | {"ranking": item} for item in ranked]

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
        return verify_release(selected_release(self.root)["_components"]["search"][0])


def material_metadata(root: Path, work_id: str, release: str) -> dict:
    """Read catalogue metadata bound to the current release, without opening the index or text."""
    root = Path(root).resolve()
    pointer = (root / "current.json").read_bytes()
    if json.loads(pointer)["sha256"] != release:
        raise ValueError("Source release changed")
    with LiteratureKnowledgeBase(root) as library:
        row = library.catalog.execute(
            "SELECT w.payload,s.selected_document_id FROM works w "
            "LEFT JOIN work_selections s USING(work_id) WHERE w.work_id=?",
            (work_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Work is not in the selected catalogue")
        metadata = json.loads(row["payload"])
        document_id = row["selected_document_id"]
        file_sha256 = None
        if document_id is not None:
            source = library.document_source(document_id)
            if source["work_id"] != work_id:
                raise ValueError("Selected document differs from catalogue work")
            metadata = source
            file_sha256 = source["file_sha256"]
        readable = library.availability(document_id, include_search=False)["readable"]
        library.check()
        if (root / "current.json").read_bytes() != pointer:
            raise ValueError("Source release changed during reading")
    return dict(
        work_id=work_id,
        release=release,
        document_id=document_id,
        title=metadata["title"],
        authors=metadata.get("authors", []),
        year=metadata.get("year"),
        doi=metadata.get("doi"),
        file_sha256=file_sha256,
        readable=readable,
    )
