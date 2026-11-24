"""Read immutable parser-native assets independently of passage ingestion and retrieval."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def resource_path(root, relative):
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Asset paths must be resource-relative")
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Asset path escapes resource root")
    return path


class ParseAssets:
    def __init__(self, literature_root):
        self.root = Path(literature_root)
        pointer = json.loads((self.root / "parsed/current.json").read_text())
        manifest_path = resource_path(self.root, pointer["manifest"])
        if sha256(manifest_path) != pointer["sha256"]:
            raise ValueError("Parse manifest checksum mismatch")
        self.manifest = json.loads(manifest_path.read_text())
        if self.manifest["schema_version"] != 1:
            raise ValueError("Unsupported parse asset schema")
        self.records = {r["document_id"]: r for r in self.manifest["documents"]}
        if len(self.records) != len(self.manifest["documents"]):
            raise ValueError("Duplicate document identity")

    def get(self, document_id):
        if document_id in self.manifest.get("pending_document_ids", []):
            raise ValueError(
                "Advanced postprocessing is pending; retired standard assets are unavailable"
            )
        return self.records[document_id]

    def read(self, document_id, version=None):
        record = self.get(document_id)
        version = version or record["preferred"]
        if version not in record["versions"]:
            raise ValueError("Unavailable parse version")
        relative = record["versions"][version] + "/document.json"
        path = resource_path(self.root, relative)
        if sha256(path) != record["files"][relative]["sha256"]:
            raise ValueError("Parse content checksum mismatch")
        return json.loads(path.read_text())

    def verify(self, document_id, *, source=True):
        record = self.get(document_id)
        for relative, info in record["files"].items():
            path = resource_path(self.root, relative)
            if path.stat().st_size != info["bytes"] or sha256(path) != info["sha256"]:
                raise ValueError(f"Asset changed: {relative}")
        if (
            source
            and sha256(resource_path(self.root, record["source_pdf"])) != record["file_sha256"]
        ):
            raise ValueError("Source PDF changed")
        return {
            "document_id": document_id,
            "verified_files": len(record["files"]),
            "source_checked": source,
        }
