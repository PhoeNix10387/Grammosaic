"""Selected index reading and verification, independent of index production."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import numpy as np

from research_literature.errors import LiteratureUnavailableError
from research_literature.reading.identity import sha256, text_hash
from research_literature.reading.validation import catalog_signature
from research_literature.search.fusion import fuse_rrf
from research_literature.search.profile import PROFILE


def _readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def _index_files(folder: Path) -> tuple[dict, Path]:
    """Offline worker output and published index share the same SQLite schema."""
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if "search" in manifest:
        spec, path, complete = manifest["search"], folder / "search.sqlite", "complete"
    else:
        spec, path, complete = manifest, folder / "index.sqlite", "complete_not_selected"
    if spec["status"] != complete or spec["profile"] != PROFILE["id"]:
        raise ValueError("Unsupported literature search release")
    return spec, path


def verify_release(release: Path) -> dict:
    """Read back a published index without changing its bytes."""
    release = Path(release)
    manifest, database = _index_files(release)
    if sha256(release / "vectors.npy") != manifest["vectors_sha256"]:
        raise ValueError("Vector index checksum changed")
    if sha256(database) != manifest["database_sha256"]:
        raise ValueError("BM25 index checksum changed")
    vectors = np.load(release / "vectors.npy", mmap_mode="r", allow_pickle=False)
    if (
        vectors.shape != (manifest["rows"], manifest["vector_dimension"])
        or vectors.dtype != np.float32
    ):
        raise ValueError("Vector index shape or dtype changed")
    if not np.isfinite(vectors).all() or not np.allclose(
        np.linalg.norm(vectors, axis=1), 1.0, atol=2e-4
    ):
        raise ValueError("Vector index contains invalid or non-unit rows")
    structural = {}
    with closing(_readonly(database)) as db:
        if database.name == "search.sqlite":
            count = db.execute("SELECT count(*) FROM structures").fetchone()[0]
            if manifest.get("fields") != count:
                raise ValueError("Structural field coverage differs from manifest")
            structural = dict(
                fields=count,
                chapter_rows=db.execute("SELECT count(*) FROM passage_chapters").fetchone()[0],
            )
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("BM25 index integrity failed")
        expected = 0
        for ordinal, text, digest in db.execute(
            "SELECT ordinal,text,text_sha256 FROM passages ORDER BY ordinal"
        ):
            if ordinal != expected or text_hash(text) != digest:
                raise ValueError("Passage row/text identity changed")
            expected += 1
        if expected != manifest["rows"]:
            raise ValueError("Passage coverage differs from manifest")
        for table in ("fts_words", "fts_trigrams"):
            if db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != expected:
                raise ValueError(f"{table} coverage differs")
    return {
        **structural,
        "status": "verified",
        "documents": manifest["documents"],
        "rows": expected,
        "vector_dimension": manifest["vector_dimension"],
    }


_WORDS = re.compile(r"[^\W_]+", re.UNICODE)


_HAN = re.compile(r"[\u3400-\u9fff]+")


_COMMON = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "what",
    "which",
    "with",
}


@lru_cache(maxsize=4)
def _han_vocabulary(signature: tuple) -> tuple[str, ...]:
    """Expand short Han fragments inside unicode61 words without scanning all passages."""
    with closing(_readonly(Path(signature[0][0]))) as db:
        db.execute("CREATE VIRTUAL TABLE temp.tokens USING fts5vocab('main','fts_words','row')")
        return tuple(
            r[0] for r in db.execute("SELECT term FROM tokens WHERE term GLOB '*[㐀-鿿]*'")
        )


class LiteratureSearchIndex:
    """Read-only index access; query encoding and reranking remain separate adapters."""

    def __init__(self, release: Path):
        self.root = Path(release)
        self.manifest, database = _index_files(self.root)
        self.db = _readonly(database)
        self._database = database
        self._vectors = None

    @property
    def vectors(self):
        """Load dense assets only when a caller requests the vector channel."""
        if self._vectors is None:
            path = self.root / "vectors.npy"
            try:
                vectors = np.load(path, mmap_mode="r", allow_pickle=False)
            except FileNotFoundError as exc:
                raise LiteratureUnavailableError(
                    "Dense literature search requires vector index; "
                    "keyword search remains available"
                ) from exc
            if vectors.shape != (self.manifest["rows"], self.manifest["vector_dimension"]):
                raise ValueError("Vector index shape differs from manifest")
            if vectors.dtype != np.float32:
                raise ValueError("Vector index dtype differs from float32")
            self._vectors = vectors
        return self._vectors

    @vectors.setter
    def vectors(self, vectors):
        self._vectors = vectors

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> LiteratureSearchIndex:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def get(self, ordinal: int) -> dict:
        row = self.db.execute("SELECT * FROM passages WHERE ordinal=?", (ordinal,)).fetchone()
        if row is None:
            raise KeyError(ordinal)
        keys = (
            "ordinal",
            "chunk_id",
            "document_id",
            "work_id",
            "file_sha256",
            "shard_path",
            "text_sha256",
            "pages_json",
            "section_json",
            "text",
        )
        result = dict(zip(keys, row, strict=True))
        result["pages"] = json.loads(result.pop("pages_json"))
        result["section_path"] = json.loads(result.pop("section_json"))
        return result

    def dense(
        self,
        query: np.ndarray,
        limit: int = 20,
        *,
        work_ids: list[str] | None = None,
        chapter_id=None,
    ) -> list[tuple[int, float]]:
        query = np.asarray(query, dtype=np.float32)
        if query.shape != (self.manifest["vector_dimension"],) or not np.isfinite(query).all():
            raise ValueError("Query vector has wrong shape or non-finite values")
        with np.errstate(over="ignore", under="ignore"):
            norm = float(np.linalg.norm(query))
        if not np.isfinite(norm) or norm < np.sqrt(np.finfo(np.float32).tiny):
            # Recover when float32 squares overflow or lose significant bits.
            query = query.astype(np.float64)
            norm = float(np.linalg.norm(query))
        if norm == 0:
            raise ValueError("Zero query vector")
        query = (query / norm).astype(np.float32, copy=False)
        limit = max(0, min(limit, len(self.vectors)))
        if not limit:
            return []
        if chapter_id is not None:
            ordinals = np.asarray(sorted(self.chapter_rows(chapter_id, work_ids)), dtype=np.int64)
            count = len(ordinals)
        elif work_ids is None:
            ordinals = None
            count = len(self.vectors)
        else:
            ordinals = np.fromiter(
                (
                    row[0]
                    for row in self.db.execute(
                        "SELECT ordinal FROM passages WHERE work_id IN "
                        "(SELECT value FROM json_each(?)) ORDER BY ordinal",
                        (json.dumps(work_ids),),
                    )
                ),
                dtype=np.int64,
            )
            count = len(ordinals)
        best: list[tuple[int, float]] = []
        for start in range(0, count, 4096):
            selected = (
                np.arange(start, min(start + 4096, count))
                if ordinals is None
                else ordinals[start : start + 4096]
            )
            matrix = (
                self.vectors[start : start + 4096] if ordinals is None else self.vectors[selected]
            )
            scores = np.asarray(matrix) @ query
            # selected is ascending. Stable selection also resolves ties on the
            # cutoff itself, before this block is merged with earlier blocks.
            candidates = np.argsort(-scores, kind="stable")[:limit]
            best.extend((int(selected[i]), float(scores[i])) for i in candidates)
            best = sorted(best, key=lambda item: (-item[1], item[0]))[:limit]
        return best

    def chapter_rows(self, chapter_id, work_ids):
        return {
            r[0]
            for r in self.db.execute(
                "SELECT ordinal FROM passage_chapters JOIN passages USING(ordinal) "
                "WHERE chapter_id=? AND (? IS NULL OR work_id IN (SELECT value FROM json_each(?)))",
                (str(chapter_id), 1 if work_ids is not None else None, json.dumps(work_ids)),
            )
        }

    def _lexical_channel(self, table, match, limit, allowed, chapter=None):
        # BM25 uses corpus statistics. Removing out-of-scope rows preserves the
        # relative order and scores of all remaining rows, including ties.
        # Unary + keeps FTS5 on its inverted index. A bare rowid IN constraint
        # makes SQLite run the text search again for each candidate passage.
        # Apply the scope before LIMIT and never fetch the excluded texts.
        scope = ""
        params = [match]
        if chapter is not None:
            if not chapter:
                return []
            scope = f" AND +{table}.rowid IN (SELECT value FROM json_each(?))"
            params.append(json.dumps(list(chapter)))
        elif allowed is not None:
            scope = (
                f" AND +{table}.rowid IN (SELECT ordinal FROM passages WHERE work_id IN "
                "(SELECT value FROM json_each(?)))"
            )
            params.append(json.dumps(list(allowed)))
        query = (
            f"SELECT rowid,bm25({table}) FROM {table} WHERE {table} MATCH ?{scope} "
            f"ORDER BY bm25({table}),rowid LIMIT ?"
        )
        return list(self.db.execute(query, (*params, limit)))

    def literal_matches(self, text, *, work_ids=None, chapter_id=None, preferred=()):
        """Find the supplied code points in indexed paragraphs and numbered examples."""
        if not text.strip() or work_ids == []:
            return
        if "\x00" in text:
            raise ValueError("Literal search requires text without NUL bytes")
        joins, clauses, args = [], ["instr(p.text, ?) > 0"], [text]
        # Trigrams narrow the candidates. instr checks exact case, punctuation and accents.
        # At one or two characters there is no trigram and a filtered scan is necessary.
        if len(text) >= 3:
            joins.append("JOIN fts_trigrams ON fts_trigrams.rowid=p.ordinal")
            clauses.append("fts_trigrams MATCH ?")
            args.append('"' + text.replace('"', '""') + '"')
        fields = self.manifest.get("fields")
        chapter = "NULL"
        if fields:
            joins.append("LEFT JOIN passage_chapters ch ON ch.ordinal=p.ordinal")
            chapter = "ch.chapter_id"
        matches = (
            f"SELECT p.work_id,p.document_id,{chapter} AS chapter_id,p.ordinal,NULL AS unit_id "
            f"FROM passages p {' '.join(joins)} WHERE {' AND '.join(clauses)}"
        )
        if fields:
            # Numbered examples are indexed by unit, outside the prose vector channel.
            matches += (
                " UNION ALL SELECT work_id,document_id,chapter_id,NULL,unit_id FROM structures "
                "WHERE field='example' AND instr(label, ?) > 0"
            )
            args.append(text)
        scope = ["1"]
        if work_ids is not None:
            scope.append("work_id IN (SELECT value FROM json_each(?))")
            args.append(json.dumps(work_ids))
        if chapter_id is not None:
            scope.append("chapter_id=?")
            args.append(str(chapter_id))
        order = "work_id, document_id, chapter_id, ordinal, unit_id"
        if preferred:
            order = "work_id IN (SELECT value FROM json_each(?)) DESC, " + order
            args.append(json.dumps(sorted(preferred)))
        rows = self.db.execute(
            f"SELECT * FROM ({matches}) WHERE {' AND '.join(scope)} ORDER BY {order}", args
        )
        for work, document, chapter, ordinal, unit in rows:
            yield {
                "work_id": work,
                "document_id": document,
                "chapter_id": chapter,
                "ranking": {
                    "match": "literal",
                    "field": "example" if unit else "passage",
                    "exact": True,
                },
                **({"unit_id": unit} if unit else {"ordinal": ordinal}),
            }

    def lexical(
        self, query: str, limit: int = 20, *, work_ids: list[str] | None = None, chapter_id=None
    ) -> list[tuple[int, float]]:
        """Return lower-is-better BM25 scores, or negated RRF scores for mixed queries."""
        if limit <= 0 or not query.strip() or work_ids == []:
            return []
        han = set(_HAN.findall(query))
        phrases = [term for term in han if len(term) >= 3]
        words = [
            word.casefold()
            for word in _WORDS.findall(_HAN.sub(" ", query))
            if word.casefold() not in _COMMON
        ]
        if short := {term for term in han if len(term) < 3}:
            words.extend(
                word
                for word in _han_vocabulary(catalog_signature(self._database))
                if any(term in word for term in short)
            )
        allowed = None if work_ids is None else set(work_ids)
        chapter = self.chapter_rows(chapter_id, work_ids) if chapter_id is not None else None
        channels = {}
        for table, terms in (("fts_words", words), ("fts_trigrams", phrases)):
            if not terms:
                continue
            match = " OR ".join(f'"{term}"' for term in sorted(set(terms)))
            channels[table] = self._lexical_channel(table, match, limit, allowed, chapter)
        if len(channels) <= 1:
            return next(iter(channels.values()), [])
        # BM25 scores from different tokenizers are not directly comparable.
        ranked = fuse_rrf(channels, 60)[:limit]
        return [(int(item["row"]), -float(item["rrf_score"])) for item in ranked]

    def passage_sources(self, ordinals):
        """Fetch just the grouping keys in one query. Text is read for final hits."""
        if not ordinals:
            return {}
        select, join = "NULL", ""
        if self.manifest.get("fields"):
            select, join = "chapter_id", " LEFT JOIN passage_chapters USING(ordinal)"
        rows = self.db.execute(
            f"SELECT ordinal, work_id, document_id, {select} FROM passages{join} "
            "WHERE ordinal IN (SELECT value FROM json_each(?))",
            (json.dumps(ordinals),),
        )
        return {n: (work, document, chapter) for n, work, document, chapter in rows}

    def hybrid(
        self,
        query: str,
        vector: np.ndarray,
        limit: int = 20,
        *,
        work_ids: list[str] | None = None,
        chapter_id=None,
        scores_only: bool = False,
    ) -> list[dict]:
        if limit <= 0:
            return []
        dense = self.dense(vector, max(limit, 100), work_ids=work_ids, chapter_id=chapter_id)
        lexical = self.lexical(query, max(limit, 100), work_ids=work_ids, chapter_id=chapter_id)
        ranked = fuse_rrf({"dense": dense, "bm25": lexical}, 60)[:limit]
        if scores_only:
            return [{"ordinal": item["row"], **item} for item in ranked]
        return [self.get(int(item["row"])) | item for item in ranked]
