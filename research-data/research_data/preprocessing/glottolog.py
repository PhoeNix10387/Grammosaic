"""Prepare Glottolog's complete directory classification without research filters."""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path

from ..source_catalog import SOURCE_FORMATS

FORMAT = SOURCE_FORMATS["glottolog"]


def prepare(upstream: str | Path, output: str | Path) -> dict:
    upstream, output = Path(upstream).resolve(), Path(output).absolute()
    root = upstream / "languoids" / "tree"
    if not root.is_dir():
        raise FileNotFoundError(root)
    placeholder = (
        output.is_dir()
        and [p.name for p in output.iterdir()] == [".gitkeep"]
        and (output / ".gitkeep").stat().st_size == 0
    )
    if output.exists() and not placeholder:
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".glottolog-", dir=output.parent))
    columns = {
        name: {"name": name, "datatype": datatype}
        for name, datatype in {
            "glottocode": "string",
            "name": "string",
            "level": "string",
            "latitude": "decimal",
            "longitude": "decimal",
            "parent_id": "string",
            "root_id": "string",
            "depth": "integer",
            "ancestors": "json",
            "source_path": "string",
            "sections": "json",
            "source_text": "string",
            "sha256": "string",
        }.items()
    }
    tables = {
        "nodes": {"columns": columns, "source_table": None},
        "edges": {
            "columns": {
                n: {"name": n, "datatype": "string"} for n in ("parent_id", "child_id")
            },
            "source_table": None,
        },
    }
    source = {
        "upstream": os.path.relpath(upstream, output),
        "metadata": {},
        "classification": "Complete upstream directory ancestry; no branch lengths or scientific filtering.",
    }
    source["metadata_path"] = os.path.relpath(upstream / "metadata.json", output)
    source["attachments"] = {
        name: os.path.relpath(upstream / name, output)
        for name in ("README.md", "LICENSE", "config")
        if (upstream / name).exists()
    }
    source_metadata = upstream / "metadata.json"
    if source_metadata.is_file():
        source["metadata"] = json.loads(source_metadata.read_text())
    provenance = upstream.parent / "provenance.json"
    if provenance.is_file():
        source["provenance"] = json.loads(provenance.read_text())
        source["snapshot_commit"] = source["provenance"].get("commit")
    try:
        with sqlite3.connect(staging / "data.sqlite") as db:
            db.execute("PRAGMA foreign_keys = ON")
            fields = ",".join(f'"{name}" TEXT' for name in columns)
            db.execute(
                f"CREATE TABLE nodes ({fields}, _source_row INTEGER, PRIMARY KEY(glottocode), FOREIGN KEY(parent_id) REFERENCES nodes(glottocode) DEFERRABLE INITIALLY DEFERRED)"
            )
            db.execute("CREATE INDEX nodes_parent ON nodes(parent_id)")
            db.execute(
                "CREATE TABLE edges (parent_id TEXT REFERENCES nodes(glottocode), child_id TEXT PRIMARY KEY REFERENCES nodes(glottocode), _source_row INTEGER)"
            )
            levels = Counter()
            ids = set()
            edges = []
            for number, path in enumerate(sorted(root.rglob("md.ini")), 1):
                data = path.read_bytes()
                text = data.decode("utf-8")
                parser = configparser.ConfigParser(interpolation=None)
                parser.read_string(text)
                sections = {s: dict(parser[s]) for s in parser.sections()}
                core = sections["core"]
                lineage = path.parent.relative_to(root).parts
                code = lineage[-1]
                parent = lineage[-2] if len(lineage) > 1 else None
                if code in ids:
                    raise ValueError(f"Duplicate Glottocode: {code}")
                ids.add(code)
                values = [
                    code,
                    core["name"],
                    core["level"],
                    core.get("latitude"),
                    core.get("longitude"),
                    parent,
                    lineage[0],
                    str(len(lineage) - 1),
                    json.dumps(lineage[:-1]),
                    path.relative_to(upstream).as_posix(),
                    json.dumps(sections, ensure_ascii=False),
                    text,
                    hashlib.sha256(data).hexdigest(),
                ]
                db.execute(
                    f"INSERT INTO nodes VALUES ({','.join('?' for _ in values)}, ?)",
                    [*values, number],
                )
                if parent:
                    edges.append((parent, code, len(edges) + 1))
                levels[core["level"]] += 1
            if not ids:
                raise ValueError("Glottolog tree contains no md.ini records")
            db.executemany("INSERT INTO edges VALUES (?, ?, ?)", edges)
            db.execute(
                "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT INTO metadata VALUES (?, ?)",
                [
                    (k, json.dumps(v))
                    for k, v in {"format": FORMAT, "tables": tables, "source": source}.items()
                ],
            )
            db.commit()
        manifest = {
            "format": FORMAT,
            "source": source,
            "counts": {
                "nodes": len(ids),
                "edges": len(edges),
                "roots": len(ids) - len(edges),
            },
            "levels": dict(levels),
            "source_counts": {"md.ini": len(ids)},
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        )
        if placeholder:
            (output / ".gitkeep").unlink()
            output.rmdir()
            (staging / ".gitkeep").touch()
        staging.rename(output)
        return manifest
    finally:
        if staging.exists():
            shutil.rmtree(staging)
