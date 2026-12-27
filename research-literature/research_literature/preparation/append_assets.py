"""Stage a native book in the shared library, reusing every existing vector."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path

import numpy as np

from research_literature.commands.verify_knowledge_base import verify
from research_literature.preparation.concordance import bind_publication
from research_literature.preparation.embedding_shards import (
    completed_manifest,
    output_paths,
    read_shard,
    source_chunks,
    write_shard,
)
from research_literature.preparation.files import write_json
from research_literature.preparation.publication import (
    add_reading,
    assemble_search,
    seal,
    stage_catalogue,
)
from research_literature.reading.identity import sha256, text_hash
from research_literature.reading.text import digest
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


def _book_plan(imported):
    metadata = json.loads((imported / "import.json").read_bytes())
    document, chunk = metadata["document"], metadata["chunk"]
    source = _inside(imported, document["source_path"])
    file_hash = document["file_sha256"]
    if sha256(source) != file_hash or document["source_path"] != str(
        document_path(file_hash, source.suffix)
    ):
        raise ValueError("Native source bytes or location changed")
    chunks = json.loads((imported / "chunks/manifest.json").read_bytes())
    if (
        chunks["status"] != "complete_not_selected"
        or chunks["documents"] != [chunk]
        or any(document[k] != chunk[k] for k in ("file_sha256", "document_id", "preferred"))
    ):
        raise ValueError("Native book and chunk identities differ")
    rec = chunk | {"row_start": 0, "row_count": chunk["counts"]["prose_blocks"]}
    return metadata, rec, digest({"profile": PROFILE, "chunk": rec})


def encode_book(imported, output, encoder):
    """Encode a native book in source order and persist the worker's row and vector binding."""
    imported, output = Path(imported).resolve(), Path(output).resolve()
    if output.exists() or output.is_relative_to(imported):
        raise ValueError("Use a new independent embedding directory")
    if encoder.profile != PROFILE:
        raise ValueError("Native book encoder profile differs")
    _, rec, plan_hash = _book_plan(imported)
    chunks = source_chunks(imported / "chunks", rec)
    if len(chunks) != rec["row_count"]:
        raise ValueError("Native book prose count differs")
    rows = [(i, key, text_hash(text)) for i, (key, text) in enumerate(chunks)]
    dimension = PROFILE["embedding"]["dimension"]
    vectors = np.empty((len(rows), dimension), dtype=np.float32)
    start = 0
    for batch in batched(chunks, PROFILE["batch_size"]):
        encoded = encoder.documents([text for _, text in batch])
        if encoded.shape != (len(batch), dimension) or encoded.dtype != np.float32:
            raise ValueError("Native book encoder returned unexpected vector shape or dtype")
        vectors[start : start + len(batch)] = encoded
        start += len(batch)

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "embeddings"
        write_shard(stage, rec, rows, plan_hash, vectors)
        item, _, _ = read_shard(stage, rec, plan_hash, expected_rows=rows)
        write_json(stage / "manifest.json", completed_manifest(plan_hash, [item]))
        stage.rename(output)
    return output


def append_book(root, imported, embeddings, output, release_id):
    """Build a new self-contained selected root; never mutate or activate the input root.

    ``imported`` contains import.json (work/document/classification), standard
    parsed/manifest.json and chunks/manifest.json, and their referenced assets.
    ``embeddings`` is the complete directory produced by ``encode_book``.
    The returned root is an isolated review artifact; activation is a caller decision.
    """
    root, imported, embeddings, output = map(
        lambda p: Path(p).resolve(), (root, imported, embeddings, output)
    )
    name(release_id)
    if output.exists() or any(
        output.is_relative_to(p) or p.is_relative_to(output) for p in (root, imported, embeddings)
    ):
        raise ValueError("Output must be a new independent literature root")
    release = selected_release(root)
    metadata, rec, plan_hash = _book_plan(imported)
    document = metadata["document"]
    source = _inside(imported, document["source_path"])
    shard = _inside(imported / "chunks", rec["relative_path"])
    if document["document_id"] in {item["document_id"] for item in release["readings"]}:
        raise ValueError("Book is already present")
    if not (embeddings / "manifest.json").is_file():
        raise ValueError("A complete encode_book directory with an embedding manifest is required")
    manifest = json.loads((embeddings / "manifest.json").read_bytes())
    embedded, rows, vectors_hash = read_shard(embeddings, rec, plan_hash)
    if manifest != completed_manifest(plan_hash, [embedded]):
        raise ValueError("Native book embedding manifest differs")
    vectors_path = output_paths(embeddings, rec)[1]
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        candidate = Path(temp) / "candidate"
        candidate.mkdir()
        # Validate the new reading and its copied vectors before staging the existing corpus.
        reading = add_reading(
            candidate,
            imported,
            document,
            rec,
            shard,
            vectors_path,
            expected_rows=[[r["chunk_id"], r["text_sha256"]] for r in rows],
            expected_vectors_sha256=vectors_hash,
        )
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
        items.append(reading)
        if "publication" in metadata:
            bind_publication(candidate, folder, reading, metadata["publication"])
        search = assemble_search(candidate, folder, items)
        seal(candidate, release_id, items, search)
        verify(candidate)
        candidate.rename(output)
    return selected_release(output)
