"""Small source-identity and scalar table helpers for readable preparations."""

import hashlib
import json

from grammosaic.data.samples.readable_types import ReadableColumn, ReadableTable


def key(*parts) -> str:
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def object_key(source, identity, table, native_id):
    if native_id is None:
        return None
    return key(source, identity.model_dump(mode="json"), table, native_id)


def table(specification, rows):
    """Declare all columns, fill absent optional cells and reject undeclared cells."""
    columns = []
    for item in specification:
        if isinstance(item, str):
            columns.append(ReadableColumn(name=item, datatype="string"))
        else:
            name, datatype, *tag = item
            columns.append(
                ReadableColumn(name=name, datatype=datatype, type_column=tag[0] if tag else None)
            )
    names = [column.name for column in columns]
    if len(names) != len(set(names)):
        raise ValueError("Readable column names must be unique")
    normalized = []
    for row in rows:
        if set(row) - set(names):
            raise ValueError(f"Undeclared readable fields: {set(row) - set(names)}")
        normalized.append({name: row.get(name) for name in names})
    return ReadableTable(columns=columns, rows=normalized)


def name(record):
    return next(
        (record[field] for field in ("Name", "name", "Society", "society") if record.get(field)),
        None,
    )
