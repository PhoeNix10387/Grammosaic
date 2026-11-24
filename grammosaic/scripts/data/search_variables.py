"""Query an explicitly selected structured measurement vector release."""

import argparse
import json
from pathlib import Path

from research_literature.search.qwen import QwenEncoder

from grammosaic.assistant.variables.index import VariableIndex, sha256
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
from grammosaic.config import ResourceConfig


def selected_index(pointer):
    selection = json.loads(pointer.read_text())
    directory = (pointer.parent / selection["release"]).resolve()
    if not directory.is_relative_to(pointer.parent.resolve() / "releases"):
        raise ValueError("Release must be inside the selected search root")
    if sha256(directory / "manifest.json") != selection["manifest_sha256"]:
        raise ValueError("Selected release manifest changed")
    return VariableIndex(directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument(
        "--keywords", help="Source terms for BM25 over basic measurement definitions"
    )
    parser.add_argument("--concept", help="Original research concept for final reranking")
    parser.add_argument(
        "--pointer", type=Path, required=True, help="Current structured vector release pointer"
    )
    parser.add_argument("--cache", type=Path, default=ResourceConfig().models_root)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--database")
    parser.add_argument("--rerank", action="store_true")
    args = parser.parse_args()
    index = selected_index(args.pointer)
    encoder = QwenEncoder(args.cache, profile=VARIABLE_PROFILE)
    reranker = (
        QwenEncoder(args.cache, reranker=True, profile=VARIABLE_PROFILE)
        if args.rerank
        else None
    )
    hits = index.search(
        args.query,
        encoder,
        limit=args.limit,
        database=args.database,
        reranker=reranker,
        keywords=args.keywords,
        rerank_query=args.concept,
    )
    print(json.dumps(hits, ensure_ascii=False, indent=2))
