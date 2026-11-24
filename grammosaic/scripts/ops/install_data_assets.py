"""Validate prepared research-data and prepare only the application keyword index."""

import json
import sqlite3

from grammosaic.assistant.variables.search import build_foundation_lexical, foundation_lexical_path
from grammosaic.config import ResourceConfig
from grammosaic.data.sources.foundation import DATABASES, FoundationData
from grammosaic.data.variables.catalog import FoundationCatalog


def install(config):
    foundation = FoundationData(config.research_data_root)
    # Validate all six sources and three connections before creating application output.
    release_id = foundation.id
    foundation.check()
    catalog = FoundationCatalog(config.research_data_root)
    root = config.variable_search_root or config.runtime_root / "data/foundation-search"
    target = foundation_lexical_path(root, catalog)
    if target.exists():
        with sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute(
                "SELECT value FROM metadata WHERE key='catalog_fingerprint'"
            ).fetchone()
        if row is None or row[0] != catalog.fingerprint:
            raise ValueError(
                "Keyword index differs from source definitions; select a new search root"
            )
    else:
        build_foundation_lexical(catalog, target)
    catalog.check()
    foundation.check()
    return {"id": release_id, "sources": list(DATABASES), "keyword_index": str(target)}


if __name__ == "__main__":
    print(json.dumps(install(ResourceConfig()), ensure_ascii=False))
