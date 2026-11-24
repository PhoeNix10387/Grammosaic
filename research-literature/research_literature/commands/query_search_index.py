"""Probe the offline literature index with a real Qwen query vector."""

import argparse
import json
from pathlib import Path

from research_literature.commands.paths import default_library, model_cache
from research_literature.search.knowledge_base import LiteratureKnowledgeBase
from research_literature.search.qwen import QwenEncoder

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--root", type=Path, default=default_library())
    parser.add_argument("--cache", type=Path, default=model_cache(), required=model_cache() is None)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--rerank", action="store_true", help="Rerank retrieved hits with local Qwen"
    )
    args = parser.parse_args()
    with LiteratureKnowledgeBase(args.root) as library:
        encoder = QwenEncoder(args.cache)
        hits = library.hybrid(args.query, encoder.encode(args.query), args.limit)
        if args.rerank:
            reranker = QwenEncoder(args.cache, reranker=True)
            hits = library.rerank(args.query, hits, reranker.score)
        print(
            json.dumps(
                [
                    {
                        "ordinal": h["hit"]["ordinal"],
                        "chunk_id": h["hit"]["chunk_id"],
                        "document_id": h["hit"]["document_id"],
                        "title": h["source"]["title"],
                        "pages": h["hit"]["pages"],
                        "rrf_score": h["ranking"]["rrf_score"],
                        "dense_rank": h["ranking"]["dense_rank"],
                        "bm25_rank": h["ranking"]["bm25_rank"],
                        "text": h["hit"]["text"][:250],
                        **(
                            {"relevance_score": h["ranking"]["relevance_score"]}
                            if "relevance_score" in h["ranking"]
                            else {}
                        ),
                    }
                    for h in hits
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
