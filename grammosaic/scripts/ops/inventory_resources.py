"""Inventory selected source and search metadata without models or private content."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from grammosaic.assistant.variables.search import foundation_lexical_path
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog

DATABASES = ("grambank", "wals", "dplace", "autotyp", "glottolog", "edge")
CONNECTIONS = ("geographic-areas", "language-references", "language-society")
VARIABLE_TABLES = ("measurements", "entries", "source_entries", "links", "source_links")


def counts(path: Path, tables: tuple[str, ...]) -> dict:
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        return {
            name: db.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
            for name in tables
        }


def selected_metadata(root: Path, relative: str, digest: str) -> tuple[Path, dict]:
    """Read only the selected JSON file, checking its selection identity."""
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Selected metadata must remain inside its resource root")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f"Selected metadata changed: {path}")
    return path, json.loads(content)


def prepared_metadata(path: Path) -> dict:
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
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
    source = metadata.get("source", {})
    return {
        "path": str(path),
        "format": metadata.get("format"),
        "source_version": source.get("snapshot_commit")
        or source.get("provenance", {}).get("version"),
        "counts": counts(path, tables),
    }


def inventory(config: ResourceConfig | None = None):
    config = config or ResourceConfig()
    sources = {
        name: prepared_metadata(
            config.research_data_root / "databases" / name / "prepared/data.sqlite"
        )
        for name in DATABASES
    }
    connections = {
        name: prepared_metadata(
            config.research_data_root / "associations" / name / "prepared/data.sqlite"
        )
        for name in CONNECTIONS
    }
    literature_pointer = json.loads((config.literature_root / "current.json").read_text())
    literature_path, literature = selected_metadata(
        config.literature_root, literature_pointer["release"], literature_pointer["sha256"]
    )
    search_path, search = selected_metadata(
        config.literature_root, literature["search"]["manifest"], literature["search"]["sha256"]
    )
    search_index = search_path.parent / "index.sqlite"
    with sqlite3.connect(search_index.as_uri() + "?mode=ro", uri=True) as db:
        indexed_documents, passages = db.execute(
            "SELECT count(DISTINCT document_id), count(*) FROM passages"
        ).fetchone()
    variable_root = config.variable_search_root or config.runtime_root / "data/foundation-search"
    keyword_path = foundation_lexical_path(
        variable_root, FoundationCatalog(config.research_data_root)
    )
    semantic = None
    if (variable_root / "current.json").exists():
        pointer = json.loads((variable_root / "current.json").read_text())
        variable_path, variable = selected_metadata(
            variable_root,
            str(Path(pointer["release"]) / "manifest.json"),
            pointer["manifest_sha256"],
        )
        semantic = {
            "path": str(variable_path),
            "metadata": variable,
            "counts": counts(variable_path.parent / "lexical.sqlite", VARIABLE_TABLES),
        }
    return {
        "recorded_at": datetime.now(UTC).isoformat(),
        "scope": "Selected metadata and SQL counts; no vectors, GPU, models or fitting.",
        "prepared_sources": sources,
        "prepared_connections": connections,
        "literature_catalogue": counts(
            config.literature_root / "catalog.sqlite",
            ("works", "documents"),
        ),
        "literature_coverage": {
            "indexed_documents": indexed_documents,
            "vectors_file_present": (search_path.parent / "vectors.npy").is_file(),
            "hybrid_runtime_checked": False,
        },
        "literature_release": {"path": str(literature_path), "id": literature["id"]},
        "literature_search": {
            "path": str(search_path),
            "metadata": search,
            "counts": {"passages": passages},
        },
        "variable_search": {
            "path": str(keyword_path),
            "counts": counts(keyword_path, VARIABLE_TABLES),
        },
        "variable_semantic_search": semantic,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output JSON path outside the documentation tree")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(inventory(), indent=2) + "\n")
    print(f"Wrote {args.output}")
