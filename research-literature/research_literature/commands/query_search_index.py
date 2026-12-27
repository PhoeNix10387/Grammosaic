"""Probe source locations and topical search in a selected publication."""

import argparse
import json
from pathlib import Path

from research_literature.commands.paths import default_library, model_cache
from research_literature.search.knowledge_base import LiteratureKnowledgeBase
from research_literature.search.qwen import QwenEncoder


def record(item):
    """Preserve the address returned by the reader, including a non-prose match."""
    hit, source = item["hit"], item["source"]
    return {
        "title": source["title"],
        **({"page": hit["page"]} if hit.get("page") and not source.get("chapter") else {}),
        **{
            key: hit[key]
            for key in (
                "ordinal",
                "unit_id",
                "chunk_id",
                "document_id",
                "pages",
                "section_path",
                "text",
            )
            if key in hit
        },
        **({"chapter": source["chapter"]} if source.get("chapter") else {}),
        **item["ranking"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--root", type=Path, default=default_library())
    parser.add_argument("--cache", type=Path, default=model_cache())
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--group-by", choices=("passage", "chapter", "work"), default="passage")
    parser.add_argument("--chapter-id")
    parser.add_argument("--lexical", action="store_true", help="Do not encode the query")
    parser.add_argument("--literal", action="store_true", help="Exact substring in passage text")
    parser.add_argument(
        "--rerank", action="store_true", help="Rerank retrieved hits with local Qwen"
    )
    args = parser.parse_args()
    with LiteratureKnowledgeBase(args.root) as library:
        options = {"chapter_id": args.chapter_id, "group_by": args.group_by}
        if args.lexical or args.literal:
            hits = library.lexical(args.query, args.limit, literal=args.literal, **options)
        else:
            hits = library.hybrid(
                args.query,
                lambda: QwenEncoder(args.cache).encode(args.query),
                args.limit,
                **options,
            )
        if hits and args.rerank:
            reranker = QwenEncoder(args.cache, reranker=True)
            hits = library.rerank(args.query, hits, reranker.score)
        print(json.dumps([record(item) for item in hits], ensure_ascii=False, indent=2))
