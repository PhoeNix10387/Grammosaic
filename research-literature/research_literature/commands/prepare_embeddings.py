"""Freeze full-library embedding inputs. Does not perform inference."""

import argparse
import json
from pathlib import Path

from research_literature.commands.paths import default_library, model_cache
from research_literature.preparation.embedding_plan import prepare

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--library", type=Path, default=default_library())
    p.add_argument("--chunks", type=Path, required=True)
    p.add_argument("--cache", type=Path, default=model_cache(), required=model_cache() is None)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    plan = prepare(a.library, a.chunks, a.cache, a.output)
    print(json.dumps({"status": plan["status"], **plan["statistics"]}, indent=2))
