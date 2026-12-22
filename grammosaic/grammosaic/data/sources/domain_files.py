"""Read the installed release through the public research-data table interface."""

from research_data.source_catalog import PUBLIC_SOURCES, PublicSource, source_directory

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
            pk = schema.get("primary_key")
            columns = schema["columns"]
            entry = {
                "table": name,
                "source_table": schema.get("source_table"),
                "columns": [*columns, "_source_row"],
                "record_id_column": pk if isinstance(pk, str) else "_source_row",
            }
            if table is not None:
                entry["field_definitions"] = columns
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
            "selection": "filters use column and values. Exact values within a field are alternatives; all field conditions must hold.",
        },
    }


def read_source_table(
    assets: FoundationData,
    source: PublicSource,
    *,
    table: str | None = None,
    columns: list[str] | None = None,
    record_ids: list[str] | None = None,
    filters: list[tuple[str, list[str]]] | None = None,
) -> dict:
    """Return the verified source schema directory or one original table projection.

    Record IDs are the prepared store's exact lookup IDs. Multiple source rows can
    share an ID, and the ordinal is always the original table's one-based ordinal.
    """
    if source not in PUBLIC_SOURCES:
        raise KeyError(f"Unknown public source: {source!r}")
    if table is None and (columns is not None or record_ids is not None or filters):
        raise ValueError("Source field or record selection requires a table")
    for selection in (columns, record_ids):
        if selection is not None and (
            not isinstance(selection, list)
            or any(not isinstance(item, str) or not item for item in selection)
            or len(selection) != len(set(selection))
        ):
            raise ValueError("Source fields and record IDs must be unique nonempty strings")

    assets.check()
    conditions = {}
    for field, values in filters or ():
        matches = set(values)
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
            return {
                "table": name,
                "schema": schema,
                "columns": [*schema["columns"], "_source_row"],
                "record_id_column": schema.get("primary_key")
                if isinstance(schema.get("primary_key"), str)
                else "_source_row",
            }

        if table is None:
            directory = {**common, "tables": [info(name) for name in reader.metadata["tables"]]}
            foundation.check()
            return directory
        table = _installed_table(reader.metadata["tables"], source, table)
        details = info(table)
        available = details["columns"]
        unknown = (set(columns or []) | set(conditions)) - set(available)
        if unknown:
            raise KeyError(f"Unknown raw fields for {source}:{table}: {sorted(unknown)}. Available: {', '.join(available)}")
        identity = details["record_id_column"]
        selected = available if columns is None else columns
        # Always read identity and ordinal for stable provenance under projection.
        read_columns = list(dict.fromkeys([*selected, identity, "_source_row"]))
        where = {field: sorted(values) for field, values in conditions.items()}
        if record_ids is not None:
            where[identity] = [key for key in record_ids if identity not in conditions or key in conditions[identity]]
        records = reader.table(
            table,
            columns=read_columns,
            filters=where,
            raw=True,
        )
        rows = []
        for record in records:
            rows.append(
                {
                    "ordinal": record["_source_row"],
                    "source_id": str(record[identity]),
                    "values": {key: record[key] for key in selected},
                }
            )
        if record_ids is not None and not conditions:
            missing = set(record_ids) - {row["source_id"] for row in rows}
            if missing:
                raise KeyError(f"Unknown record IDs for {source}:{table}: {sorted(missing)}")
        result = {**common, **details, "columns": selected, "row_count": len(rows), "rows": rows}
    foundation.check()
    return result
