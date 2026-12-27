"""Build immutable document/reading/vector assets from explicitly staged sources."""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import numpy as np

from research_literature.preparation.files import write_json
from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.releases import (
    SCHEMA,
    describe_installation,
    document_path,
    embedding_path,
    inside,
    name,
    reading_path,
)
from research_literature.search.index import _readonly
from research_literature.search.knowledge_base import catalog_content_sha256
from research_literature.search.profile import PROFILE


def checked_copy(source: Path, destination: Path, expected: str):
    """Never mutate or hard-link a production input."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        shutil.copyfile(source, destination)
    if sha256(destination) != expected:
        raise ValueError(f"Asset checksum differs: {destination}")


def stage_catalogue(root: Path, catalog: Path, output: Path, target: Path):
    """Include all originals (even those without readings) and committed WAL transactions."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(target)
    with closing(_readonly(catalog)) as source, closing(sqlite3.connect(target)) as db:
        source.backup(db)
        db.execute("PRAGMA journal_mode=DELETE")
        documents = db.execute("SELECT document_id,sha256,source_path FROM documents").fetchall()
        with db:
            for did, digest, relative in documents:
                path = inside(root, relative)
                dest = document_path(digest, path.suffix)
                checked_copy(path, output / dest, digest)
                db.execute(
                    "UPDATE documents SET source_path=? WHERE document_id=?", (str(dest), did)
                )
            align_file_references(db)


def align_file_references(db):
    """Keep all exported handbooks and source metadata resolvable in a portable library."""
    documents = db.execute("SELECT sha256,source_path,metadata_json FROM documents").fetchall()
    paths = {digest: path for digest, path, _ in documents}
    for digest, path, metadata in documents:
        if not metadata:
            continue
        record = json.loads(metadata)
        changed = False
        for key in ("source_path", "source_pdf", "path"):
            if key in record and record[key] != path and digest in str(record[key]):
                record[key] = path
                changed = True
        if changed:
            db.execute(
                "UPDATE documents SET metadata_json=? WHERE sha256=?",
                (json.dumps(record, ensure_ascii=False), digest),
            )
    for alias, payload in db.execute("SELECT alias,payload FROM aliases").fetchall():
        record = json.loads(payload)
        changed = False
        for item in record.get("files", []):
            path = paths[item["sha256"]]
            if item.get("path") != path:
                item["path"] = path
                changed = True
        if changed:
            db.execute(
                "UPDATE aliases SET payload=? WHERE alias=?",
                (json.dumps(record, ensure_ascii=False), alias),
            )


def _place(folder, base, record, relative):
    """The manifest digest identifies every byte, independent of library row order."""
    write_json(folder / "manifest.json", record)
    digest = sha256(folder / "manifest.json")
    dest = base / relative(digest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if sha256(dest / "manifest.json") != digest:
            raise ValueError("Immutable asset collision")
        for path in folder.rglob("*"):
            if path.is_file() and sha256(dest / path.relative_to(folder)) != sha256(path):
                raise ValueError("Existing asset differs from its manifest")
    else:
        folder.rename(dest)
    return digest


def _parse_files(root, folder, parsed):
    """Preserve alternatives and all images, with a single active document.json."""
    assets = {}
    for relative, info in parsed["files"].items():
        matches = [
            (key, Path(relative).relative_to(path))
            for key, path in parsed["versions"].items()
            if Path(relative).is_relative_to(path)
        ]
        if len(matches) != 1:
            raise ValueError(f"Unassigned parse asset: {relative}")
        version, path = matches[0]
        dest = Path("assets") / name(version) / path
        if version == parsed["preferred"] and path == Path("document.json"):
            dest = path
        checked_copy(inside(root, relative), inside(folder, dest), info["sha256"])
        assets[str(dest)] = info["sha256"]
    return assets


def _row_map(shard, document_id):
    rows = []
    with closing(_readonly(shard)) as db:
        for (payload,) in db.execute("SELECT payload FROM chunks ORDER BY id"):
            block = json.loads(payload)
            text = check_block(block, document_id)
            if text is not None:
                rows.append([block["id"], text_hash(text)])
    return rows


def add_reading(
    output, root, parsed, chunk, shard, vectors, *, expected_rows, expected_vectors_sha256
):
    """Publish one self-contained reading and its local-order vector map."""
    did = parsed["document_id"]
    if any(parsed[key] != chunk[key] for key in ("file_sha256", "document_id", "preferred")):
        raise ValueError("Inconsistent source/reading identity")
    record = {
        k: v
        for k, v in parsed.items()
        if k
        not in {
            "files",
            "source_path",
            "source_pdf",
            "versions",
            "chapters",
        }
    }
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        folder = Path(tmp) / "reading"
        folder.mkdir()
        files = _parse_files(root, folder, parsed)
        if files.get("document.json") != chunk["parse_sha256"]:
            raise ValueError("Reading and selected parse differ")
        content = folder / "content.sqlite"
        checked_copy(shard, content, chunk["sqlite_sha256"])
        # The chunker records its production paths. Keep only source identities in the reader.
        with closing(sqlite3.connect(content)) as db, db:
            doc = json.loads(
                db.execute("SELECT payload FROM documents WHERE id=?", (did,)).fetchone()[0]
            )
            if doc["plan_id"] != chunk["plan_id"]:
                raise ValueError("Reading plan differs")
            doc["asset"] = {
                k: record[k] for k in ("document_id", "work_id", "file_sha256", "preferred")
            }
            db.execute(
                "UPDATE documents SET payload=? WHERE id=?",
                (json.dumps(doc, ensure_ascii=False), did),
            )
        files["content.sqlite"] = sha256(content)
        rows = _row_map(content, did)
        if len(rows) != chunk["counts"]["prose_blocks"] or rows != expected_rows:
            raise ValueError(f"Embedding row mapping differs: {did}")
        record.update(
            files=files,
            counts=chunk["counts"],
            plan_id=chunk["plan_id"],
            policy=chunk["policy"],
            versions=sorted(parsed["versions"]),
        )
        rid = _place(folder, output, record, lambda x: reading_path({"reading_id": x}))
        folder = Path(tmp) / "vectors"
        folder.mkdir()
        destination = folder / "vectors.npy"
        checked_copy(vectors, destination, expected_vectors_sha256)
        matrix = np.load(destination, mmap_mode="r", allow_pickle=False)
        if matrix.dtype != np.float32 or matrix.shape != (
            len(rows),
            PROFILE["embedding"]["dimension"],
        ):
            raise ValueError("Reading vector shape or dtype differs")
        info = {
            "profile": PROFILE["id"],
            "document_id": did,
            "file_sha256": parsed["file_sha256"],
            "rows": rows,
            "vectors_sha256": expected_vectors_sha256,
        }
        eid = _place(
            folder, output, info, lambda x: embedding_path(PROFILE["id"], {"embedding_id": x})
        )
    return {
        "document_id": did,
        "work_id": parsed["work_id"],
        "file_sha256": parsed["file_sha256"],
        "reading_id": rid,
        "embedding_id": eid,
        "sqlite_sha256": files["content.sqlite"],
        "counts": chunk["counts"],
    }


def prepared_readings(root, output, parsed, chunk_root, chunks, vector_root, embeddings):
    """Consume the offline workers' audited outputs. The application never opens a build plan."""
    if parsed["status"] != "complete" or parsed.get("pending_document_ids"):
        raise ValueError("Incomplete parse selection")
    if embeddings["profile"] != PROFILE["id"] or any(
        part["status"] != "complete_not_selected" for part in (chunks, embeddings)
    ):
        raise ValueError("Incomplete or incompatible offline assets")
    parses = {item["document_id"]: item for item in parsed["documents"]}
    if len(parses) != len(parsed["documents"]):
        raise ValueError("Duplicate parsed document")
    items = []
    for chunk, embedded in zip(chunks["documents"], embeddings["documents"], strict=True):
        if any(chunk[key] != embedded[key] for key in ("file_sha256", "document_id")):
            raise ValueError("Inconsistent chunk and embedding identity")
        did = chunk["document_id"]
        folder = inside(vector_root, Path("documents") / chunk["file_sha256"])
        if sha256(folder / "record.json") != embedded["record_sha256"]:
            raise ValueError("Embedding record changed")
        record = json.loads((folder / "record.json").read_bytes())
        if (
            sha256(folder / "rows.jsonl") != record["rows_sha256"]
            or sha256(folder / "vectors.npy") != record["vectors_sha256"]
            or record["source_sha256"] != chunk["sqlite_sha256"]
        ):
            raise ValueError("Embedding source or data changed")
        rows = [json.loads(line) for line in (folder / "rows.jsonl").read_text().splitlines()]
        items.append(
            add_reading(
                output,
                root,
                parses.pop(did),
                chunk,
                inside(chunk_root, chunk["relative_path"]),
                folder / "vectors.npy",
                expected_rows=[[r["chunk_id"], r["text_sha256"]] for r in rows],
                expected_vectors_sha256=record["vectors_sha256"],
            )
        )
        if len(items) % 100 == 0:
            print(f"Packaged {len(items)}/{len(parsed['documents'])} readings", flush=True)
    if parses:
        raise ValueError("Missing prepared documents")
    return items


def seal(root, release_id, items, search, **metadata):
    """Write one self-contained selection. Installation into a running service is separate."""
    folder = root / "releases" / name(release_id)
    if (root / "current.json").exists() or (folder / "manifest.json").exists():
        raise FileExistsError("A staged library must have no active selection")
    manifest = dict(
        schema=SCHEMA,
        id=release_id,
        status="locked",
        catalog_content_sha256=catalog_content_sha256(folder / "catalog.sqlite"),
        readings=items,
        search=search,
        **metadata,
    )
    path = folder / "manifest.json"
    write_json(path, manifest)
    pointer = {"release": path.relative_to(root).as_posix(), "sha256": sha256(path)}
    describe_installation(root)
    write_json(root / "current.json", pointer)
    return pointer


def assemble_search(root: Path, folder: Path, items: list[dict]):
    """Build the flat published index from reusable local-order embeddings, without inference."""
    from research_literature.preparation.search_index import _schema, _verify_database
    from research_literature.preparation.structure_index import create_structures, structures

    profile = PROFILE["id"]
    rows = sum(item["counts"]["prose_blocks"] for item in items)
    dimension = PROFILE["embedding"]["dimension"]
    if (folder / "search.sqlite").exists() or (folder / "vectors.npy").exists():
        raise FileExistsError("Stage a new search release")
    vectors = np.lib.format.open_memmap(
        folder / "vectors.npy", mode="w+", dtype=np.float32, shape=(rows, dimension)
    )
    ordinal = 0
    with (
        closing(_readonly(folder / "catalog.sqlite")) as catalog,
        closing(sqlite3.connect(folder / "search.sqlite")) as db,
    ):
        _schema(db)
        create_structures(db)
        catalog.row_factory = sqlite3.Row
        identities = dict(
            catalog.execute(
                "SELECT document_id,sha256 FROM documents d JOIN work_selections s "
                "ON s.selected_document_id=d.document_id AND s.work_id=d.work_id"
            )
        )
        if len({item["document_id"] for item in items}) != len(items):
            raise ValueError("Duplicate document in release")
        for item in items:
            did = item["document_id"]
            if identities.get(did) != item["file_sha256"]:
                raise ValueError(f"Reading not selected in catalogue: {did}")
            relative = reading_path(item) / "content.sqlite"
            shard = inside(root, relative)
            if sha256(shard) != item["sqlite_sha256"]:
                raise ValueError("Reading changed during assembly")
            directory = inside(root, embedding_path(profile, item))
            if sha256(directory / "manifest.json") != item["embedding_id"]:
                raise ValueError("Embedding manifest changed")
            description = json.loads((directory / "manifest.json").read_bytes())
            if (
                description["profile"] != profile
                or description["document_id"] != did
                or description["file_sha256"] != item["file_sha256"]
                or sha256(directory / "vectors.npy") != description["vectors_sha256"]
            ):
                raise ValueError("Embedding identity differs")
            matrix = np.load(directory / "vectors.npy", mmap_mode="r", allow_pickle=False)
            n = len(description["rows"])
            if (
                matrix.shape != (n, dimension)
                or matrix.dtype != np.float32
                or n != item["counts"]["prose_blocks"]
            ):
                raise ValueError("Invalid embedding shape")
            vectors[ordinal : ordinal + n] = matrix
            del matrix
            with closing(_readonly(shard)) as chunks:
                db.executemany(
                    "INSERT INTO structures VALUES (?,?,?,?,?,?,?,?)",
                    structures(catalog, chunks, item),
                )
                local = []
                for (payload,) in chunks.execute("SELECT payload FROM chunks ORDER BY id"):
                    block = json.loads(payload)
                    text = check_block(block, did)
                    if text is None:
                        continue
                    digest = text_hash(text)
                    local.append([block["id"], digest])
                    db.execute(
                        "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            ordinal,
                            block["id"],
                            did,
                            item["work_id"],
                            item["file_sha256"],
                            str(relative),
                            digest,
                            json.dumps(block.get("pages", [])),
                            json.dumps(block.get("section_path", [])),
                            text,
                        ),
                    )
                    if block.get("chapter"):
                        db.execute(
                            "INSERT INTO passage_chapters VALUES (?,?)",
                            (ordinal, block["chapter"]["id"]),
                        )
                    ordinal += 1
                if local != description["rows"]:
                    raise ValueError("Vector row and prose identity differ")
        if ordinal != rows:
            raise ValueError("Incomplete index")
        structural_count = db.execute("SELECT count(*) FROM structures").fetchone()[0]
        for table in ("fts_words", "fts_trigrams", "fts_fields"):
            db.execute(f"INSERT INTO {table}({table}) VALUES ('rebuild')")
        db.commit()
        _verify_database(db, rows)
    vectors.flush()
    del vectors
    return {
        "profile": profile,
        "status": "complete",
        "documents": len(items),
        "rows": rows,
        "fields": structural_count,
        "vector_dimension": dimension,
        "vector_dtype": "float32",
        "vectors_sha256": sha256(folder / "vectors.npy"),
        "database_sha256": sha256(folder / "search.sqlite"),
    }
