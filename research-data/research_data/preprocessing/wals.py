"""Lossless preparation of WALS's published CLDF tables and local media."""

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
from urllib.parse import unquote, urlsplit

from ..source_catalog import SOURCE_FORMATS
from .language_analysis import add_analysis
from .wals_text import add_chapter_texts

FORMAT = SOURCE_FORMATS["wals"]
_TABLES = {
    "parameters.csv": "variables",
    "values.csv": "observations",
    "languages.csv": "languages",
    "chapters.csv": "chapters",
    "codes.csv": "codes",
    "examples.csv": "examples",
    "language_names.csv": "language_names",
    "countries.csv": "countries",
    "media.csv": "media",
    "genealogy.csv": "genealogy",
    "areas.csv": "topics",
    "contributors.csv": "contributors",
}
_IDS = {
    "variables": "variable_id",
    "observations": "observation_id",
    "languages": "language_id",
    "chapters": "chapter_id",
    "codes": "code_id",
    "examples": "example_id",
    "language_names": "language_name_id",
    "countries": "country_id",
    "media": "media_id",
    "genealogy": "tree_id",
    "topics": "topic_id",
    "contributors": "contributor_id",
}


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _column(table: str, name: str) -> str:
    if name == "ID" and table in _IDS:
        return _IDS[table]
    contextual = {
        ("language_names", "Language_ID"): "language_ids",
        ("observations", "Example_ID"): "example_ids",
        ("chapters", "Contributor_ID"): "contributor_ids",
        ("chapters", "With_Contributor_ID"): "with_contributor_ids",
        ("languages", "Country_ID"): "country_ids",
    }
    if (table, name) in contextual:
        return contextual[table, name]
    special = {
        "Chapter_ID": "chapter_id",
        "Area_ID": "topic_id",
        "Contribution_ID": "chapter_id",
        "Download_URL": "download_url",
        "Language_ID": "language_id",
        "Parameter_ID": "variable_id",
        "Value": "value_raw",
        "ColumnSpec": "column_spec",
        "ISO639P3code": "iso639p3code",
    }
    if name in special:
        return special[name]
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"[^A-Za-z0-9_]+", "_", normalized).strip("_").lower()


def _source_info(metadata_path: Path, output: Path, metadata: dict) -> dict:
    info = {
        "metadata_path": os.path.relpath(metadata_path, output),
        "metadata": {key: value for key, value in metadata.items() if key != "tables"},
    }
    upstream = metadata_path.parent.parent
    attachments = {
        "sources": metadata_path.parent / "sources.bib",
        "cldf_readme": metadata_path.parent / "README.md",
        "readme": upstream / "README.md",
        "errata": upstream / "ERRATA.md",
        "license": upstream / "LICENSE",
        "docs": metadata_path.parent / "docs",
        "descriptions": upstream / "raw" / "descriptions",
    }
    info["attachments"] = {
        key: os.path.relpath(path, output)
        for key, path in attachments.items()
        if path.exists()
    }
    for ancestor in metadata_path.parents:
        provenance = ancestor / "provenance.json"
        if provenance.is_file():
            data = json.loads(provenance.read_text(encoding="utf-8"))
            info.update(snapshot_commit=data.get("commit"), provenance=data)
            break
    return info


def _validate(connection: sqlite3.Connection, definitions: dict) -> None:
    # Validate declared references, including separator-delimited contributor IDs.
    for filename, table in _TABLES.items():
        schema = definitions[filename]["tableSchema"]
        columns = {column["name"]: column for column in schema["columns"]}
        foreign_keys = list(schema.get("foreignKeys", []))
        # Country_ID is declared as a list but upstream omits its foreign key.
        if table == "languages" and "Country_ID" in columns:
            foreign_keys.append(
                {
                    "columnReference": ["Country_ID"],
                    "reference": {
                        "resource": "countries.csv",
                        "columnReference": ["ID"],
                    },
                }
            )
        for foreign in foreign_keys:
            reference = foreign["reference"]
            resource = reference["resource"]
            if resource not in _TABLES:
                raise ValueError(
                    f"{filename}: unsupported foreign-key resource {resource!r}"
                )
            source_names = foreign["columnReference"]
            target_names = reference["columnReference"]
            source_names = (
                [source_names] if isinstance(source_names, str) else source_names
            )
            target_names = (
                [target_names] if isinstance(target_names, str) else target_names
            )
            if len(source_names) != 1 or len(target_names) != 1:
                raise ValueError(f"{filename}: unsupported composite foreign key")
            original = source_names[0]
            column = _column(table, original)
            target = _TABLES[resource]
            target_column = _column(target, target_names[0])
            valid = {
                row[0]
                for row in connection.execute(
                    f"SELECT {_quote(target_column)} FROM {_quote(target)}"
                )
            }
            spec = columns[original]
            nulls = spec.get("null", schema.get("null", [""]))
            nulls = [nulls] if isinstance(nulls, str) else nulls
            for number, value in connection.execute(
                f"SELECT _source_row, {_quote(column)} FROM {_quote(table)}"
            ):
                if value in nulls or value == "":
                    if spec.get("required", False):
                        raise ValueError(
                            f"{table} source row {number}: missing required {column}"
                        )
                    continue
                parts = (
                    value.split(spec["separator"]) if spec.get("separator") else [value]
                )
                for part in parts:
                    if part not in valid:
                        raise ValueError(
                            f"{table} source row {number}: {column}={part!r} "
                            f"does not reference {target}.{target_column}"
                        )
    # These relationships are structural even in a minimal metadata fixture.
    for table, column, target, target_column, optional in [
        ("codes", "variable_id", "variables", "variable_id", False),
        ("observations", "language_id", "languages", "language_id", False),
        ("observations", "variable_id", "variables", "variable_id", False),
        ("observations", "code_id", "codes", "code_id", True),
    ]:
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
        raise ValueError(
            f"Observation {row[0]!r}: code {row[1]!r} belongs to another variable"
        )


def _derive(
    connection: sqlite3.Connection, table_info: dict, root: Path, output: Path
) -> None:
    definitions = {
        "languages": {
            "record_kind": {
                "name": "record_kind",
                "datatype": "string",
                "description": "Source ID prefix: family-, subfamily-, genus-; otherwise language.",
            }
        },
        "media": {
            "local_path": {
                "name": "local_path",
                "datatype": "string",
                "description": "Local source file, relative to prepared directory.",
            },
            "read_format": {
                "name": "read_format",
                "datatype": "string",
                "description": "Reading format from actual local filename suffix.",
            },
        },
    }
    for table, columns in definitions.items():
        table_info[table]["derived_columns"] = columns
        for column in columns:
            connection.execute(
                f"ALTER TABLE {_quote(table)} ADD COLUMN {_quote(column)} TEXT"
            )
    for (identifier,) in connection.execute(
        "SELECT language_id FROM languages"
    ).fetchall():
        kind = next(
            (
                kind
                for kind in ("family", "subfamily", "genus")
                if identifier.startswith(kind + "-")
            ),
            "language",
        )
        connection.execute(
            "UPDATE languages SET record_kind=? WHERE language_id=?", (kind, identifier)
        )
    for identifier, uri in connection.execute(
        "SELECT media_id, download_url FROM media"
    ).fetchall():
        parsed = urlsplit(uri)
        local_path, read_format = "", ""
        if uri and parsed.scheme in ("", "file") and not parsed.netloc:
            # WALS file:/docs/... is rooted at the CLDF directory, not the host root.
            path = root / unquote(parsed.path).lstrip("/")
            if not path.is_file():
                raise FileNotFoundError(
                    f"Media {identifier!r}: local source file not found: {path}"
                )
            local_path = os.path.relpath(path, output)
            suffix = path.suffix.lower()
            read_format = {
                ".html": "html",
                ".htm": "html",
                ".md": "markdown",
                ".markdown": "markdown",
                ".nex": "nexus",
                ".nexus": "nexus",
            }.get(suffix, suffix.lstrip(".") or "binary")
        connection.execute(
            "UPDATE media SET local_path=?, read_format=? WHERE media_id=?",
            (local_path, read_format, identifier),
        )


def prepare(source: Path, output: Path) -> dict:
    """Publish a new prepared directory atomically; retain all source cells as TEXT.

    ``source`` is a CLDF directory or metadata path.
    Destinations must be absent, empty, or contain only an empty regular .gitkeep.
    """
    source, output = Path(source).resolve(), Path(output).absolute()
    metadata_path = (
        source / "StructureDataset-metadata.json" if source.is_dir() else source
    )
    if not metadata_path.is_file():
        raise FileNotFoundError(f"WALS CLDF metadata not found: {metadata_path}")
    placeholder = False
    if output.exists() or output.is_symlink():
        entries = list(output.iterdir()) if output.is_dir() else []
        placeholder = (
            len(entries) == 1
            and entries[0].name == ".gitkeep"
            and not entries[0].is_symlink()
            and entries[0].is_file()
            and entries[0].stat().st_size == 0
        )
        if output.is_symlink() or not output.is_dir() or (entries and not placeholder):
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
    inputs = [
        (filename, table, definitions[filename]) for filename, table in _TABLES.items()
    ]
    source_info["files"] = {table: filename for filename, table, _ in inputs}
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    connection = None
    try:
        connection = sqlite3.connect(staging / "data.sqlite")
        table_info, source_counts, counts = {}, {}, {}
        for filename, table, definition in inputs:
            schema = definition.get("tableSchema", {})
            schema_by_name = {
                column["name"]: column for column in schema.get("columns", [])
            }
            with (metadata_path.parent / filename).open(
                encoding="utf-8-sig", newline=""
            ) as stream:
                reader = csv.reader(stream)
                header = next(reader, None)
                if not header or len(header) != len(set(header)):
                    raise ValueError(f"{filename}: missing or duplicate CSV header")
                if set(schema_by_name) - set(header):
                    raise ValueError(f"{filename}: CSV header omits schema columns")
                names = [_column(table, name) for name in header]
                if (
                    any(not name for name in names)
                    or len({name.casefold() for name in names + ["_source_row"]})
                    != len(names) + 1
                ):
                    raise ValueError(
                        f"{filename}: normalized column naming collision: {names}"
                    )
                reserved = {
                    "languages": {"record_kind"},
                    "media": {"local_path", "read_format"},
                    "observations": {"source_missing"},
                }.get(table, set())
                if reserved.intersection(name.casefold() for name in names):
                    raise ValueError(
                        f"{filename}: source column conflicts with derived column"
                    )
                primary = _IDS.get(table)
                if primary and primary not in names:
                    raise ValueError(f"{filename}: missing ID column")
                table_info[table] = {
                    "source_table": filename,
                    "columns": {
                        normalized: schema_by_name.get(original, {"name": original})
                        for normalized, original in zip(names, header, strict=True)
                    },
                    "primary_key": primary,
                    "source_metadata": {
                        key: value
                        for key, value in definition.items()
                        if key != "tableSchema"
                    },
                    "schema_metadata": {
                        key: value for key, value in schema.items() if key != "columns"
                    },
                }
                columns_sql = ", ".join(
                    f"{_quote(name)} TEXT"
                    + (
                        f" PRIMARY KEY NOT NULL CHECK({_quote(name)} != '')"
                        if name == primary
                        else ""
                    )
                    for name in names
                )
                connection.execute(
                    f"CREATE TABLE {_quote(table)} ({columns_sql}, _source_row INTEGER NOT NULL)"
                )
                placeholders = ",".join("?" for _ in names + ["_source_row"])
                insert = f"INSERT INTO {_quote(table)} VALUES ({placeholders})"
                count = 0
                for number, row in enumerate(reader, 1):
                    if len(row) != len(header):
                        raise ValueError(
                            f"{filename} source row {number}: "
                            f"expected {len(header)} cells, found {len(row)}"
                        )
                    try:
                        connection.execute(insert, row + [number])
                    except sqlite3.IntegrityError as error:
                        raise ValueError(
                            f"{filename} source row {number}: invalid or duplicate ID ({error})"
                        ) from error
                    count += 1
                counts[table] = source_counts[filename] = count
        _validate(connection, definitions)
        _derive(connection, table_info, metadata_path.parent, output)
        counts["variable_coverage"] = add_analysis(
            connection,
            metadata,
            definitions["values.csv"],
            table_info,
            language_only=True,
        )
        counts["chapter_texts"] = add_chapter_texts(connection, table_info, output)
        for table, columns in [
            ("observations", ("variable_id", "language_id")),
            ("observations", ("language_id",)),
            ("codes", ("variable_id",)),
        ]:
            index = "idx_" + table + "_" + "_".join(columns)
            connection.execute(
                f"CREATE INDEX {_quote(index)} ON {_quote(table)} "
                f"({','.join(map(_quote, columns))})"
            )
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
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
        if output.exists() or output.is_symlink():
            if output.is_symlink() or not output.is_dir():
                raise FileExistsError(
                    f"Prepared target changed during preparation: {output}"
                )
            if placeholder:
                original = output / ".gitkeep"
                if (
                    original.is_symlink()
                    or not original.is_file()
                    or original.stat().st_size
                    or list(output.iterdir()) != [original]
                ):
                    raise FileExistsError(
                        f"Prepared target changed during preparation: {output}"
                    )
                (staging / ".gitkeep").touch()
                original.unlink()
            output.rmdir()
        staging.rename(output)
        return manifest
    finally:
        if connection is not None:
            connection.close()
        if staging.exists():
            shutil.rmtree(staging)
