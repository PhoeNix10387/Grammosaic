"""Discovery views for the existing three agent tools; reads never build data."""

from __future__ import annotations

from contextlib import contextmanager

from .source_catalog import MEASUREMENT_SOURCES
from .source_tools import source_metadata
from .tool_response import ENCODING, continuation, json_safe, next_offset

KINDS = {"measurements", "codes", "documents", "sections", "links"}


def _supported(database):
    if database not in MEASUREMENT_SOURCES:
        raise ValueError("Discovery supports " + ", ".join(MEASUREMENT_SOURCES) + " only")


def _reject(values):
    invalid = [name for name, value in values.items() if value is not None and value is not False]
    if invalid:
        raise ValueError("Unsupported discovery filters: " + ", ".join(invalid))


def validate(query):
    _supported(query["database"])
    if query["database"] != "dplace" and query.get("dataset_id") is not None:
        raise ValueError("Discovery dataset_id is supported only for D-PLACE")
    kind = query.get("discovery_kind")
    if kind not in KINDS:
        raise ValueError("discovery_kind must be measurements, codes, documents, sections or links")
    accepted = {"variable_id"}
    if kind in {"measurements"}:
        accepted |= {"query", "dataset_id"}
    if kind in {"documents", "sections", "links"}:
        accepted |= {"document_id"} if kind in {"sections", "links"} else set()
    _reject(
        {
            name: query.get(name)
            for name in {"variable_id", "document_id", "query", "dataset_id"} - accepted
        }
    )
    _reject(
        {
            name: query.get(name)
            for name in (
                "variable_ids",
                "collection_ids",
                "society_ids",
                "language_ids",
                "node_id",
                "tree_id",
                "source",
                "object_ids",
                "reference_ids",
                "profile_id",
                "side",
                "language_object_ids",
                "society_object_ids",
                "state",
                "table",
                "filters",
                "columns",
                "raw",
                "include_excluded",
            )
        }
    )
    if query.get("representation", "auto") != "auto" or not query.get("include_ancestors", True):
        raise ValueError("representation/include_ancestors do not apply to discovery")


@contextmanager
def open_resource(database, *, root=None, path=None):
    _supported(database)
    from .discovery import DiscoveryReader

    with DiscoveryReader(database, root=root, path=path) as discovery:
        data = discovery.data
        data._discovery_reader = discovery
        try:
            yield data
        finally:
            pending = getattr(data, "_discovery_rows", None)
            if pending is not None and hasattr(pending, "close"):
                pending.close()


def _discovery_metadata(reader):
    return {
        key: value
        for key, value in reader.metadata.items()
        if key in {"version", "database", "source_sha256", "offset_convention"}
        or key == "source_version"
        and isinstance(value, (str, int, float, type(None)))
    }


def _metadata(data):
    return {**source_metadata(data), "discovery": _discovery_metadata(data._discovery_reader)}


def catalog(
    database,
    kind,
    *,
    query=None,
    dataset_id=None,
    variable_id=None,
    document_id=None,
    offset=0,
    limit=20,
    unsupported=None,
    root=None,
    path=None,
):
    _reject(unsupported or {})
    request = dict(
        database=database,
        kind=kind,
        query=query,
        dataset_id=dataset_id,
        variable_id=variable_id,
        document_id=document_id,
        offset=offset,
        limit=limit,
    )
    selection = dict(
        database=database,
        discovery_kind=kind,
        variable_id=variable_id,
        document_id=document_id,
        query=query,
        dataset_id=dataset_id,
    )
    validate(selection)
    with open_resource(database, root=root, path=path) as data:
        reader = data._discovery_reader
        if kind == "measurements":
            records = reader.measurements(query=query, dataset_id=dataset_id)
            if variable_id is not None:
                if not any(row["variable_id"] == variable_id for row in reader.measurements()):
                    raise KeyError(f"Unknown measurement: {variable_id}")
                records = [row for row in records if row["variable_id"] == variable_id]
            fields = {
                "variable_id",
                "measurement_id",
                "source",
                "name",
                "object_kind",
                "unit",
                "source_type",
                "dataset_id",
                "category",
                "type",
                "data_type",
                "source_locator",
            }
            records = [
                {key: value for key, value in row.items() if key in fields} for row in records
            ]
        elif kind == "documents":
            records = reader.documents(variable_id=variable_id)
        else:
            records = reader.sections(variable_id=variable_id, document_id=document_id)
        singular = {"measurements": "measurement", "documents": "document", "sections": "section"}[
            kind
        ]
        id_field = {
            "measurements": "variable_id",
            "documents": "document_id",
            "sections": "section_id",
        }[kind]
        records = [
            {
                **row,
                "read": {
                    "tool": "data_describe",
                    "arguments": {
                        "database": database,
                        "kind": singular,
                        "identifier": row[id_field],
                    },
                },
            }
            for row in records
        ]
        following_offset = next_offset(offset, limit, len(records))
        return json_safe(
            dict(
                ok=True,
                items=records[offset : offset + limit],
                total=len(records),
                next_offset=following_offset,
                query=request,
                source=_metadata(data),
                read_again=continuation("data_catalog", request, following_offset),
            )
        )


def describe(database, kind, identifier, *, root=None, path=None):
    if not identifier:
        raise ValueError("identifier is required for measurement, document or section")
    with open_resource(database, root=root, path=path) as data:
        value = getattr(data._discovery_reader, kind)(identifier)
        return json_safe(dict(ok=True, data=value, source=_metadata(data), encoding=ENCODING))


def _records(reader, query):
    return reader.records(
        query["discovery_kind"],
        **{
            key: query.get(key)
            for key in ("variable_id", "document_id", "query", "dataset_id")
            if query.get(key) is not None
        },
    )


def _record_fields(reader, kind):
    """Read the schema even when a valid search has no matching records."""
    if kind in {"measurements", "codes"}:
        table = "variables" if kind == "measurements" else "codes"
        fields = reader.source._columns(table, None, raw=False)
        fields.extend(["source", "source_locator", "measurement_id"])
        if kind == "measurements":
            fields.append("object_kind")
        return list(dict.fromkeys(fields))
    fields = [r[1] for r in reader.connection.execute("SELECT * FROM pragma_table_info(?)", (kind,))]
    if kind in {"documents", "sections"}:
        fields.append("text")
    return fields


def rows(data, query):
    validate(query)
    reader = data._discovery_reader
    kind = query["discovery_kind"]
    if query.get("mode") == "overview" and kind in {"documents", "sections"}:
        records = iter(
            reader.documents(variable_id=query.get("variable_id"))
            if kind == "documents"
            else reader.sections(
                variable_id=query.get("variable_id"), document_id=query.get("document_id")
            )
        )
    else:
        records = iter(_records(reader, query))
    data._discovery_rows = records
    definitions = [
        {"field": field, "type": "source value; nested objects retain JSON types"}
        for field in _record_fields(reader, kind)
    ]
    return (
        records,
        definitions,
        {
            "count_unit": kind,
            "discovery_kind": kind,
            "missingness": (
            "Absent source metadata remains null; coding order does not imply scientific rank."
        ),
            "discovery": _discovery_metadata(reader),
        },
    )
