"""Stage a native book in the shared library, reusing every existing vector."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from research_literature.commands.verify_knowledge_base import verify
from research_literature.preparation.concordance import bind_publication
from research_literature.preparation.publication import (
    add_reading,
    assemble_search,
    seal,
    stage_catalogue,
)
from research_literature.reading.identity import sha256, text_hash
from research_literature.releases import (
    catalog_path,
    document_path,
    embedding_path,
    name,
    reading_path,
)
from research_literature.releases import inside as _inside
from research_literature.search.knowledge_base import selected_release
from research_literature.search.profile import PROFILE


def _link(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if sha256(source) != sha256(destination):
            raise ValueError(f"Asset path collision: {destination}")
        return
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def _catalog(root, metadata, release_id):
    work, document = metadata["work"], metadata["document"]
    wid, did, digest = work["work_id"], document["document_id"], document["sha256"]
    classification = metadata["classification"]
    now = datetime.now(UTC).isoformat()

    def encode(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("INSERT INTO works VALUES (?,?)", (wid, encode(work)))
        values = dict(
            document,
            work_id=wid,
            canonical_document_id=did,
            status="indexed",
            title=work["title"],
            authors=encode(work.get("authors", [])),
            year=work.get("year"),
            doi=work.get("doi"),
            venue=work.get("venue"),
            document_type=work.get("resource_type", work.get("type", "book")),
            page_count=document.get("page_count"),
            parsed_path=None,
            metadata_json=encode(document),
            created_at=now,
            updated_at=now,
        )
        columns = [r[1] for r in db.execute("PRAGMA table_info(documents)")]
        db.execute(
            f"INSERT INTO documents ({','.join(columns)}) "
            f"VALUES ({','.join('?' for _ in columns)})",
            [values.get(k) for k in columns],
        )
        db.execute(
            "INSERT INTO curation_batches VALUES (?,?,?,?)",
            (release_id, text_hash(encode(metadata)), now, encode(metadata)),
        )
        db.execute(
            "INSERT INTO work_classifications VALUES (?,?,?,?)",
            (
                wid,
                release_id,
                classification["priority"],
                encode(classification | {"work_id": wid}),
            ),
        )
        db.executemany(
            "INSERT INTO work_classification_categories VALUES (?,?)",
            [(wid, category) for category in classification["categories"]],
        )
        plan = {
            "document_id": did,
            "work_id": wid,
            "file_sha256": digest,
            "eligibility": "eligible",
            "recommended_tier": "standard",
            "selection_status": "active",
            "search_allowed": True,
            "parse_mode": document.get("source_format", "html"),
            "execution_status": "complete",
        }
        db.execute(
            "INSERT INTO document_parsing_plans VALUES (?,?,?,?,?,?,?)",
            (did, release_id, digest, "eligible", "standard", encode(plan), "active"),
        )
        db.execute(
            "INSERT INTO version_selection_batches VALUES (?,?,?)",
            (release_id, encode(metadata), "{}"),
        )
        db.execute(
            "INSERT INTO work_selections VALUES (?,?,?,?,?)", (wid, wid, did, "active", release_id)
        )
        db.execute(
            "INSERT INTO document_state VALUES (?,?,?,?,?,?,?)",
            (did, 1, "parsed", 1, 1, None, "unreviewed"),
        )
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Staged catalogue has broken foreign keys")


def append_book(root, imported, vectors_path, output, release_id):
    """Build a new self-contained selected root; never mutate or activate the input root.

    ``imported`` contains import.json (work/document/classification), standard
    parsed/manifest.json and chunks/manifest.json, and their referenced assets.
    Vectors must follow searchable chunks in SQLite ``ORDER BY id`` order.
    The returned root is an isolated review artifact; activation is a caller decision.
    """
    root, imported, vectors_path, output = map(
        lambda p: Path(p).resolve(), (root, imported, vectors_path, output)
    )
    name(release_id)
    if output.exists() or any(
        output.is_relative_to(p) or p.is_relative_to(output) for p in (root, imported)
    ):
        raise ValueError("Output must be a new independent literature root")
    release = selected_release(root)
    metadata = json.loads((imported / "import.json").read_bytes())
    document, rec = metadata["document"], metadata["chunk"]
    source = _inside(imported, document["source_path"])
    digest = document["file_sha256"]
    if sha256(source) != digest or document["source_path"] != str(
        document_path(digest, source.suffix)
    ):
        raise ValueError("Native source bytes or location changed")
    shard = _inside(imported / "chunks", rec["relative_path"])
    if document["document_id"] in {item["document_id"] for item in release["readings"]}:
        raise ValueError("Book is already present")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        candidate = Path(temp) / "candidate"
        folder = candidate / "releases" / release_id
        stage_catalogue(root, catalog_path(root), candidate, folder / "catalog.sqlite")
        _catalog(folder, metadata, release_id)
        _link(source, _inside(candidate, document["source_path"]))
        items = release["readings"].copy()
        for item in items:
            for relative in (reading_path(item), embedding_path(PROFILE["id"], item)):
                directory = _inside(root, relative)
                for path in directory.rglob("*"):
                    if path.is_file():
                        _link(
                            _inside(root, path.relative_to(root)),
                            candidate / path.relative_to(root),
                        )
        items.append(add_reading(candidate, imported, document, rec, shard, vectors_path))
        if "publication" in metadata:
            bind_publication(candidate, folder, items[-1], metadata["publication"])
        search = assemble_search(candidate, folder, items)
        seal(candidate, release_id, items, search)
        verify(candidate)
        candidate.rename(output)
    return selected_release(output)
