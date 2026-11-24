"""Publish a parser-native release from an explicit frozen selection; never reparse or chunk."""

import argparse
import hashlib
import json
from pathlib import Path

from research_literature.commands.recovery import _copy
from research_literature.preparation.parse_assets import sha256


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def publish(root, selection_path, release):
    if Path(release).name != release or release in {".", ".."}:
        raise ValueError("Release must be a directory name")
    if (root / "parsed/current.json").exists():
        raise FileExistsError("Existing current pointer requires explicit release selection")
    selection = json.loads(selection_path.read_text())
    target = root / "parsed" / "releases" / release
    staging = target.with_name(target.name + ".partial")
    if target.exists() or staging.exists():
        raise FileExistsError("Use a fresh release")
    staging.mkdir(parents=True)
    records, moves = [], []
    seen = set()
    for item in selection["documents"]:
        raw = Path(item["raw"])
        original = json.loads((raw / "input.json").read_text())
        doc_id, digest = original["document_id"], original["sha256"]
        if doc_id in seen or doc_id != item["document_id"]:
            raise ValueError("Duplicate or mismatched source identity")
        seen.add(doc_id)
        source = Path(original["pdf"]).resolve()
        if not source.is_relative_to(root.resolve()) or sha256(source) != digest:
            raise ValueError("Source mismatch")
        versions = {"raw": raw}
        if item.get("refined"):
            versions["refined"] = Path(item["refined"])
        record = {
            "document_id": doc_id,
            "work_id": original["work_id"],
            "file_sha256": digest,
            "source_pdf": str(source.relative_to(root.resolve())),
            "parser": "MinerU 4.0.7",
            "tier": original["tier"],
            "parse_mode": "txt",
            "pages": original["pages"],
            "preferred": "refined" if "refined" in versions else "raw",
            "postprocessing": item["postprocessing"],
            "versions": {},
            "files": {},
            "limitations": item.get("limitations", []),
        }
        for name, folder in versions.items():
            prefix = Path("parsed") / "releases" / release / "documents" / digest / name
            record["versions"][name] = str(prefix)
            document = json.loads((folder / "document.json").read_text())
            if [p["page_idx"] for p in document["pages"]] != list(range(original["pages"])):
                raise ValueError("Incomplete page coverage")
            if name == "refined":
                proof = json.loads((folder / "refinement.json").read_text())
                if proof["source_files_sha256"]["document.json"] != sha256(raw / "document.json"):
                    raise ValueError("Refinement refers to another raw parse")
            for file in sorted(folder.rglob("*")):
                if not file.is_file() or file.name == "model_output.json":
                    continue
                if file.is_symlink():
                    raise ValueError("Source asset symlink")
                local = file.relative_to(folder)
                dest = staging / "documents" / digest / name / local
                _copy(file, dest)
                before, after = sha256(file), sha256(dest)
                if before != after:
                    raise ValueError("Copy mismatch")
                relative = str(prefix / local)
                record["files"][relative] = {"sha256": after, "bytes": dest.stat().st_size}
                moves.append({"old": str(file), "new": str(root / relative), "sha256": after})
        seed = digest + record["files"][record["versions"]["raw"] + "/document.json"]["sha256"]
        if "refined" in versions:
            seed += record["files"][record["versions"]["refined"] + "/document.json"]["sha256"]
        record["asset_id"] = "parse:" + hashlib.sha256(seed.encode()).hexdigest()
        records.append(record)
    manifest = {
        "schema_version": 1,
        "release": release,
        "documents": records,
        "counts": {
            "documents": len(records),
            "advanced": sum(r["tier"] == "advanced" for r in records),
            "standard": sum(r["tier"] == "standard" for r in records),
            "refined": sum(r["preferred"] == "refined" for r in records),
        },
        "boundary": "Parser-native assets, not passages, chunks, embeddings or indexes",
    }
    write(staging / "manifest.json", manifest)
    write(staging / "relocation.json", moves)
    staging.rename(target)
    pointer = root / "parsed/current.json"
    if pointer.exists():
        raise FileExistsError("Existing current pointer requires explicit release selection")
    temporary = pointer.with_suffix(".partial")
    write(
        temporary,
        {
            "manifest": str(target.relative_to(root) / "manifest.json"),
            "sha256": sha256(target / "manifest.json"),
        },
    )
    temporary.rename(pointer)
    return manifest["counts"]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("selection", type=Path)
    p.add_argument("release")
    a = p.parse_args()
    print(publish(a.root, a.selection, a.release))
