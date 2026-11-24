"""Read a source-wide, checksum-bound Area catalog without sampling."""

import hashlib
import json
from pathlib import Path

CATALOG_VERSION = "source-wide-area-catalog-v1"
CATALOG_TABLES = frozenset(
    {"assignments", "targets", "representatives", "donor_candidates", "coverage"}
)


def catalog_id(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def read_area_catalog(path: Path) -> dict:
    """Resolve a frozen directory/current pointer and verify every saved artifact."""
    expected = None
    if path.is_file():
        pointer = json.loads(path.read_text())
        if pointer.get("version") != CATALOG_VERSION:
            raise ValueError("Unsupported Area catalog pointer")
        expected = pointer["id"]
        path = path.parent / pointer["directory"]
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest["version"] != CATALOG_VERSION or (expected and manifest["id"] != expected):
        raise ValueError("Area catalog identity/version mismatch")
    expected_files = {"evaluation.json", *(f"{name}.csv" for name in CATALOG_TABLES)}
    if set(manifest.get("files", {})) != expected_files:
        raise ValueError("Area catalog artifact inventory mismatch")
    for name, checksum in manifest["files"].items():
        if (
            Path(name).name != name
            or hashlib.sha256((path / name).read_bytes()).hexdigest() != checksum
        ):
            raise ValueError("Area catalog artifact checksum mismatch")
    result = json.loads((path / "evaluation.json").read_text())
    if (
        result.get("version") != CATALOG_VERSION
        or set(result.get("tables", {})) != CATALOG_TABLES
        or result["id"] != manifest["id"]
        or result["id"] != catalog_id({k: v for k, v in result.items() if k != "id"})
    ):
        raise ValueError("Area catalog content identity mismatch")
    targets = [
        (r["target_source"], r["target_table"], r["target_object_id"])
        for r in result["tables"]["assignments"]
    ]
    if len(targets) != len(set(targets)):
        raise ValueError("Repeated native Area catalog object")
    return result
