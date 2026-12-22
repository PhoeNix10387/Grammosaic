"""Structured lexical/semantic recall, aggregated by measurement before RRF."""

import hashlib
import json
import re
import sqlite3
from pathlib import Path

import numpy as np

from grammosaic.assistant.retrieval_metrics import stage
from grammosaic.assistant.variables.representation import REPRESENTATION_POLICY, SCHEMA
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE as PROFILE

TEXT_POLICY = REPRESENTATION_POLICY + "-semantic-spans-v1"
MAX_SPAN_TOKENS = 2048


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_records(path):
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as db:
        if (metadata := dict(db.execute("SELECT key,value FROM metadata"))).get(
            "schema"
        ) != SCHEMA or metadata.get("representation_policy") != REPRESENTATION_POLICY:
            raise ValueError("Structured discovery index required")
        cards = {
            mid: json.loads(payload)
            for mid, payload in db.execute("SELECT id,payload FROM measurements ORDER BY id")
        }
        entries = {
            eid: {**json.loads(payload), "text": text}
            for eid, payload, text in db.execute("SELECT id,payload,text FROM entries ORDER BY id")
        }
        links = {}
        for eid, mid, relation in db.execute(
            "SELECT * FROM links ORDER BY entry_id,measurement_id,relation"
        ):
            links.setdefault(eid, []).append((mid, relation))
    return cards, entries, links


def read_cards(path):
    """Encoding entries, each independent of the number of linked measurements."""
    _, entries, _ = load_records(path)
    return [(eid, entry, entry["text"]) for eid, entry in entries.items()]


def split_text(text, tokenizer, max_tokens=MAX_SPAN_TOKENS):
    """Complete contiguous spans, preferring source paragraph/sentence boundaries."""
    start = 0
    while start < len(text):
        low, high, end = start + 1, len(text), start
        while low <= high:
            middle = (low + high) // 2
            if len(tokenizer(text[start:middle], truncation=False)["input_ids"]) <= max_tokens:
                end, low = middle, middle + 1
            else:
                high = middle - 1
        if end == start:
            raise ValueError("Cannot fit a single character in model context")
        if end < len(text):
            # Whole paragraphs (including complete code categories) take
            # precedence over a later sentence inside the next paragraph.
            boundaries = [m.end() + start for m in re.finditer(r"\n\s*\n", text[start:end])]
            if not boundaries:
                boundaries = [
                    m.end() + start for m in re.finditer(r"(?<=[.!?。])\s+", text[start:end])
                ]
            if boundaries:
                end = boundaries[-1]
        yield {
            "start": start,
            "end": end,
            "tokens": len(tokenizer(text[start:end], truncation=False)["input_ids"]),
        }
        start = end


def fuse(channels):
    scores = {}
    for ranking in channels.values():
        for rank, mid in enumerate(dict.fromkeys(ranking), 1):
            scores[mid] = scores.get(mid, 0) + 1 / (60 + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


def model_text(entry, span):
    raw = entry["text"][span["start"] : span["end"]]
    context = entry.get("context", "")
    return context + "\n\n" + raw if context else raw


def split_entry(entry, tokenizer, max_tokens=MAX_SPAN_TOKENS):
    context = entry.get("context", "")
    overhead = len(tokenizer(context + "\n\n", truncation=False)["input_ids"]) if context else 0
    if overhead >= max_tokens:
        raise ValueError("Measurement context exceeds semantic span budget")
    for span in split_text(entry["text"], tokenizer, max_tokens=max_tokens - overhead):
        span["tokens"] = len(tokenizer(model_text(entry, span), truncation=False)["input_ids"])
        if span["tokens"] > max_tokens:
            raise ValueError("Contextual span exceeds model budget")
        yield span


def match(entry, relation, span=None, query="", measurement_id=None):
    start = span["start"] if span else 0
    end = span["end"] if span else len(entry["text"])
    raw = entry["text"][start:end]
    # Select a complete source sentence/block. Display evidence is explicitly
    # partial and never substitutes for the complete, directly readable source.
    pieces = list(re.finditer(r"[^\n]+", raw))
    terms = set(re.findall(r"\w+", query.casefold()))
    if pieces:
        chosen = max(pieces, key=lambda p: sum(t in p.group().casefold() for t in terms))
        excerpt = chosen.group()
        estart, eend = start + chosen.start(), start + chosen.end()
    else:
        excerpt, estart, eend = raw, start, end
    result = {
        "channel": entry["channel"],
        "relation": relation,
        "read": entry["read"],
        "excerpt": excerpt,
        "excerpt_complete": estart == 0 and eend == len(entry["text"]),
    }
    for key in (
        "content_role",
        "role_basis",
        "heading_path",
        "source_locator",
    ):
        if key in entry:
            result[key] = entry[key]
    if measurement_id in entry.get("link_scopes", {}):
        result["scope"] = entry["link_scopes"][measurement_id]
        result["scope_basis"] = entry.get("link_scope_bases", {}).get(measurement_id, {})
    mapping = {"entry_id": entry["id"], "start": estart, "end": eend}
    if "source_start" in entry:
        mapping.update(
            source_start=entry["source_start"] + estart, source_end=entry["source_start"] + eend
        )
    result["span"] = mapping
    return result


class VariableIndex:
    def __init__(self, directory, *, manifest_name="manifest.json"):
        self.directory = Path(directory)
        self.manifest = json.loads((self.directory / manifest_name).read_text())
        if self.manifest["profile"] != PROFILE or self.manifest["text_policy"] != TEXT_POLICY:
            raise ValueError("Variable index profile/text policy mismatch")
        required = {"lexical.sqlite", "vectors.npy", "plan.json", "rows.json"}
        if set(self.manifest["files"]) != required:
            raise ValueError("Incomplete variable release")
        for name, digest in self.manifest["files"].items():
            if sha256(self.directory / name) != digest:
                raise ValueError(f"Variable index checksum mismatch: {name}")
        if self.manifest["lexical_sha256"] != self.manifest["files"]["lexical.sqlite"]:
            raise ValueError("Lexical identity mismatch")
        self.measurements, self.entries, self.links = load_records(
            self.directory / "lexical.sqlite"
        )
        self.cards = [(eid, entry, entry["text"]) for eid, entry in self.entries.items()]
        self.rows = json.loads((self.directory / "rows.json").read_text())
        ends = [0] * len(self.cards)
        for row in self.rows:
            i = row["entry_index"]
            if (
                not 0 <= i < len(self.cards)
                or row["start"] != ends[i]
                or not row["start"] < row["end"] <= len(self.cards[i][2])
                or not 0 < row["tokens"] <= MAX_SPAN_TOKENS
            ):
                raise ValueError("Invalid contiguous source span")
            ends[i] = row["end"]
        if ends != [len(text) for _, _, text in self.cards]:
            raise ValueError("Source text omitted from index")
        self.vectors = np.load(self.directory / "vectors.npy", allow_pickle=False)
        if (
            self.vectors.shape != (len(self.rows), PROFILE["embedding"]["dimension"])
            or self.vectors.dtype != np.float32
            or not np.isfinite(self.vectors).all()
            or not np.allclose(np.linalg.norm(self.vectors, axis=1), 1, atol=2e-4)
        ):
            raise ValueError("Invalid variable vectors")
        if len(self.rows) != self.manifest["chunks"] or len(self.cards) != self.manifest["entries"]:
            raise ValueError("Index cardinality mismatch")

    def search(
        self,
        query,
        encoder,
        *,
        limit=20,
        database=None,
        reranker=None,
        keywords=None,
        rerank_query=None,
    ):
        from grammosaic.assistant.variables.search import VariableSearch

        if not query.strip():
            return []
        limit = max(1, min(int(limit), 100))
        lexical = (
            VariableSearch(self.directory / "lexical.sqlite").lexical(
                keywords, limit=100, database=database, materialize=False
            )
            if keywords and keywords.strip()
            else []
        )
        if lexical and lexical[0]["method"] == "exact":
            return lexical[:limit]
        with stage("query_embedding", device=True):
            vector = np.asarray(encoder.encode(query), dtype=np.float32)
        if vector.shape != (self.vectors.shape[1],) or not np.isfinite(vector).all():
            raise ValueError("Invalid query vector")
        if not np.isclose(np.linalg.norm(vector), 1, atol=2e-4):
            raise ValueError("Query vector must be L2 normalized")
        with stage("variable_similarity"):
            similarities = self.vectors @ vector
        best, own_rows = {}, {}
        for ordinal, row in enumerate(self.rows):
            eid, entry, _ = self.cards[row["entry_index"]]
            for mid, relation in self.links.get(eid, []):
                if database is not None and self.measurements[mid]["database"] != database:
                    continue
                own_rows.setdefault(mid, {})[ordinal] = row
                if mid not in best or similarities[ordinal] > similarities[best[mid][0]]:
                    best[mid] = (ordinal, relation)
        vector_mids = sorted(best, key=lambda mid: (-float(similarities[best[mid][0]]), mid))[:100]
        ranked = fuse(
            {"lexical": [h["card"]["measurement_id"] for h in lexical], "vector": vector_mids}
        )[: max(limit, 40) if reranker else limit]
        scores = {}
        if reranker and ranked:
            documents, owners = [], []
            for mid, _ in ranked:
                for row in own_rows.get(mid, {}).values():
                    entry = self.cards[row["entry_index"]][1]
                    documents.append(model_text(entry, row))
                    owners.append(mid)
            with stage("variable_reranking", device=True):
                values = reranker.score(
                    rerank_query if rerank_query is not None else query, documents
                )
            if len(values) != len(documents) or not np.isfinite(values).all():
                raise ValueError("Invalid reranker scores")
            for mid, value in zip(owners, values, strict=True):
                scores[mid] = max(scores.get(mid, float("-inf")), float(value))
            ranked.sort(key=lambda pair: (-scores.get(pair[0], float("-inf")), -pair[1], pair[0]))
        results = []
        for mid, score in ranked[:limit]:
            ordinal, relation = best[mid]
            row = self.rows[ordinal]
            entry = self.cards[row["entry_index"]][1]
            evidence = match(entry, relation, row, keywords or query, mid)
            results.append(
                {
                    "card": self.measurements[mid],
                    "matches": [evidence],
                    "score": score,
                    "rerank_score": scores.get(mid),
                    "release": self.manifest["release"],
                    "retrieval": {
                        "vector_score": float(similarities[ordinal]),
                        "lexical_rank": next(
                            (
                                i
                                for i, h in enumerate(lexical, 1)
                                if h["card"]["measurement_id"] == mid
                            ),
                            None,
                        ),
                    },
                    "method": "hybrid-reranked" if reranker else "hybrid",
                }
            )
        return results
