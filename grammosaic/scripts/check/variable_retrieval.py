"""Evaluate bilingual, source-judged retrieval anchors (not exhaustive relevance)."""

import argparse
import json
import time
from pathlib import Path

import numpy as np
from research_literature.search.qwen import QwenEncoder

from grammosaic.assistant.variables.index import VariableIndex, sha256
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
from grammosaic.assistant.variables.search import VariableSearch
from grammosaic.config import ResourceConfig

FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests/fixtures/assistant/variable_retrieval_queries.json"
)


class MeasuredEncoder:
    """Reuse query vectors across ablations; account for actual model work."""

    def __init__(self, model):
        self.model = model
        self.vectors = {}
        self.seconds = 0.0
        self.documents = 0
        self.document_tokens = 0

    def encode(self, query):
        if query not in self.vectors:
            start = time.perf_counter()
            self.vectors[query] = self.model.encode(query)
            self.seconds += time.perf_counter() - start
        return self.vectors[query]

    def score(self, query, documents):
        self.document_tokens += sum(
            len(self.model.tokenizer(document, truncation=False)["input_ids"])
            for document in documents
        )
        start = time.perf_counter()
        values = self.model.score(query, documents)
        self.seconds += time.perf_counter() - start
        self.documents += len(documents)
        return values


def metrics(ids, targets):
    ranks = [ids.index(mid) + 1 for mid in targets if mid in ids]
    return {
        "target_recall_at_10": len(ranks) / len(targets),
        "target_reciprocal_rank_at_10": 1 / min(ranks) if ranks else 0.0,
        "target_ranks": {mid: ids.index(mid) + 1 if mid in ids else None for mid in targets},
    }


def summarize(rows):
    result = {}
    for mode in ("lexical", "hybrid", "reranked"):
        groups = {}
        for label, selected in [("all", rows)] + [
            (lang, [row for row in rows if row["language"] == lang]) for lang in ("en", "zh")
        ]:
            if selected:
                groups[label] = {
                    "queries": len(selected),
                    **{
                        key: sum(row["stages"][mode][key] for row in selected) / len(selected)
                        for key in ("target_recall_at_10", "target_reciprocal_rank_at_10")
                    },
                    "seconds": sum(row["stages"][mode]["seconds"] for row in selected),
                    "known_background_only_hits_at_10": sum(
                        row["stages"][mode]["known_background_only_count_at_10"] for row in selected
                    ),
                }
        paired = {}
        for row in rows:
            paired.setdefault(row["concept"], {})[row["language"]] = row["stages"][mode]
        complete = [pair for pair in paired.values() if set(pair) == {"en", "zh"}]
        groups["paired"] = {
            "concepts": len(complete),
            "both_languages_hit_at_10": sum(
                pair["en"]["target_recall_at_10"] > 0 and pair["zh"]["target_recall_at_10"] > 0
                for pair in complete
            )
            / len(complete)
            if complete
            else None,
            "mean_zh_minus_en_recall": sum(
                pair["zh"]["target_recall_at_10"] - pair["en"]["target_recall_at_10"]
                for pair in complete
            )
            / len(complete)
            if complete
            else None,
        }
        result[mode] = groups
    return result


def evaluate(release, output, *, cache, fixture=FIXTURE, subset=None):
    start = time.perf_counter()
    index = VariableIndex(release)
    lexical = VariableSearch(release / "lexical.sqlite")
    judgments = json.loads(fixture.read_text())
    concepts = judgments["concepts"]
    if subset:
        requested = set(subset)
        unknown = requested - {c["id"] for c in concepts}
        if unknown:
            raise ValueError(f"Unknown concepts: {sorted(unknown)}")
        concepts = [c for c in concepts if c["id"] in requested]
    for concept in concepts:
        for mid in concept["direct_targets"] + concept["background_targets"]:
            if mid not in {card["id"] for card in index.measurements.values()}:
                raise ValueError(f"Judged measurement absent from release: {mid}")
    result = {
        "release": index.manifest["release"],
        "manifest_sha256": sha256(release / "manifest.json"),
        "fixture_sha256": sha256(fixture),
        "judgment_policy": judgments["judgment_policy"],
        "limits": "Anchor recall and truncated MRR only; unjudged hits are not negatives. "
        "Targets do not establish scientific suitability or measurement equivalence. "
        "Hybrid query vectors are reused for reranking; stage seconds are wall time, "
        "reranker model seconds are separately measured. Exact-code lookup is excluded.",
        "setup_seconds": {},
        "fusion_policy": "Basic-definition lexical/vector RRF, then own-definition reranking",
        "query_policy": "Controlled fixed-query benchmark: the same fixture text is "
        "explicitly supplied to BM25 and semantic recall. This does not measure "
        "Agent-authored source keywords or query reformulation.",
        "queries": [],
        "complete": False,
    }
    result["setup_seconds"]["index_and_judgments"] = time.perf_counter() - start
    for key, rerank in (("embedding", False), ("reranker", True)):
        start = time.perf_counter()
        print(f"Loading {key}", flush=True)
        model = MeasuredEncoder(
            QwenEncoder(cache, reranker=rerank, profile=VARIABLE_PROFILE)
        )
        if rerank:
            reranker = model
        else:
            encoder = model
        result["setup_seconds"][key] = time.perf_counter() - start
    output.parent.mkdir(parents=True, exist_ok=True)
    total = len(concepts) * 2
    for concept in concepts:
        for language, query in concept["queries"].items():
            row = {
                "concept": concept["id"],
                "domain": concept["domain"],
                "language": language,
                "query": query,
                "direct_targets": concept["direct_targets"],
                "background_targets": concept["background_targets"],
                "stages": {},
            }
            for mode in ("lexical", "hybrid", "reranked"):
                start = time.perf_counter()
                embed_before, rerank_before, docs_before = (
                    encoder.seconds,
                    reranker.seconds,
                    reranker.documents,
                )
                tokens_before = reranker.document_tokens
                hits = (
                    lexical.lexical(query, limit=10)
                    if mode == "lexical"
                    else index.search(
                        query,
                        encoder,
                        keywords=query,
                        rerank_query=query,
                        limit=10,
                        reranker=reranker if mode == "reranked" else None,
                    )
                )
                ids = [hit["card"]["id"] for hit in hits]
                row["stages"][mode] = {
                    "seconds": time.perf_counter() - start,
                    "embedding_seconds": encoder.seconds - embed_before,
                    "reranker_seconds": reranker.seconds - rerank_before,
                    "reranker_documents": reranker.documents - docs_before,
                    "reranker_document_tokens_excluding_prompt": reranker.document_tokens
                    - tokens_before,
                    **metrics(ids, concept["direct_targets"]),
                    "known_background_only_count_at_10": sum(
                        mid in concept["background_targets"] for mid in ids
                    ),
                    "background_hits": [mid for mid in ids if mid in concept["background_targets"]],
                    "hits": [
                        {
                            "id": hit["card"]["id"],
                            "score": hit.get("score"),
                            "rerank_score": hit.get("rerank_score"),
                            "method": hit.get("method"),
                            "matches": hit["matches"],
                        }
                        for hit in hits
                    ],
                }
                print(
                    f"{len(result['queries']) + 1}/{total} {concept['id']}/{language} {mode}: "
                    f"{row['stages'][mode]['seconds']:.2f}s {ids[:3]}",
                    flush=True,
                )
            result["queries"].append(row)
            result["summary"] = summarize(result["queries"])
            output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    # Reuse actual query embeddings for CPU-only ranking ablations.
    queries = list(encoder.vectors)
    query_vectors = output.with_suffix(".queries.npz")
    np.savez(query_vectors, **{f"q{i}": encoder.vectors[q] for i, q in enumerate(queries)})
    result["query_vectors"] = {"file": query_vectors.name, "queries": queries}
    result["complete"] = True
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, default=ResourceConfig().models_root)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--queries", nargs="+", help="Concept IDs; include both languages for each")
    args = parser.parse_args()
    evaluate(args.release, args.output, cache=args.cache, fixture=args.fixture, subset=args.queries)
