"""Export original prepared public tables without choosing an analytical sample."""

import json
from pathlib import Path

from research_data.source_catalog import PUBLIC_SOURCES, PublicSource, source_directory

from grammosaic.data.samples.preparation import _identity, _key
from grammosaic.data.samples.readable_utils import object_key
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.frozen import encoded
from grammosaic.data.sources.read_assets import PRIMARY, ReadAssets
from grammosaic.data.variables.structured import _column

# Top-level fields for the prepared non-CSVW formats that have no field metadata.
_FIELDS = {
    ("glottolog", "languoids"): ("ID", "ancestors", "sections"),
    ("edge", "taxa"): ("ID", "label"),
    ("autotyp", "metadata"): ("ID", "metadata"),
    ("autotyp", "variable_overview"): (
        "data",
        "dataset",
        "dataset_kind",
        "kind",
        "modules",
        "n_languages_covered",
        "variable",
        "variant_of",
    ),
}


def _object_domain(source, schemas):
    if source in PRIMARY:
        tables = [
            name
            for name, schema in schemas.items()
            if str(schema.get("dc:conformsTo")).endswith("#LanguageTable")
        ]
        if len(tables) != 1:
            raise ValueError(f"Expected one original object table for {source}")
        table = tables[0]
        return table, _column(schemas[table], "id")["name"]
    if source == "glottolog" and "languoids" in schemas:
        return "languoids", "ID"
    if source == "autotyp" and "Register" in schemas:
        return "Register", "LID"
    return None


def _object_reference(source, table, schema, columns, domain):
    if domain is None:
        return None
    object_table, identity_column = domain
    if table == object_table or (source == "autotyp" and identity_column in columns):
        return {"table": object_table, "column": identity_column}
    if source not in PRIMARY:
        return None
    references = [
        reference["columnReference"][0]
        for reference in schema.get("tableSchema", {}).get("foreignKeys", [])
        if reference.get("reference", {}).get("resource") == object_table
        and reference["reference"].get("columnReference") == [identity_column]
        and len(reference.get("columnReference", [])) == 1
    ]
    language = _column(schema, "languageReference", required=False)
    if language and language["name"] in references:
        return {"table": object_table, "column": language["name"]}
    if len(references) == 1:
        return {"table": object_table, "column": references[0]}
    return None


def _table_info(db, source, table, schema, counts, domain):
    columns = [column["name"] for column in schema.get("tableSchema", {}).get("columns", [])]
    if not columns:
        columns = list(_FIELDS.get((source, table), ()))
    if not columns and source == "autotyp":
        columns = list((schema.get("metadata") or {}).get("fields", {}))
    if not columns:
        columns = [
            key
            for (key,) in db.execute(
                "SELECT DISTINCT cell.key FROM records r, json_each(r.payload) cell "
                "WHERE r.table_name=? ORDER BY cell.key",
                (table,),
            )
        ]
    count = counts.get(table)
    if count is None:
        (count,) = db.execute(
            "SELECT count(*) FROM records WHERE table_name=?", (table,)
        ).fetchone()
    return {
        "table": table,
        "columns": columns,
        "schema": schema,
        "row_count": count,
        "object_reference": _object_reference(source, table, schema, columns, domain),
    }


def source_schema(foundation, source, table=None):
    """Describe the exact fields exported by a raw source_table mount, without scanning rows."""
    if source is None:
        if table is not None:
            raise ValueError("Select a source for the requested table")
        return {"sources": source_directory()}
    with foundation.open(source) as reader:
        names = reader.metadata["tables"]
        entries = []
        for name in [table] if table else names:
            schema = reader.schema(name)
            pk = schema.get("primary_key")
            columns = schema["columns"]
            entry = {
                "table": name,
                "source_table": schema.get("source_table"),
                "columns": [*columns, "_source_row"],
                "record_id_column": pk if isinstance(pk, str) else "_source_row",
            }
            if table:
                entry["field_definitions"] = columns
            entries.append(entry)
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
    assets: ReadAssets,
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

    from grammosaic.data.sources.foundation import FoundationData

    conditions = {}
    for field, values in filters or ():
        matches = set(values)
        conditions[field] = conditions[field] & matches if field in conditions else matches
    if isinstance(assets, FoundationData):
        return _foundation_source_table(assets, source, table, columns, record_ids, conditions)

    report = assets.metadata("reports").get(source)
    if report is None:
        raise KeyError(f"Public source is absent from the retained assets: {source}")
    root = Path(assets.manifest["data_root"])
    database = SourceDatabase(root / "databases/prepared" / source)
    sha256 = assets.dependency_digest(database.path)
    if report["database"] != source or database.description() != report:
        raise ValueError(f"Public source differs from the retained preparation: {source}")
    source_identity = _identity(report)
    schemas = database.tables()
    domain = _object_domain(source, schemas)
    counts = report.get("tables", {})
    common = {
        "source": source,
        "source_identity": source_identity.model_dump(mode="json"),
        "source_database_sha256": sha256,
        "read_assets_id": assets.id,
    }

    with database.connect() as db:
        if table is None:
            result = {
                **common,
                "tables": [
                    _table_info(db, source, name, schema, counts, domain)
                    for name, schema in schemas.items()
                ],
            }
        else:
            if table not in schemas:
                raise KeyError(f"Unknown public source table: {source}:{table}")
            info = _table_info(db, source, table, schemas[table], counts, domain)
            result = _read_rows(db, common, info, source_identity, columns, record_ids, conditions)
    assets.check()
    return result


def _read_rows(db, common, info, source_identity, columns, record_ids, conditions):
    table = info["table"]
    source = common["source"]
    unknown = (set(columns or []) | set(conditions)) - set(info["columns"])
    if unknown:
        raise KeyError(f"Unknown fields for {source}:{table}: {sorted(unknown)}. Available: {', '.join(info['columns'])}")
    if record_ids is None:
        records = db.execute(
            "SELECT ordinal,source_id,payload FROM records WHERE table_name=? ORDER BY ordinal",
            (table,),
        )
    else:
        records = db.execute(
            "SELECT ordinal,source_id,payload FROM records INDEXED BY records_source "
            "WHERE table_name=? AND source_id IN (SELECT value FROM json_each(?)) ORDER BY ordinal",
            (table, encoded(record_ids)),
        )
    rows = []
    reference = info["object_reference"]
    keys = {}
    for ordinal, source_id, payload in records:
        record = json.loads(payload)
        if any(str(record.get(field, "")) not in values for field, values in conditions.items()):
            continue
        native = record.get(reference["column"]) if reference else None
        native_id = _key(native) if isinstance(native, (str, int)) else None
        if native_id is not None:
            keys[native_id] = None
        rows.append(
            {
                "ordinal": ordinal,
                "source_id": source_id,
                "object_key": native_id,
                "values": (
                    record
                    if columns is None
                    else {column: record[column] for column in columns if column in record}
                ),
            }
        )
    if keys:
        object_table = reference["table"]
        known_ids = (
            list(keys)
            if object_table == table
            else [
                source_id
                for (source_id,) in db.execute(
                    "SELECT DISTINCT source_id FROM records INDEXED BY records_source "
                    "WHERE table_name=? AND source_id IN (SELECT value FROM json_each(?))",
                    (object_table, encoded(list(keys))),
                )
            ]
        )
        for native_id in known_ids:
            keys[native_id] = object_key(source, source_identity, object_table, native_id)
        for row in rows:
            row["object_key"] = keys.get(row["object_key"])
    if record_ids is not None and not conditions:
        unknown = set(record_ids) - {row["source_id"] for row in rows}
        if unknown:
            raise KeyError(f"Unknown record IDs for {source}:{table}: {sorted(unknown)}")
    return {
        **common,
        **info,
        "columns": info["columns"] if columns is None else columns,
        "row_count": len(rows),
        "rows": rows,
    }


def _foundation_source_table(foundation, source, table, columns, record_ids, conditions):
    """Expose native 0.2 schemas and exact raw cells without legacy catalog metadata.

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
            return {**common, "tables": [info(name) for name in reader.metadata["tables"]]}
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
