"""Read installed source tables and persist checksum-bound evaluation bundles."""

import csv
import hashlib
import json
import math
import tempfile
from pathlib import Path

from research_data.access import open_database
from research_data.tools import json_safe

_NULL = "\\N"
GLOBAL_AREA_VERSION = "global-paper-area-evaluation-v1"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def content_hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def scalar_type(value) -> str:
    """Describe the actual source scalar, distinguishing bool from int."""
    if value is None:
        return "null"
    if type(value) is str:
        return "string"
    if type(value) is bool:
        return "boolean"
    if type(value) is int:
        return "integer"
    if type(value) is float and math.isfinite(value):
        return "number"
    raise ValueError("Readable cells must be finite JSON scalars")


def _encode(value) -> str:
    actual = scalar_type(value)
    if actual == "null":
        return _NULL
    if actual == "string":
        return "\\" + value if value.startswith("\\") else value
    if actual == "boolean":
        return "true" if value else "false"
    return str(value)


def key(*parts):
    return content_hash(parts)


def read_source_tables(root, source, tables):
    """Select only reviewed fields and preserve native names and row order."""
    names = {"societies.csv": "societies", "Register": "register", "Definitions/Areas": "areas"}
    records = {}
    with open_database(source, root=root) as database:
        for table in tables:
            name = names[table]
            fields = {
                field: schema["name"] for field, schema in database.schema(name)["columns"].items()
            }
            records[table] = [
                {fields[k]: json_safe(v) for k, v in row.items()}
                for row in database.table(name, columns=list(fields))
            ]
        identity = {"source": source, "version": database.metadata["source"]["snapshot_commit"]}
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
