"""Lossless preparation of the D-PLACE aggregate CLDF tables."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from ..source_catalog import SOURCE_FORMATS
from .dplace_analysis import add_analysis

FORMAT = SOURCE_FORMATS["dplace"]
_TABLES = {
    "contributions.csv": "contributions",
    "societies.csv": "societies",
    "variables.csv": "variables",
    "codes.csv": "codes",
    "data.csv": "observations",
    "trees.csv": "trees",
    "media.csv": "media",
}
_IDS = {name: name.rstrip("s") + "_id" for name in _TABLES.values()}
_IDS.update(societies="society_id", languoids="languoid_id", media="media_id")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _column(table: str, name: str) -> str:
    if name == "ID":
        return _IDS[table]
    special = {
        "ColumnSpec": "column_spec",
        "origLat": "original_latitude",
        "origLong": "original_longitude",
        "ISO639P3code": "iso639p3code",
        "Var_ID": "variable_id",
        "Soc_ID": "society_id",
    }
    if name == "Contribution_ID":
        return {"societies": "society_collection_id", "variables": "dataset_id"}.get(
            table, "contribution_id"
        )
    if table == "variables" and name == "type":
        return "source_type"
    if table == "observations" and name == "Value":
        return "value_raw"
    if table == "codes" and name == "ord":
        return "source_order"
    if name in special:
        return special[name]
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"[^A-Za-z0-9_]+", "_", normalized).strip("_").lower()


def _source_info(metadata_path: Path, output: Path, metadata: dict) -> dict:
    info = {
        "metadata_path": os.path.relpath(metadata_path, output),
        "metadata": {key: value for key, value in metadata.items() if key != "tables"},
    }
    for ancestor in metadata_path.parents:
        provenance = ancestor / "provenance.json"
        if provenance.is_file():
            data = json.loads(provenance.read_text(encoding="utf-8"))
            info["snapshot_commit"] = data.get("commit")
            info["provenance"] = data
            break
    return info


def _validate(connection: sqlite3.Connection) -> None:
    references = [
        (
            "societies",
            "society_collection_id",
            "contributions",
            "contribution_id",
            False,
        ),
        ("languoids", "contribution_id", "contributions", "contribution_id", False),
        ("variables", "dataset_id", "contributions", "contribution_id", False),
        ("codes", "variable_id", "variables", "variable_id", False),
        ("observations", "society_id", "societies", "society_id", False),
        ("observations", "variable_id", "variables", "variable_id", False),
        ("observations", "code_id", "codes", "code_id", True),
        ("trees", "media_id", "media", "media_id", False),
        ("trees", "contribution_id", "contributions", "contribution_id", False),
    ]
    for table, column, target, target_column, optional in references:
        skip = f"s.{_quote(column)} != '' AND " if optional else ""
        row = connection.execute(
            f"SELECT s._source_row, s.{_quote(column)} FROM {_quote(table)} s "
            f"LEFT JOIN {_quote(target)} t ON s.{_quote(column)}=t.{_quote(target_column)} "
            f"WHERE {skip}t.{_quote(target_column)} IS NULL LIMIT 1"
        ).fetchone()
        if row:
            raise ValueError(
                f"{table} source row {row[0]}: {column}={row[1]!r} "
                f"does not reference {target}.{target_column}"
            )
    row = connection.execute(
        "SELECT o.observation_id, o.code_id FROM observations o JOIN codes c USING(code_id) "
        "WHERE o.variable_id != c.variable_id LIMIT 1"
    ).fetchone()
    if row:
        raise ValueError(f"Observation {row[0]!r}: code {row[1]!r} belongs to another variable")


def prepare(source: Path, output: Path) -> dict:
    """Prepare a CLDF metadata file/directory into a new directory atomically.

    Every source cell is stored as TEXT, without missing-value or list parsing.
    Languoid contribution references retain the name ``contribution_id``.
    ``output`` is the prepared directory itself, containing data.sqlite and manifest.json.
    """
    source, output = Path(source).resolve(), Path(output).absolute()
    metadata_path = source / "StructureDataset-metadata.json" if source.is_dir() else source
    if not metadata_path.is_file():
        raise FileNotFoundError(f"D-PLACE CLDF metadata not found: {metadata_path}")
    placeholder = False
    if output.exists():
        entries = list(output.iterdir()) if output.is_dir() else []
        placeholder = (
            len(entries) == 1
            and entries[0].name == ".gitkeep"
            and not entries[0].is_symlink()
            and entries[0].is_file()
            and entries[0].stat().st_size == 0
        )
        if not output.is_dir() or (entries and not placeholder):
            raise FileExistsError(
                "Prepared target must be absent, empty, or contain only an empty regular "
                f".gitkeep: {output}"
            )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    definitions = {table["url"]: table for table in metadata["tables"]}
    missing = set(_TABLES) - definitions.keys()
    if missing:
        raise ValueError(f"CLDF metadata is missing required tables: {sorted(missing)}")
    source_info = _source_info(metadata_path, output, metadata)
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    connection = None
    try:
        connection = sqlite3.connect(staging / "data.sqlite")
        table_info, source_counts, counts = {}, {}, {}
        society_ids = set()
        for filename, base_table in _TABLES.items():
            definition = definitions[filename]
            schemas = definition["tableSchema"]["columns"]
            schema_by_name = {column["name"]: column for column in schemas}
            with (metadata_path.parent / filename).open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream)
                header = next(reader, None)
                if not header or len(header) != len(set(header)):
                    raise ValueError(f"{filename}: missing or duplicate CSV header")
                if set(schema_by_name) - set(header):
                    raise ValueError(f"{filename}: CSV header omits schema columns")
                destinations = (
                    [base_table, "languoids"] if base_table == "societies" else [base_table]
                )
                inserts = {}
                for table in destinations:
                    names = [_column(table, name) for name in header]
                    if (
                        any(not name for name in names)
                        or len(set(name.casefold() for name in names + ["_source_row"]))
                        != len(names) + 1
                    ):
                        raise ValueError(f"{filename}: normalized column naming collision: {names}")
                    primary = _IDS[table]
                    if primary not in names:
                        raise ValueError(f"{filename}: missing ID column")
                    table_info[table] = {
                        "source_table": filename,
                        "columns": {
                            normalized: schema_by_name.get(original, {"name": original})
                            for normalized, original in zip(names, header, strict=True)
                        },
                        "primary_key": primary,
                        "source_metadata": {
                            key: value for key, value in definition.items() if key != "tableSchema"
                        },
                        "schema_metadata": {
                            key: value
                            for key, value in definition["tableSchema"].items()
                            if key != "columns"
                        },
                    }
                    columns_sql = ", ".join(
                        f"{_quote(name)} TEXT"
                        + (
                            " PRIMARY KEY NOT NULL CHECK(" + _quote(name) + " != '')"
                            if name == primary
                            else ""
                        )
                        for name in names
                    )
                    connection.execute(
                        f"CREATE TABLE {_quote(table)} "
                        f"({columns_sql}, _source_row INTEGER NOT NULL)"
                    )
                    inserts[table] = (
                        f"INSERT INTO {_quote(table)} VALUES "
                        f"({','.join('?' for _ in names + ['_source_row'])})"
                    )
                    counts[table] = 0
                source_counts[filename] = 0
                for number, row in enumerate(reader, 1):
                    if len(row) != len(header):
                        raise ValueError(
                            f"{filename} source row {number}: "
                            f"expected {len(header)} cells, found {len(row)}"
                        )
                    table = base_table
                    if base_table == "societies":
                        kind = row[header.index("type")]
                        if kind not in ("society", "languoid"):
                            raise ValueError(
                                f"{filename} source row {number}: unknown entity type {kind!r}"
                            )
                        identifier = row[header.index("ID")]
                        if identifier in society_ids:
                            raise ValueError(
                                f"{filename} source row {number}: duplicate ID {identifier!r}"
                            )
                        society_ids.add(identifier)
                        table = "societies" if kind == "society" else "languoids"
                    try:
                        connection.execute(inserts[table], row + [number])
                    except sqlite3.IntegrityError as error:
                        raise ValueError(
                            f"{filename} source row {number}: invalid or duplicate ID ({error})"
                        ) from error
                    counts[table] += 1
                    source_counts[filename] += 1
        connection.execute(
            "CREATE VIEW datasets AS SELECT * FROM contributions WHERE type = 'dataset'"
        )
        table_info["datasets"] = table_info["contributions"]
        counts["datasets"] = connection.execute("SELECT count(*) FROM datasets").fetchone()[0]
        _validate(connection)
        for table, columns in [
            ("observations", ("variable_id", "society_id")),
            ("observations", ("society_id",)),
            ("societies", ("society_collection_id",)),
            ("variables", ("dataset_id",)),
            ("codes", ("variable_id",)),
        ]:
            index = "idx_" + table + "_" + "_".join(columns)
            connection.execute(
                f"CREATE INDEX {_quote(index)} ON {_quote(table)} "
                f"({','.join(map(_quote, columns))})"
            )
        counts["variable_coverage"] = add_analysis(
            connection, metadata, definitions["data.csv"], table_info
        )
        connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                (key, json.dumps(value, ensure_ascii=False))
                for key, value in [("format", FORMAT), ("tables", table_info), ("source", source_info)]
            ],
        )
        connection.commit()
        connection.close()
        connection = None
        manifest = {
            "format": FORMAT,
            "source": source_info,
            "source_counts": source_counts,
            "counts": counts,
            "generated_at": datetime.now(UTC).isoformat(),
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if output.exists():
            if placeholder:
                original_placeholder = output / ".gitkeep"
                # Recheck before publication; never remove a changed placeholder.
                if (
                    original_placeholder.is_symlink()
                    or not original_placeholder.is_file()
                    or original_placeholder.stat().st_size
                ):
                    raise FileExistsError(f"Prepared target changed during preparation: {output}")
                (staging / ".gitkeep").touch()
                original_placeholder.unlink()
            output.rmdir()
        staging.rename(output)
        return manifest
    finally:
        if connection is not None:
            connection.close()
        if staging.exists():
            shutil.rmtree(staging)
