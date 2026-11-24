"""Publish one audited literature release descriptor and its explicit current pointer."""

import argparse
import json
import os
import tempfile
from pathlib import Path

from research_literature.commands.paths import default_library
from research_literature.reading.identity import sha256
from research_literature.search.knowledge_base import catalog_content_sha256, selected_release


def publish(
    root: Path, report_path: Path, release_id: str, *, chunks: str, embeddings: str, search: str
) -> dict:
    root, report_path = Path(root).resolve(), Path(report_path).resolve()
    if not release_id or "/" in release_id or ".." in release_id:
        raise ValueError("Unsafe release ID")
    report = json.loads(report_path.read_text())
    if report.get("status") != "passed":
        raise ValueError("Knowledge-base audit has not passed")
    paths = {"chunks": chunks, "embeddings": embeddings, "search": search}
    for value in paths.values():
        path = Path(value)
        if path.is_absolute() or not (root / path).resolve().is_relative_to(root):
            raise ValueError("Component manifest must be inside the library")
    parsed_pointer = json.loads((root / "parsed/current.json").read_text())
    components = {"parsed": parsed_pointer}
    for name in ("chunks", "embeddings", "search"):
        components[name] = {"manifest": paths[name], "sha256": sha256(root / paths[name])}
    if {name: item["sha256"] for name, item in components.items()} != report[
        "component_manifest_sha256"
    ]:
        raise ValueError("Audit and component manifests differ")
    catalog_hash = catalog_content_sha256(root / "catalog.sqlite")
    if catalog_hash != report["catalog_content_sha256"]:
        raise ValueError("Catalogue changed since the full audit")
    descriptor = {
        "schema": "literature-knowledge-base-v1",
        "status": "locked",
        "id": release_id,
        "catalog_content_sha256": catalog_hash,
        "audit_sha256": sha256(report_path),
        "scope": "source-linked_offline_foundation",
        **components,
    }
    destination = root / "releases" / f"{release_id}.json"
    pointer = root / "current.json"
    if pointer.exists() or destination.exists():
        raise FileExistsError("Selected release already exists; publish a new reviewed version")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x") as stream:
        json.dump(descriptor, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    value = {"release": destination.relative_to(root).as_posix(), "sha256": sha256(destination)}
    with tempfile.NamedTemporaryFile(mode="w", dir=root, prefix=".current-", delete=False) as tmp:
        json.dump(value, tmp, indent=2)
        tmp.write("\n")
        temporary = Path(tmp.name)
    try:
        os.link(temporary, pointer)  # Atomic publication, without replacing another selector.
        selected_release(root)
    except Exception:
        pointer.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_library())
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--id", required=True)
    for component in ("chunks", "embeddings", "search"):
        parser.add_argument(
            "--" + component, required=True, help="Manifest path relative to library root"
        )
    args = parser.parse_args()
    print(
        json.dumps(
            publish(
                args.root,
                args.audit,
                args.id,
                chunks=args.chunks,
                embeddings=args.embeddings,
                search=args.search,
            ),
            indent=2,
        )
    )
