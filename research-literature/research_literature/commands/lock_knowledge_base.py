"""Compile isolated preparation outputs into a verified, portable publication."""

import argparse
import json
import tempfile
from pathlib import Path

from research_literature.commands.verify_knowledge_base import verify
from research_literature.preparation.publication import (
    assemble_search,
    prepared_readings,
    seal,
    stage_catalogue,
)
from research_literature.reading.identity import sha256
from research_literature.releases import inside, name


def publish(root: Path, output: Path, release_id: str, *, chunks: Path, embeddings: Path):
    """Read an offline worker workspace, never install or write into the running service."""
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.exists() or output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("Destination must be a new independent library")
    name(release_id)
    if (root / "current.json").exists():
        raise ValueError("Expected unselected production workspace")
    selector = json.loads((root / "parsed/current.json").read_bytes())
    parse = inside(root, selector["manifest"])
    if sha256(parse) != selector["sha256"]:
        raise ValueError("Parse manifest checksum mismatch")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp) / "library"
        folder = candidate / "releases" / release_id
        stage_catalogue(root, root / "catalog.sqlite", candidate, folder / "catalog.sqlite")
        items = prepared_readings(
            root,
            candidate,
            json.loads(parse.read_bytes()),
            chunks,
            json.loads((chunks / "manifest.json").read_bytes()),
            embeddings,
            json.loads((embeddings / "manifest.json").read_bytes()),
        )
        search = assemble_search(candidate, folder, items)
        seal(candidate, release_id, items, search)
        result = verify(candidate)
        candidate.rename(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "output", "chunks", "embeddings"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--id", required=True, dest="release_id")
    print(json.dumps(publish(**vars(parser.parse_args())), ensure_ascii=False))
