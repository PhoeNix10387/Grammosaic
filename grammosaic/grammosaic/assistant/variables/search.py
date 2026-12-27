"""Independent lexical recall over structured source measurements and sections."""

import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from research_data.source_catalog import MEASUREMENT_SOURCES

from grammosaic.assistant.variables.representation import (
    REPRESENTATION_POLICY,
    SCHEMA,
    representations,
    source_representations,
)
from grammosaic.data.sources.frozen import signature


def candidate_identity(identity):
    return identity.partition(":")[0] in MEASUREMENT_SOURCES


def foundation_lexical_path(root, catalog):
    fingerprint = hashlib.sha256((REPRESENTATION_POLICY + catalog.fingerprint).encode()).hexdigest()
    return Path(root) / f"lexical-{fingerprint}.sqlite"


def lexical_signature(path):
    """A published cache is a single file. Never bypass outstanding SQLite writes."""
    path = path.resolve()
    stamp = signature(path)
    for suffix in ("-wal", "-journal"):
        try:
            if path.with_name(path.name + suffix).stat().st_size:
                raise ValueError("Keyword index has unsealed SQLite changes")
        except FileNotFoundError:
            pass
    return stamp


def _readonly(path):
    lexical_signature(path)
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True))


def verify_lexical(path, fingerprint):
    """Check the query path for both definitions and source sections, without model calls."""
    try:
        with _readonly(path) as db:
            meta = dict(db.execute("SELECT key,value FROM metadata"))
            if meta.get("catalog_fingerprint") != fingerprint:
                raise ValueError("Search index belongs to different source definitions; rebuild it")
            if (meta.get("schema"), meta.get("representation_policy")) != (
                SCHEMA, REPRESENTATION_POLICY,
            ):
                raise ValueError("Structured discovery index required")
            for prefix, table in (("", "definition_fts"), ("source_", "source_fts")):
                # Probe a real term; an arbitrary query can legitimately return zero hits.
                # The second corpus may be empty when there are no linked source sections.
                rows = db.execute(
                    f"SELECT e.id,e.text FROM {prefix}entries e "
                    f"JOIN {prefix}links l ON e.id=l.entry_id "
                    "JOIN measurements m ON m.id=l.measurement_id "
                    "WHERE m.payload IS NOT NULL AND e.payload IS NOT NULL"
                )
                query = (
                    f"SELECT 1 FROM {table} WHERE {table} MATCH ? AND id=? LIMIT 1"
                )
                for identity, text in rows:
                    # A Unicode word may contain non-spacing letters. Keep them
                    # together and let FTS5 tokenize the quoted input.
                    token = next((p for p in text.split() if any(c.isalnum() for c in p)), None)
                    if token:
                        phrase = '"' + token.replace('"', '""') + '"'
                        if not db.execute(query, (phrase, identity)).fetchone():
                            raise ValueError(f"{table} cannot retrieve an indexed entry")
                        break
                else:
                    db.execute(query, ('"test"', ""))
                    if db.execute(f"SELECT 1 FROM {prefix}entries LIMIT 1").fetchone():
                        raise ValueError(f"No searchable linked entries in {table}")
                    if not prefix:
                        raise ValueError("Missing measurement definitions")
    except sqlite3.Error as exc:
        raise ValueError(f"Invalid keyword index ({exc})") from exc


def build_foundation_lexical(catalog, target):
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    catalog.check()
    cards, entries, links = representations(catalog)
    source_entries, source_links = source_representations(catalog)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".lexical-") as directory:
        stage = Path(directory) / "lexical.sqlite"
        with closing(sqlite3.connect(stage)) as db, db:
            db.execute("CREATE TABLE metadata(key PRIMARY KEY,value)")
            db.executemany(
                "INSERT INTO metadata VALUES (?,?)",
                [
                    ("schema", SCHEMA),
                    ("representation_policy", REPRESENTATION_POLICY),
                    ("catalog_fingerprint", catalog.fingerprint),
                ],
            )
            db.execute("CREATE TABLE measurements(id PRIMARY KEY,payload)")
            db.executemany(
                "INSERT INTO measurements VALUES (?,?)",
                [(mid, json.dumps(card, ensure_ascii=False)) for mid, card in cards.items()],
            )
            for prefix, corpus, associations in (
                ("", entries, links),
                ("source_", source_entries, source_links),
            ):
                db.execute(f"CREATE TABLE {prefix}entries(id PRIMARY KEY,payload,text)")
                db.executemany(
                    f"INSERT INTO {prefix}entries VALUES (?,?,?)",
                    [
                        (
                            e["id"],
                            json.dumps(
                                {k: v for k, v in e.items() if k != "text"}, ensure_ascii=False
                            ),
                            e["text"],
                        )
                        for e in corpus
                    ],
                )
                db.execute(
                    f"CREATE TABLE {prefix}links(entry_id,measurement_id,relation, "
                    "PRIMARY KEY(entry_id,measurement_id,relation))"
                )
                db.executemany(f"INSERT OR IGNORE INTO {prefix}links VALUES (?,?,?)", associations)
                table = "source_fts" if prefix else "definition_fts"
                db.execute(f"CREATE VIRTUAL TABLE {table} USING fts5(id UNINDEXED,text)")
                db.executemany(
                    f"INSERT INTO {table} VALUES (?,?)", [(e["id"], e["text"]) for e in corpus]
                )
        verify_lexical(stage, catalog.fingerprint)
        catalog.check()
        stage.rename(target)


class VariableSearch:
    def __init__(self, database):
        self.path = Path(database)

    def lexical(self, query, limit=20, database=None, *, scope="definitions", materialize=True):
        from grammosaic.assistant.variables.index import match

        if scope not in {"definitions", "sources"}:
            raise ValueError("Unknown lexical scope: " + scope)
        prefix = "source_" if scope == "sources" else ""
        table = "source_fts" if prefix else "definition_fts"
        limit = max(1, min(int(limit), 100))
        with _readonly(self.path) as db:
            metadata = dict(db.execute("SELECT key,value FROM metadata"))
            if (
                metadata.get("schema") != SCHEMA
                or metadata.get("representation_policy") != REPRESENTATION_POLICY
            ):
                raise ValueError("Structured discovery index required")
            cards = {
                mid: json.loads(payload)
                for mid, payload in db.execute("SELECT id,payload FROM measurements ORDER BY id")
            }
            permitted = {
                mid
                for mid, card in cards.items()
                if database is None or card["database"] == database
            }
            exact = [
                mid
                for mid in permitted
                if query.strip().casefold()
                in {
                    cards[mid]["id"].casefold(),
                    mid.casefold(),
                    cards[mid]["variable_id"].casefold(),
                }
            ]
            if exact:
                return [
                    {"card": cards[mid], "matches": [], "method": "exact", "score": 1.0}
                    for mid in sorted(exact)
                ][:limit]
            terms = re.findall(r"\w+", query, re.UNICODE)
            if not terms:
                return []
            expression = " OR ".join('"' + term + '"' for term in terms)
            rows = db.execute(
                f"SELECT {table}.id,l.measurement_id,l.relation,bm25({table}) "
                f"FROM {table} JOIN {prefix}links l ON l.entry_id={table}.id "
                "JOIN measurements m ON m.id=l.measurement_id "
                f"WHERE {table} MATCH ? "
                "AND (? IS NULL OR json_extract(m.payload,'$.database')=?) "
                f"ORDER BY bm25({table}),{table}.id,l.measurement_id,l.relation",
                (expression, database, database),
            )
            results, seen = [], set()
            for eid, mid, relation, score in rows:
                if mid in seen:
                    continue
                seen.add(mid)
                evidence = []
                if materialize:
                    payload, body = db.execute(
                        f"SELECT payload,text FROM {prefix}entries WHERE id=?", (eid,)
                    ).fetchone()
                    evidence.append(
                        match(
                            {**json.loads(payload), "text": body},
                            relation,
                            query=query,
                            measurement_id=mid,
                        )
                    )
                results.append(
                    {
                        "card": cards[mid],
                        "matches": evidence,
                        "method": "lexical",
                        "scope": scope,
                        "score": -score,
                        "entry_matches": [{"entry_id": eid, "relation": relation}],
                    }
                )
                if len(results) == limit:
                    break
            return results

    def semantic(
        self,
        query,
        *,
        index,
        encoder,
        limit=20,
        database=None,
        reranker=None,
        keywords=None,
        rerank_query=None,
    ):
        from grammosaic.assistant.variables.index import sha256

        if sha256(self.path) != index.manifest["lexical_sha256"]:
            raise ValueError("Lexical measurements and semantic release differ")
        return index.search(
            query,
            encoder,
            limit=limit,
            database=database,
            reranker=reranker,
            keywords=keywords,
            rerank_query=rerank_query,
        )
