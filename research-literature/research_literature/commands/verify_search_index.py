"""Independently read back a published literature search index release."""

import argparse
import json
from pathlib import Path

from research_literature.search.index import verify_release

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify_release(args.release), indent=2))
