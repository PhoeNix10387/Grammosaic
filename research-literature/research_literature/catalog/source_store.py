"""Versioned source reading and citation contracts, independent of retrieval models."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from research_literature.releases import catalog_path


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def identity(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    work_id: str = Field(min_length=1)
    document_id: str | None = None
    file_sha256: str | None = None
    representation_id: str | None = None
    passage_id: str | None = None
    text_sha256: str | None = None
    quote: str | None = None

    @model_validator(mode="after")
    def precise(self):
        if self.file_sha256 and not self.document_id:
            raise ValueError("File identities require a document")
        if self.document_id and not self.file_sha256:
            raise ValueError("Document references require a file identity")
        if any((self.passage_id, self.representation_id, self.text_sha256, self.quote)) and not all(
            (
                self.document_id,
                self.file_sha256,
                self.passage_id,
                self.representation_id,
                self.text_sha256,
            )
        ):
            raise ValueError("Precise citations require a complete versioned source position")
        return self


class CitationBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consumer: Literal["docs", "skill", "research"]
    location: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    source: SourceReference
    research_id: str | None = None
    judgment: str | None = None

    @model_validator(mode="after")
    def private_context(self):
        if self.consumer == "research" and not self.research_id:
            raise ValueError("Research citations require private research context")
        if self.consumer != "research" and (self.research_id or self.judgment):
            raise ValueError("Research judgments do not belong in public bindings")
        return self


class ReadingManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(min_length=1)
    collections: list[str] = Field(default_factory=list)
    citations: list[CitationBinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def skill_citations_only(self):
        if any(binding.consumer != "skill" for binding in self.citations):
            raise ValueError("Reading manifests contain skill citations, not research context")
        return self


SCHEMA = """
CREATE TABLE works(work_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE aliases(alias TEXT PRIMARY KEY, work_id TEXT NOT NULL REFERENCES works,
 payload TEXT NOT NULL);
CREATE TABLE document_state(document_id TEXT PRIMARY KEY REFERENCES documents(document_id),
 file_available INTEGER NOT NULL, parse_status TEXT NOT NULL, search_allowed INTEGER NOT NULL,
 hybrid_indexed INTEGER NOT NULL, active_representation TEXT, reading_status TEXT NOT NULL);
CREATE TABLE representations(id TEXT PRIMARY KEY,
 document_id TEXT NOT NULL REFERENCES documents(document_id),
 file_sha256 TEXT NOT NULL, parser TEXT NOT NULL, path TEXT NOT NULL,
 status TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE source_passages(id TEXT PRIMARY KEY, original_id TEXT NOT NULL,
 representation_id TEXT NOT NULL REFERENCES representations, document_id TEXT NOT NULL,
 work_id TEXT NOT NULL, payload TEXT NOT NULL, text_sha256 TEXT NOT NULL);
CREATE INDEX source_original ON source_passages(original_id);
CREATE INDEX source_document ON source_passages(document_id);
CREATE TABLE collections(id TEXT PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE collection_members(collection_id TEXT NOT NULL REFERENCES collections,
 source_json TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(collection_id,source_json));
CREATE TABLE topics(id TEXT PRIMARY KEY, description TEXT NOT NULL);
CREATE TABLE work_topics(work_id TEXT NOT NULL REFERENCES works,
 topic_id TEXT NOT NULL REFERENCES topics,
 PRIMARY KEY(work_id,topic_id));
CREATE TABLE public_bindings(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
CREATE TABLE identity_candidates(left_work TEXT NOT NULL,right_work TEXT NOT NULL,
 reason TEXT NOT NULL,
 PRIMARY KEY(left_work,right_work));
"""


def initialize_sources(db):
    """Explicit migration entry only; never called by readers."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='representations'").fetchone():
        raise ValueError("Source schema already installed")
    db.executescript(SCHEMA)
    db.execute("UPDATE metadata SET value='4' WHERE key='schema_version'")


def register_representation(db, document, bundle, path, parser, status="complete", details=None):
    representation = identity([document["sha256"], parser, bundle])
    db.execute(
        "INSERT OR IGNORE INTO representations VALUES (?,?,?,?,?,?,?)",
        (
            representation,
            document["document_id"],
            document["sha256"],
            parser,
            path,
            status,
            encoded(details or {}),
        ),
    )
    for parent in bundle.get("parents", []):
        pid = identity([representation, parent["id"]])
        digest = hashlib.sha256(parent["text"].encode()).hexdigest()
        db.execute(
            "INSERT OR IGNORE INTO source_passages VALUES (?,?,?,?,?,?,?)",
            (
                pid,
                parent["id"],
                representation,
                document["document_id"],
                document["work_id"],
                encoded(parent),
                digest,
            ),
        )
    return representation


class SourceStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(catalog_path(self.root).as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    def path(self, relative):
        result = (self.root / relative).resolve()
        if not result.is_relative_to(self.root):
            raise ValueError("Source path leaves literature root")
        return result

    def classifications(self, *, category=None, priority=None, work_id=None):
        """Current work-level catalogue classification, independent of retrieval indexes."""
        from research_literature.catalog.curation import classifications

        return classifications(self.root, category=category, priority=priority, work_id=work_id)

    def selection(self, work_id):
        from research_literature.preparation.selection import selection

        return selection(self.root, work_id)

    def work(self, work_id):
        """Read current bibliography, including sources without a local document."""
        with self.connect() as db:
            row = db.execute("SELECT payload FROM works WHERE work_id=?", (work_id,)).fetchone()
            if row is None:
                raise KeyError(work_id)
            return {
                "work_id": work_id,
                "bibliography": json.loads(row["payload"]),
                "classification": next(iter(self.classifications(work_id=work_id)), None),
                "selection": self.selection(work_id),
                "document_ids": [
                    document[0]
                    for document in db.execute(
                        "SELECT document_id FROM documents WHERE work_id=? ORDER BY document_id",
                        (work_id,),
                    )
                ],
            }

    def document(self, document_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM documents WHERE document_id=?", (document_id,)
            ).fetchone()
            if not row:
                raise KeyError(document_id)
            return dict(row)

    def passage(self, identifier):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM source_passages WHERE id=? OR original_id=?",
                (identifier, identifier),
            ).fetchall()
            if len(rows) != 1:
                raise (
                    ValueError("Ambiguous passage alias; use its versioned ID")
                    if rows
                    else KeyError(identifier)
                )
            result = dict(rows[0])
            result["payload"] = json.loads(result["payload"])
            return result

    def headings(self, document_id, representation_id=None):
        with self.connect() as db:
            if representation_id is None:
                row = db.execute(
                    "SELECT active_representation FROM document_state WHERE document_id=?",
                    (document_id,),
                ).fetchone()
                if not row:
                    raise KeyError(document_id)
                representation_id = row[0]
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM source_passages WHERE document_id=? AND representation_id=?",
                    (document_id, representation_id),
                )
            ]

    def reference(self, identifier):
        passage = self.passage(identifier)
        document = self.document(passage["document_id"])
        return SourceReference(
            work_id=passage["work_id"],
            document_id=passage["document_id"],
            file_sha256=document["sha256"],
            representation_id=passage["representation_id"],
            passage_id=passage["id"],
            text_sha256=passage["text_sha256"],
        )

    def resolve_alias(self, alias):
        with self.connect() as db:
            row = db.execute("SELECT work_id FROM aliases WHERE alias=?", (alias,)).fetchone()
            if not row:
                raise KeyError(alias)
            return SourceReference(work_id=row[0])

    def validate(self, reference: SourceReference):
        result = {"identity": False, "version": None, "position": None, "quote": None}
        with self.connect() as db:
            result["identity"] = bool(
                db.execute("SELECT 1 FROM works WHERE work_id=?", (reference.work_id,)).fetchone()
            )
        if reference.document_id:
            try:
                document = self.document(reference.document_id)
                result["identity"] = result["identity"] and document["work_id"] == reference.work_id
                result["version"] = document["sha256"] == reference.file_sha256
            except KeyError:
                result["identity"] = False
                result["version"] = False
        if reference.passage_id:
            try:
                p = self.passage(reference.passage_id)
                result["position"] = (
                    p["representation_id"] == reference.representation_id
                    and p["document_id"] == reference.document_id
                    and p["text_sha256"] == reference.text_sha256
                    and hashlib.sha256(p["payload"]["text"].encode()).hexdigest()
                    == reference.text_sha256
                    and p["work_id"] == reference.work_id
                )
                if reference.quote is not None:
                    result["quote"] = reference.quote in p["payload"]["text"]
            except (KeyError, ValueError):
                result["position"] = False
                result["quote"] = False if reference.quote is not None else None
        return result

    def lexical(self, query, limit=20):
        if (self.root / "current.json").is_file():
            raise ValueError("Use LiteratureKnowledgeBase.lexical on a selected release")
        terms = re.findall(r"\w+", query)
        if not terms:
            return {"mode": "lexical", "hits": [], "coverage": self.coverage()}
        path = self.root / "search/lexical.sqlite"
        if limit < 1:
            raise ValueError("Search limit must be positive")
        if not path.is_file():
            return {
                "mode": "lexical",
                "status": "not_built",
                "hits": [],
                "coverage": self.coverage(),
            }
        with self.connect() as db:
            db.execute("ATTACH DATABASE ? AS lexical", (path.as_uri() + "?mode=ro",))
            rows = db.execute(
                "SELECT l.id FROM lexical.passages l JOIN source_passages p ON p.id=l.id "
                "JOIN document_state s ON s.document_id=p.document_id "
                "WHERE passages MATCH ? AND s.search_allowed=1 "
                "AND p.representation_id=s.active_representation ORDER BY bm25(passages) LIMIT ?",
                (" OR ".join('"' + t + '"' for t in terms), limit),
            ).fetchall()
        return {
            "mode": "lexical",
            "hits": [self.reference(r[0]) for r in rows],
            "coverage": self.coverage(),
        }

    def search_allowed(self, passage_id):
        passage = self.passage(passage_id)
        with self.connect() as db:
            row = db.execute(
                "SELECT search_allowed,active_representation FROM document_state "
                "WHERE document_id=?",
                (passage["document_id"],),
            ).fetchone()
            return bool(row and row[0] and row[1] == passage["representation_id"])

    def coverage(self):
        """Describe installed components separately from the full verification command."""
        if (self.root / "current.json").is_file():
            from research_literature.search.knowledge_base import LiteratureKnowledgeBase

            with LiteratureKnowledgeBase(self.root) as library:
                return library.installed_coverage()
        return self._staging_coverage()

    def _staging_coverage(self):
        lexical_path = self.root / "search/lexical.sqlite"
        hybrid_present = all(
            (self.root / "search" / name).is_file()
            for name in ("retrieval.sqlite", "embeddings.npy", "manifest.json")
        )
        with self.connect() as db:
            lexical_count = 0
            if lexical_path.is_file():
                db.execute("ATTACH DATABASE ? AS lexical", (lexical_path.as_uri() + "?mode=ro",))
                lexical_count = db.execute(
                    "SELECT count(DISTINCT p.document_id) FROM lexical.passages l "
                    "JOIN source_passages p ON p.id=l.id JOIN document_state s USING(document_id) "
                    "WHERE s.search_allowed=1 AND p.representation_id=s.active_representation"
                ).fetchone()[0]
            registered = db.execute(
                "SELECT count(*) FROM document_state WHERE hybrid_indexed=1 AND search_allowed=1"
            ).fetchone()[0]
            return {
                "documents": db.execute("SELECT count(*) FROM documents").fetchone()[0],
                "registered_hybrid_documents": registered,
                "hybrid_documents": registered if hybrid_present else 0,
                "hybrid_artifacts_present": hybrid_present,
                "hybrid_runtime_checked": False,
                "lexical_documents": lexical_count,
            }

    def save_public_binding(self, binding: CitationBinding):
        if binding.consumer == "research":
            raise ValueError("Private research evidence must be persisted by its research owner")
        if any(v is False for v in self.validate(binding.source).values()):
            raise ValueError("Unresolved citation")
        with sqlite3.connect(catalog_path(self.root, write=True)) as db:
            db.execute(
                "INSERT OR REPLACE INTO public_bindings VALUES (?,?)",
                (
                    identity([binding.consumer, binding.location, binding.source.model_dump()]),
                    binding.model_dump_json(),
                ),
            )

    def validate_manifest(self, manifest: ReadingManifest):
        with self.connect() as db:
            for name in manifest.collections:
                if not db.execute("SELECT 1 FROM collections WHERE id=?", (name,)).fetchone():
                    raise KeyError(name)
        return [self.validate(b.source) for b in manifest.citations]

    def export_references(self):
        with self.connect() as db:
            row = db.execute(
                "SELECT value FROM metadata WHERE key='project_catalog_meta'"
            ).fetchone()
            header = json.loads(row[0]) if row else {}
            return {
                **header,
                "generated_from": "Unified literature catalogue",
                "schema_version": 1,
                "records": [
                    self._export_record(r)
                    for r in db.execute(
                        "SELECT a.alias,a.work_id,a.payload,w.payload AS bibliography "
                        "FROM aliases a JOIN works w USING(work_id) "
                        "WHERE a.alias LIKE ? ORDER BY a.alias",
                        ("project:%",),
                    )
                ],
            }

    @staticmethod
    def _export_record(row):
        record = json.loads(row["payload"])
        work = json.loads(row["bibliography"])
        fields = (
            "title",
            "authors",
            "editors",
            "year",
            "published_date",
            "doi",
            "venue",
            "publisher",
            "volume",
            "issue",
            "pages",
            "article_number",
            "isbn",
            "issn",
            "bibliographic_url",
            "resource_type",
            "author_keywords",
            "provider_subjects",
        )
        bibliography = {key: work[key] for key in fields if key in work}
        # Handbook citation prose remains its edition's evidence. The separate
        # current bibliography is authoritative for live discovery and export.
        if "citation" in record:
            record["handbook_citation"] = record["citation"]
        record.update(bibliography)
        if "bibliographic_url" in bibliography:
            record["url"] = bibliography["bibliographic_url"]
        record.update(
            alias=row["alias"],
            work_id=row["work_id"],
            source={"work_id": row["work_id"]},
            bibliography=bibliography,
        )
        return record

    def set_topic(self, work_id, topic, description=""):
        with sqlite3.connect(catalog_path(self.root, write=True)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("INSERT OR IGNORE INTO topics VALUES (?,?)", (topic, description))
            db.execute("INSERT OR IGNORE INTO work_topics VALUES (?,?)", (work_id, topic))

    def add_member(self, collection, description, source: SourceReference, reason):
        if any(v is False for v in self.validate(source).values()):
            raise ValueError("Unresolved collection member")
        with sqlite3.connect(catalog_path(self.root, write=True)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("INSERT OR IGNORE INTO collections VALUES (?,?)", (collection, description))
            db.execute(
                "INSERT OR REPLACE INTO collection_members VALUES (?,?,?)",
                (collection, source.model_dump_json(), reason),
            )

    def set_topics(self, work_id, topics: dict[str, str]):
        """Apply an explicit curator decision, without reclassifying any other work."""
        with sqlite3.connect(catalog_path(self.root, write=True)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            if not db.execute("SELECT 1 FROM works WHERE work_id=?", (work_id,)).fetchone():
                raise KeyError(work_id)
            db.execute("DELETE FROM work_topics WHERE work_id=?", (work_id,))
            for topic, description in topics.items():
                db.execute(
                    "INSERT INTO topics VALUES (?,?) ON CONFLICT(id) "
                    "DO UPDATE SET description=excluded.description",
                    (topic, description),
                )
                db.execute("INSERT INTO work_topics VALUES (?,?)", (work_id, topic))

    def set_resource_type(self, work_id, resource_type):
        if not resource_type.strip():
            raise ValueError("A resource type is required")
        with sqlite3.connect(catalog_path(self.root, write=True)) as db:
            row = db.execute("SELECT payload FROM works WHERE work_id=?", (work_id,)).fetchone()
            if not row:
                raise KeyError(work_id)
            value = json.loads(row[0])
            value["resource_type"] = resource_type
            db.execute("UPDATE works SET payload=? WHERE work_id=?", (encoded(value), work_id))

    def remove_member(self, collection, source: SourceReference):
        with sqlite3.connect(catalog_path(self.root, write=True)) as db:
            db.execute(
                "DELETE FROM collection_members WHERE collection_id=? AND source_json=?",
                (collection, source.model_dump_json()),
            )


def build_lexical(root):
    catalog_path(root, write=True)
    target = root / "search/lexical.sqlite"
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with SourceStore(root).connect() as source, sqlite3.connect(target) as db:
        db.execute("CREATE VIRTUAL TABLE passages USING fts5(id UNINDEXED,text)")
        for row in source.execute(
            "SELECT p.id,p.payload FROM source_passages p JOIN document_state s USING(document_id) "
            "WHERE s.search_allowed=1 AND p.representation_id=s.active_representation"
        ):
            db.execute("INSERT INTO passages VALUES (?,?)", (row[0], json.loads(row[1])["text"]))
