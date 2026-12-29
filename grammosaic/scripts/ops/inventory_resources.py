"""Inventory the selected public sources and indexes without models or research content."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from research_data.source_catalog import PUBLIC_SOURCES
from research_data.source_tools import ASSOCIATIONS
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.config import ResourceConfig
from grammosaic.data.sources.foundation import snapshot_version
from grammosaic.data.variables.catalog import FoundationCatalog
from scripts.ops.workspace_maintenance import read_database

VARIABLE_TABLES = ("measurements", "entries", "source_entries", "links", "source_links")


def counts(db, tables):
    return {
        name: db.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
        for name in tables
    }


def prepared_metadata(path: Path) -> dict:
    with read_database(path) as db:
        db.execute("BEGIN")
        metadata = {
            key: json.loads(value) for key, value in db.execute("SELECT key,value FROM metadata")
        }
        tables = tuple(metadata.get("tables", {})) or tuple(
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name != 'metadata' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        )
        return {
            "path": str(path),
            "format": metadata.get("format"),
            "source_version": snapshot_version(metadata.get("source", {})),
            "counts": counts(db, tables),
        }


def library_inventory(root):
    with LiteratureKnowledgeBase(root) as library:
        path = library.folder / "manifest.json"
        search = None
        indexed_documents = passages = 0
        if not library.release.get("empty"):
            index = library.index
            search = index.manifest
            indexed_documents, passages = index.db.execute(
                "SELECT count(DISTINCT document_id), count(*) FROM passages"
            ).fetchone()
        catalogue = counts(library.catalog, ("works", "documents"))
        library.check()
        return {
            "literature_catalogue": catalogue,
            "literature_coverage": {
                "indexed_documents": indexed_documents,
                "vectors_file_present": (library.folder / "vectors.npy").is_file(),
                "hybrid_runtime_checked": False,
            },
            "literature_release": {"path": str(path), "id": library.release["id"]},
            "literature_search": {
                "path": str(path), "metadata": search, "counts": {"passages": passages},
            },
        }


def inventory(config: ResourceConfig | None = None):
    config = config or ResourceConfig()
    catalog = FoundationCatalog(config.research_data_root)
    retrieval = Retrieval(config, catalog=catalog)
    sources = {
        name: prepared_metadata(
            config.research_data_root / "databases" / name / "prepared/data.sqlite"
        )
        for name in PUBLIC_SOURCES
    }
    connections = {
        name: prepared_metadata(
            config.research_data_root / "associations" / name / "prepared/data.sqlite"
        )
        for name in ASSOCIATIONS
    }
    library = library_inventory(config.literature_root)
    keyword_path = retrieval.keyword_index()
    with read_database(keyword_path) as db:
        keyword_counts = counts(db, VARIABLE_TABLES)
    semantic = None
    if (retrieval.root / "current.json").exists():
        # Check the recorded text and catalogue binding, without loading any vectors.
        retrieval.check()
        with read_database(retrieval.lexical_path) as db:
            semantic = {
                "path": str(retrieval.manifest_path),
                "metadata": retrieval.manifest,
                "counts": counts(db, VARIABLE_TABLES),
            }
    catalog.check()
    return {
        "recorded_at": datetime.now(UTC).isoformat(),
        "scope": "Selected metadata and SQL counts; no vectors, GPU, models or fitting.",
        "prepared_sources": sources,
        "prepared_connections": connections,
        **library,
        "variable_search": {
            "path": str(keyword_path),
            "catalog_fingerprint": catalog.fingerprint,
            "counts": keyword_counts,
        },
        "variable_semantic_search": semantic,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployment", type=Path, help="Use a release's deployment.json")
    parser.add_argument("output", type=Path, help="New JSON file in a private working directory")
    args = parser.parse_args(argv)
    config = None
    if args.deployment:
        from scripts.ops.serve_workspace import deployment

        config, _ = deployment(args.deployment)
    result = json.dumps(inventory(config), indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as destination:
        destination.write(result)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
