"""Read historical source tables and persist checksum-bound evaluation bundles."""

import csv
import hashlib
import json
import tempfile
from pathlib import Path

from grammosaic.data.samples.preparation import _identity
from grammosaic.data.samples.readable_store import _encode
from grammosaic.data.samples.readable_types import scalar_type
from grammosaic.data.sources.database import SourceDatabase

GLOBAL_AREA_VERSION = "global-paper-area-evaluation-v1"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def content_hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def read_source_tables(root, source, tables):
    database = SourceDatabase(root / "databases/prepared" / source)
    records = {}
    with database.connect() as connection:
        for table in tables:
            rows = connection.execute(
                "SELECT ordinal,payload FROM records WHERE table_name=? ORDER BY ordinal", (table,)
            ).fetchall()
            if [ordinal for ordinal, _ in rows] != list(range(1, len(rows) + 1)):
                raise ValueError(
                    "Pilot source locators require complete contiguous source ordinals"
                )
            records[table] = [json.loads(payload) for _, payload in rows]
    identity = _identity(database.description()).model_dump(mode="json")
    return records, {
        "identity": identity,
        "tables": {
            name: {"records": len(rows), "content_sha256": content_hash(rows)}
            for name, rows in records.items()
        },
    }


def write_evaluation(result: dict, output: Path) -> None:
    """Write a complete new bundle with scalar CSVs and source-bound checksums."""
    if result.get("id") != content_hash(
        {key: value for key, value in result.items() if key != "id"}
    ):
        raise ValueError("Evaluation content changed after identity assignment")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".area-pilot-") as temporary:
        stage = Path(temporary) / "result"
        stage.mkdir()
        (stage / "evaluation.json").write_text(_json(result) + "\n", encoding="utf-8")
        schemas = {}
        for name, rows in result["tables"].items():
            fields = list(rows[0]) if rows else []
            if any(set(row) != set(fields) for row in rows):
                raise ValueError("Every pilot table row must have the same scalar columns")
            schemas[name] = {
                "rows": len(rows),
                "columns": [
                    {"name": field, "types": sorted({scalar_type(row[field]) for row in rows})}
                    for field in fields
                ],
            }
            with (stage / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=["evaluation_id", *fields])
                writer.writeheader()
                writer.writerows(
                    {
                        "evaluation_id": result["id"],
                        **{key: _encode(value) for key, value in row.items()},
                    }
                    for row in rows
                )
        manifest = {
            "version": result["version"],
            "id": result["id"],
            "tables": schemas,
            "null_marker": "\\N",
            "leading_backslash_escape": "one additional backslash",
            "files": {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(stage.iterdir())
            },
        }
        (stage / "manifest.json").write_text(_json(manifest) + "\n", encoding="utf-8")
        if output.exists():
            raise FileExistsError(output)
        stage.rename(output)


def read_global_evaluation(bundle: Path) -> dict:
    manifest = json.loads((bundle / "manifest.json").read_text())
    for name, expected in manifest["files"].items():
        if (
            Path(name).name != name
            or hashlib.sha256((bundle / name).read_bytes()).hexdigest() != expected
        ):
            raise ValueError("Frozen input checksum mismatch")
    result = json.loads((bundle / "evaluation.json").read_text())
    if (
        result["version"] != GLOBAL_AREA_VERSION
        or result["id"] != manifest["id"]
        or result["id"] != content_hash({k: v for k, v in result.items() if k != "id"})
    ):
        raise ValueError("Frozen input identity mismatch")
    return result
