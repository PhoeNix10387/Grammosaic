"""Build and verify a new offline literature vector/BM25 index release."""

import argparse
import json
from pathlib import Path

from research_literature.commands.paths import default_library
from research_literature.preparation.search_index import build

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=default_library())
    parser.add_argument(
        "--plan",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--embeddings",
        type=Path,
        required=True,
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.library, args.plan, args.embeddings, args.output), indent=2))
