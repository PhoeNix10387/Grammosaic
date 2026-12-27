"""Prepare AUTOTYP Register and Area definitions without merging source objects."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from ..source_catalog import SOURCE_FORMATS

FORMAT = SOURCE_FORMATS["autotyp"]


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def prepare(source: str | Path, output: str | Path) -> dict:
    """Read an upstream directory (or its snapshot parent) into a prepared store.

    CSV cells and YAML documentation are retained verbatim. JSON is supplementary
    source material, not substituted for the CSV publication.
    """
    source, output = Path(source).resolve(), Path(output).resolve()
    if (source / "upstream").is_dir():
        source = source / "upstream"
    if any((output / name).exists() for name in ("data.sqlite", "manifest.json")):
        raise FileExistsError(f"Prepared output already exists: {output}")
    output.mkdir(parents=True, exist_ok=True)
    tables, hashes = {}, {}
    fd, temporary = tempfile.mkstemp(prefix=".autotyp-", suffix=".sqlite", dir=output)
    os.close(fd)
    connection = sqlite3.connect(temporary)
    try:
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        for name, stem in (("register", "Register"), ("areas", "Definitions/Areas")):
            csv_path = source / "data/csv" / (stem + ".csv")
            yaml_path = source / "metadata" / (stem + ".yaml")
            with csv_path.open(encoding="utf-8", newline="") as stream:
                reader = csv.reader(stream)
                columns = next(reader)
                if len(columns) != len(set(columns)) or "_source_row" in columns:
                    raise ValueError(f"Invalid columns in {csv_path}")
                connection.execute(
                    f"CREATE TABLE {_quote(name)} ("
                    + ",".join(f"{_quote(c)} TEXT NOT NULL" for c in columns)
                    + ", _source_row INTEGER PRIMARY KEY)"
                )
                count = 0
                for count, row in enumerate(reader, 1):
                    if len(row) != len(columns):
                        raise ValueError(
                            f"Invalid field count in {csv_path}, record {count}"
                        )
                    connection.execute(
                        f"INSERT INTO {_quote(name)} VALUES ("
                        + ",".join("?" for _ in range(len(columns) + 1))
                        + ")",
                        [*row, count],
                    )
            tables[name] = {
                "source_table": str(csv_path.relative_to(source)),
                "columns": {
                    c: {"name": c, "datatype": "string", "null": [""]} for c in columns
                },
                "row_count": count,
                "source_metadata": {"yaml_text": yaml_path.read_text(encoding="utf-8")},
            }
            for path in (csv_path, yaml_path, source / "data/json" / (stem + ".json")):
                if path.exists():
                    hashes[str(path.relative_to(source))] = hashlib.sha256(
                        path.read_bytes()
                    ).hexdigest()
        ids = connection.execute("SELECT LID FROM register").fetchall()
        if any(not row[0] for row in ids) or len(ids) != len(set(ids)):
            raise ValueError("Register LID must be present and unique")
        aliases = {
            "language_id": "LID",
            "name": "Language",
            "glottocode": "Glottocode",
            "iso639p3code": "ISO639_3",
            "latitude": "Latitude",
            "longitude": "Longitude",
            "area": "Area",
            "stock": "Stock",
            "continent": "Continent",
            "macrocontinent": "Macrocontinent",
        }
        connection.execute(
            "CREATE VIEW languages AS SELECT "
            + ",".join(
                f"NULLIF({_quote(src)}, '') AS {_quote(alias)}"
                for alias, src in aliases.items()
            )
            + ", _source_row FROM register"
        )
        tables["languages"] = {
            "source_table": None,
            "columns": {
                alias: {
                    "name": alias,
                    "source_column": src,
                    "datatype": "decimal"
                    if alias in {"latitude", "longitude"}
                    else "string",
                    "null": [""],
                }
                for alias, src in aliases.items()
            },
            "row_count": len(ids),
        }
        # Coordinates are checked for utility; no point or Area is inferred.
        for lid, lat, lon in connection.execute(
            "SELECT LID, Latitude, Longitude FROM register"
        ):
            if (
                lat
                and not -90 <= float(lat) <= 90
                or lon
                and not -180 <= float(lon) <= 180
            ):
                raise ValueError(f"Out-of-range coordinate for LID {lid}")
        provenance_path = source.parent / "provenance.json"
        provenance = (
            json.loads(provenance_path.read_text()) if provenance_path.exists() else {}
        )
        info = {
            "metadata_path": os.path.relpath(source / "data/csv/Register.csv", output),
            "attachments": {
                name: os.path.relpath(source / relative, output)
                for name, relative in {
                    "register": "data/csv/Register.csv",
                    "areas": "data/csv/Definitions/Areas.csv",
                    "register_metadata": "metadata/Register.yaml",
                    "areas_metadata": "metadata/Definitions/Areas.yaml",
                    "readme": "readme.md",
                    "license": "LICENSE",
                }.items()
                if (source / relative).exists()
            },
            "upstream_path": os.path.relpath(source, output),
            "snapshot_commit": provenance.get("commit"),
            "provenance": provenance,
            "sha256": hashes,
            "metadata": {},
        }
        metadata = {
            "format": FORMAT,
            "source": info,
            "tables": tables,
            "scope": "Register and source Area definitions only; no measurements or cross-source assignments",
        }
        connection.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                (key, json.dumps(value, ensure_ascii=False))
                for key, value in metadata.items()
            ],
        )
        connection.commit()
        connection.close()
        os.replace(temporary, output / "data.sqlite")
        (output / "manifest.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return metadata
    except BaseException:
        connection.close()
        Path(temporary).unlink(missing_ok=True)
        raise
