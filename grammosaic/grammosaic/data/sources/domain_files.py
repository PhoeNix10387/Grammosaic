"""Read the installed release through the public research-data table interface."""

import re
from collections import Counter

from research_data.selection import column_names, source_row_number
from research_data.source_catalog import (
    PUBLIC_SOURCES,
    PublicSource,
    source_directory,
    table_row_metadata,
)

from grammosaic.data.sources.foundation import FoundationData
from grammosaic.errors import InvalidInputError


def _installed_table(names, source, requested):
    """Resolve an installed identifier, never a source path or a guessed synonym."""
    if requested in names:
        return requested
    matches = [name for name in names if name.casefold() == requested.casefold()]
    if len(matches) == 1:
        return matches[0]
    reason = "Ambiguous table" if matches else "Unknown table"
    raise InvalidInputError(
        f"{reason} {requested!r} in {source}. Choose an installed name: {', '.join(names)}"
    )


def _raw_layout(source, name, schema):
    """The directory, a named table and its mount share one raw-row contract."""
    pk = schema.get("primary_key")
    entry = {
        "table": name,
        "columns": [*schema["columns"], "_source_row"],
        "record_id_column": pk if isinstance(pk, str) else "_source_row",
        **table_row_metadata(source, name, schema),
    }
    if kind := entry.get("record_kind"):
        kind["path"] = "rows[].record_kind"
        kind["filter"] = kind["column"]
    return entry


def source_schema(foundation, source, table=None):
    """Describe the exact fields exported by a raw source_table mount, without scanning rows."""
    if source is None:
        if table is not None:
            raise InvalidInputError(
                "Select a source for the requested table. Omit both to list sources."
            )
        return {"sources": source_directory()}
    foundation.check()
    with foundation.open(source) as reader:
        names = reader.metadata["tables"]
        entries = []
        selected = [_installed_table(names, source, table)] if table is not None else names
        for name in selected:
            schema = reader.schema(name)
            entry = _raw_layout(source, name, schema)
            entry["source_table"] = schema.get("source_table")
            if table is not None:
                entry["field_definitions"] = schema["columns"]
            entries.append(entry)
    foundation.check()
    return {
        "source": source,
        "tables": entries,
        "export": {
            "file_kind": "source_table",
            "format": "json",
            "rows": "rows[].values",
            "row_identity": "rows[].source_id and the original one-based rows[].ordinal",
            "selection": (
                "filters use column and values. Exact values within a field are alternatives. "
                "All field conditions must hold. In source_table mounts, use positive decimal "
                "strings without leading zeros for _source_row filters and ordinal record IDs."
            ),
        },
    }


def _ordinal(value: str | int) -> int:
    """Mount selectors carry strings. Internal source locations already carry integers."""
    if isinstance(value, str):
        if not re.fullmatch("[1-9][0-9]{0,18}", value):
            raise ValueError("_source_row requires a positive integer without leading zeros")
        value = int(value)
    return source_row_number(value)


def read_source_table(
    assets: FoundationData,
    source: PublicSource,
    *,
    table: str | None = None,
    columns: list[str] | None = None,
    record_ids: list[str] | None = None,
    filters: list[tuple[str, list[str] | list[int]]] | None = None,
) -> dict:
    """Return the verified source schema directory or one original table projection.

    Record IDs are the prepared store's exact lookup IDs. Multiple source rows can
    share an ID, and the ordinal is always the original table's one-based ordinal.
    """
    if source not in PUBLIC_SOURCES:
        raise KeyError(f"Unknown public source: {source!r}")
    if table is None and (columns is not None or record_ids is not None or filters):
        raise ValueError("Source field or record selection requires a table")
    if columns is not None:
        columns = column_names(columns)
    if record_ids is not None and (
        not isinstance(record_ids, list)
        or any(not isinstance(item, str) or not item for item in record_ids)
        or len(record_ids) != len(set(record_ids))
    ):
        raise ValueError("Source record IDs must be unique nonempty strings")

    assets.check()
    conditions = {}
    for field, values in filters or ():
        matches = {_ordinal(v) for v in values} if field == "_source_row" else set(values)
        conditions[field] = conditions[field] & matches if field in conditions else matches
    return _foundation_source_table(assets, source, table, columns, record_ids, conditions)


def _foundation_source_table(foundation, source, table, columns, record_ids, conditions):
    """Expose installed schemas and exact raw cells.

    Record selectors use a declared scalar primary key, otherwise the exact
    one-based `_source_row` string. Rows retain that ordinal even under projection.
    """
    with foundation.open(source) as reader:
        common = {
            "source": source,
            "source_identity": reader.metadata["source"],
            "read_assets_id": foundation.id,
            "foundation": foundation.connections.provenance(),
            "metadata": reader.metadata,
        }

        def info(name):
            schema = reader.schema(name)
            return {**_raw_layout(source, name, schema), "schema": schema}

        if table is None:
            directory = {**common, "tables": [info(name) for name in reader.metadata["tables"]]}
            foundation.check()
            return directory
        table = _installed_table(reader.metadata["tables"], source, table)
        details = info(table)
        available = details["columns"]
        kind = details.get("record_kind")
        selectors = [kind["column"]] if kind else []
        unknown = set(columns or []).difference(available)
        unknown.update(set(conditions).difference(available, selectors))
        if unknown:
            note = (
                " record_kind is a derived row selector and is always exported separately "
                "at rows[].record_kind, outside native columns."
                if kind else ""
            )
            raise KeyError(
                f"Unknown raw fields for {source}:{table}: {sorted(unknown)}. "
                f"Available: {', '.join(available)}.{note}"
            )
        identity = details["record_id_column"]
        selected = available if columns is None else columns
        # Always read identity and ordinal for stable provenance under projection.
        read_columns = list(dict.fromkeys([*selected, identity, "_source_row", *selectors]))
        where = {field: sorted(values) for field, values in conditions.items()}
        if record_ids is not None:
            keys = record_ids
            if identity == "_source_row":
                try:
                    keys = [_ordinal(key) for key in record_ids]
                except ValueError as error:
                    raise KeyError(f"Unknown record IDs for {source}:{table}: {error}") from error
            where[identity] = [
                key for key in keys if identity not in conditions or key in conditions[identity]
            ]
        records = reader.table(
            table,
            columns=read_columns,
            filters=where,
            raw=True,
        )
        rows = []
        counts = Counter()
        for record in records:
            row = {
                "ordinal": record["_source_row"],
                "source_id": str(record[identity]),
                "values": {key: record[key] for key in selected},
            }
            if kind:
                row["record_kind"] = record[kind["column"]]
                counts[row["record_kind"]] += 1
            rows.append(row)
        if kind:
            kind["counts"] = dict(counts)
        if record_ids is not None:
            missing = set(record_ids) - {row["source_id"] for row in rows}
            if missing and conditions:
                # A known record may be outside the requested filter. Verify only
                # the unresolved IDs against the original table, without the filter.
                unresolved = [key for key in keys if str(key) in missing]
                originals = reader.table(table, [identity], {identity: unresolved}, raw=True)
                missing.difference_update(str(row[identity]) for row in originals)
            if missing:
                raise KeyError(f"Unknown record IDs for {source}:{table}: {sorted(missing)}")
        result = {**common, **details, "columns": selected, "row_count": len(rows), "rows": rows}
    foundation.check()
    return result
