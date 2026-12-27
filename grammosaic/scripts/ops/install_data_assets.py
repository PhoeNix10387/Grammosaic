"""Validate prepared research-data and prepare only the application keyword index."""

import argparse
import json

from grammosaic.assistant.variables.search import (
    build_foundation_lexical,
    foundation_lexical_path,
    verify_lexical,
)
from grammosaic.config import ResourceConfig, variable_search_root
from grammosaic.data.sources.foundation import DATABASES, FoundationData
from grammosaic.data.variables.catalog import FoundationCatalog


def install(config):
    foundation = FoundationData(config.research_data_root)
    # Validate all six sources and three connections before creating application output.
    release_id = foundation.id
    foundation.check()
    catalog = FoundationCatalog(config.research_data_root)
    root = variable_search_root(config)
    target = foundation_lexical_path(root, catalog)
    if target.exists():
        verify_lexical(target, catalog.fingerprint)
    else:
        build_foundation_lexical(catalog, target)
    catalog.check()
    foundation.check()
    return {"id": release_id, "sources": list(DATABASES), "keyword_index": str(target)}


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    print(json.dumps(install(ResourceConfig()), ensure_ascii=False))


if __name__ == "__main__":
    main()
