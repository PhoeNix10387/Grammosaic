"""Stage a native book in the shared library, reusing every existing vector."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from research_literature.preparation.files import write_json
from research_literature.preparation.search_index import _verify_database
from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.search.index import verify_release
from research_literature.search.knowledge_base import catalog_content_sha256, selected_release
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


def _inside(root, relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Asset path must be relative and contained")
    result = (root / path).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("Asset path escapes root")
    return result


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
    if not release_id or "/" in release_id or ".." in release_id:
        raise ValueError("Unsafe release ID")
    if output.exists() or output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("Output must be a new independent literature root")
    release = selected_release(root)
    old = release["_components"]
    for filename, field in (("vectors.npy", "vectors_sha256"), ("index.sqlite", "database_sha256")):
        if sha256(old["search"][0] / filename) != old["search"][1][field]:
            raise ValueError("Existing selected search asset changed")
    metadata = json.loads((imported / "import.json").read_text())
    document = metadata["document"]
    document.setdefault("sha256", document.get("file_sha256"))
    parsed = json.loads((imported / "parsed/manifest.json").read_text())
    chunks = json.loads((imported / "chunks/manifest.json").read_text())
    if len(parsed["documents"]) != 1 or len(chunks["documents"]) != 1:
        raise ValueError("Append requires exactly one new book")
    rec = chunks["documents"][0]
    did, digest = metadata["document"]["document_id"], metadata["document"]["sha256"]
    if rec["document_id"] != did or rec["file_sha256"] != digest:
        raise ValueError("Imported document identity differs")
    if did in {r["document_id"] for r in old["chunks"][1]["documents"]}:
        raise ValueError("Document already exists")
    source = _inside(imported, metadata["document"]["source_path"])
    if sha256(source) != digest:
        raise ValueError("Native source bytes changed")
    shard = _inside(imported / "chunks", rec["relative_path"])
    if sha256(shard) != rec["sqlite_sha256"]:
        raise ValueError("Imported chunk shard changed")
    body = []
    with sqlite3.connect(shard.as_uri() + "?mode=ro", uri=True) as db:
        for (payload,) in db.execute("SELECT payload FROM chunks ORDER BY id"):
            block = json.loads(payload)
            text = check_block(block, did)
            if text is not None:
                body.append((block, text))
    incoming = np.load(vectors_path, mmap_mode="r", allow_pickle=False)
    search = old["search"][1]
    if (
        incoming.shape != (len(body), search["vector_dimension"])
        or incoming.dtype != np.float32
        or len(body) != rec["counts"]["prose_blocks"]
        or not np.isfinite(incoming).all()
        or not np.allclose(np.linalg.norm(incoming, axis=1), 1, atol=2e-4)
    ):
        raise ValueError("Imported embedding rows are invalid")
    output.mkdir(parents=True)
    # Copy mutable SQLite; link only immutable assets and never rewrite linked files.
    with (
        sqlite3.connect((root / "catalog.sqlite").as_uri() + "?mode=ro", uri=True) as src,
        sqlite3.connect(output / "catalog.sqlite") as dst,
    ):
        src.backup(dst)
    _catalog(output, metadata, release_id)
    with sqlite3.connect(output / "catalog.sqlite") as db:
        for (relative,) in db.execute("SELECT source_path FROM documents"):
            existing = _inside(root, relative)
            if existing.is_file():
                _link(existing, _inside(output, relative))
    _link(source, _inside(output, metadata["document"]["source_path"]))
    components = {}
    for name in ("parsed", "chunks", "embeddings", "search"):
        folder = output / name / "releases" / release_id
        folder.mkdir(parents=True)
        components[name] = folder
    for origin, records in ((root, old["parsed"][1]["documents"]), (imported, parsed["documents"])):
        for record in records:
            for relative, info in record["files"].items():
                asset = _inside(origin, relative)
                # Reuse the selected immutable assets; validate newly imported bytes.
                if origin == imported and sha256(asset) != info["sha256"]:
                    raise ValueError("Parsed asset changed")
                _link(asset, _inside(output, relative))
    for origin, records in (
        (old["chunks"][0], old["chunks"][1]["documents"]),
        (imported / "chunks", chunks["documents"]),
    ):
        for record in records:
            _link(
                _inside(origin, record["relative_path"]),
                _inside(components["chunks"], record["relative_path"]),
            )
    for record in old["embeddings"][1]["documents"]:
        folder = old["embeddings"][0] / "documents" / record["file_sha256"]
        for asset in folder.iterdir():
            if asset.is_file():
                _link(
                    asset,
                    components["embeddings"] / "documents" / record["file_sha256"] / asset.name,
                )
    start = search["rows"]
    embedded_folder = components["embeddings"] / "documents" / digest
    embedded_folder.mkdir(parents=True)
    shutil.copyfile(vectors_path, embedded_folder / "vectors.npy")
    rows = [
        {"ordinal": start + i, "chunk_id": b["id"], "text_sha256": text_hash(t)}
        for i, (b, t) in enumerate(body)
    ]
    (embedded_folder / "rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    record = {
        "document_id": did,
        "file_sha256": digest,
        "row_start": start,
        "row_count": len(body),
        "vectors_sha256": sha256(embedded_folder / "vectors.npy"),
        "rows_sha256": sha256(embedded_folder / "rows.jsonl"),
        "source_sha256": rec["sqlite_sha256"],
        "rows": len(body),
        "model": PROFILE["embedding"],
        "import_sha256": sha256(imported / "import.json"),
    }
    write_json(embedded_folder / "record.json", record)
    merged = {
        "parsed": old["parsed"][1]
        | {
            "documents": old["parsed"][1]["documents"] + parsed["documents"],
            "expected_documents": len(old["parsed"][1]["documents"]) + 1,
            "policy": "Existing selected PDF parses and native structured book sources",
        },
        "chunks": old["chunks"][1]
        | {"documents": old["chunks"][1]["documents"] + chunks["documents"]},
        "embeddings": old["embeddings"][1]
        | {
            "documents": old["embeddings"][1]["documents"]
            + [
                {k: record[k] for k in ("document_id", "file_sha256", "row_start", "row_count")}
                | {"record_sha256": sha256(embedded_folder / "record.json")}
            ]
        },
    }
    for name, manifest in merged.items():
        manifest["incremental_parent_manifest_sha256"] = release[name]["sha256"]
        manifest["incremental_import_sha256"] = sha256(imported / "import.json")
        if name == "embeddings":
            manifest.pop("plan_sha256", None)
        write_json(components[name] / "manifest.json", manifest)
    _append_index(old["search"][0], components["search"], incoming, body, metadata, rec)
    manifest = search | {
        "documents": search["documents"] + 1,
        "rows": start + len(body),
        "chunk_manifest_sha256": sha256(components["chunks"] / "manifest.json"),
        "embedding_manifest_sha256": sha256(components["embeddings"] / "manifest.json"),
        "vectors_sha256": sha256(components["search"] / "vectors.npy"),
        "database_sha256": sha256(components["search"] / "index.sqlite"),
        "incremental_parent_manifest_sha256": release["search"]["sha256"],
    }
    manifest.pop("plan_sha256", None)
    manifest.pop("rows_sha256", None)
    write_json(components["search"] / "manifest.json", manifest)
    descriptor = {
        "schema": "literature-knowledge-base-v1",
        "status": "locked",
        "id": release_id,
        "scope": release["scope"],
        "catalog_content_sha256": catalog_content_sha256(output / "catalog.sqlite"),
        "incremental_parent": {k: v for k, v in release.items() if not k.startswith("_")},
    }
    descriptor.update(
        {
            name: {
                "manifest": (folder / "manifest.json").relative_to(output).as_posix(),
                "sha256": sha256(folder / "manifest.json"),
            }
            for name, folder in components.items()
        }
    )
    target = output / "releases" / f"{release_id}.json"
    target.parent.mkdir()
    write_json(target, descriptor)
    write_json(
        output / "current.json",
        {"release": target.relative_to(output).as_posix(), "sha256": sha256(target)},
    )
    write_json(output / "parsed/current.json", descriptor["parsed"])
    selected_release(output)
    verify_release(components["search"])
    return descriptor


def _append_index(previous, output, incoming, body, metadata, rec):
    existing = np.load(previous / "vectors.npy", mmap_mode="r", allow_pickle=False)
    start, dimension = existing.shape
    matrix = np.lib.format.open_memmap(
        output / "vectors.npy",
        mode="w+",
        dtype=np.float32,
        shape=(start + len(incoming), dimension),
    )
    matrix[:start] = existing
    matrix[start:] = incoming
    matrix.flush()
    del matrix
    with (
        sqlite3.connect((previous / "index.sqlite").as_uri() + "?mode=ro", uri=True) as src,
        sqlite3.connect(output / "index.sqlite") as dst,
    ):
        src.backup(dst)
    with sqlite3.connect(output / "index.sqlite") as db:
        for i, (block, text) in enumerate(body, start):
            db.execute(
                "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    block["id"],
                    metadata["document"]["document_id"],
                    metadata["work"]["work_id"],
                    rec["file_sha256"],
                    rec["relative_path"],
                    text_hash(text),
                    json.dumps(block.get("pages", [])),
                    json.dumps(block.get("section_path", [])),
                    text,
                ),
            )
            for table in ("fts_words", "fts_trigrams"):
                db.execute(f"INSERT INTO {table}(rowid,text) VALUES (?,?)", (i, text))
        _verify_database(db, start + len(body))
