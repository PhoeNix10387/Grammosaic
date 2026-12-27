"""Source-specific catalog objects, descriptions and provenance."""

import os
from pathlib import Path

from . import geographic_tools, pairing_tools, reference_tools
from .source_catalog import PUBLIC_SOURCES
from .source_rows import SUPPLEMENTAL, node_columns

ASSOCIATIONS = {
    "language-references": reference_tools,
    "geographic-areas": geographic_tools,
    "language-society": pairing_tools,
}
DATABASES = {*PUBLIC_SOURCES, *ASSOCIATIONS}


def source_metadata(data) -> dict:
    return {
        "database": data.database,
        "database_path": str(data.path),
        "snapshot_commit": data.metadata["source"].get("snapshot_commit"),
        **(
            {"version": data.metadata["source"]["provenance"]["version"]}
            if data.metadata["source"].get("provenance", {}).get("version")
            else {}
        ),
    }


def _grambank_dataset(data):
    return {
        "dataset_id": "grambank",
        "name": "Grambank",
        "language_count": data.connection.execute(
            "SELECT COUNT(*) FROM languages"
        ).fetchone()[0],
        "variable_count": data.connection.execute(
            "SELECT COUNT(*) FROM variables"
        ).fetchone()[0],
        "count_unit": "published language object (including dialect and family records)",
    }


def _wals_dataset(data):
    return {
        "dataset_id": "wals",
        "name": "WALS",
        "language_count": data.connection.execute(
            "SELECT COUNT(*) FROM languages WHERE record_kind='language'"
        ).fetchone()[0],
        "variable_count": data.connection.execute(
            "SELECT COUNT(*) FROM variables"
        ).fetchone()[0],
        "count_unit": "WALS language object; classification nodes excluded",
    }


def _supplemental_dataset(data):
    return {
        "dataset_id": data.database,
        "name": data.database.upper()
        if data.database in {"autotyp", "edge"}
        else "Glottolog",
        "table_counts": {
            name: data.connection.execute(
                'SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"'
            ).fetchone()[0]
            for name in data.metadata["tables"]
        },
        "scope": {
            "autotyp": "Source language register and geographic reference attributes; no measurements",
            "glottolog": "Source classification nodes and directory ancestry; no branch lengths",
            "edge": "Published summary trees with original root paths and branch lengths; not a posterior ensemble",
        }[data.database],
    }


def _supplemental_catalog(data, kind):
    if kind == "datasets":
        return [_supplemental_dataset(data)]
    if kind == "tables":
        return [
            {"table": name, "source_table": data.schema(name).get("source_table")}
            for name in data.metadata["tables"]
        ]
    if kind == "attachments":
        return _attachments(data)
    if data.database == "autotyp":
        if kind == "languages":
            return list(
                data.languages(columns=["language_id", "name", "glottocode", "area"])
            )
        if kind == "areas":
            return data.areas()
    if data.database == "glottolog":
        if kind == "nodes":
            return list(data.nodes(columns=node_columns(data)))
        if kind == "roots":
            return list(
                data.table(
                    "nodes", columns=node_columns(data), filters={"parent_id": None}
                )
            )
    if data.database == "edge":
        if kind == "trees":
            return data.trees()
        if kind in {"taxa", "languages"}:
            return list(data.languages())
    raise ValueError(
        f"{data.database} does not support catalog kind={kind}; use datasets, tables, attachments or source-specific directories"
    )


def _attachments(data):
    items = []
    for name, relative in data.metadata["source"].get("attachments", {}).items():
        resolved = (data.path.parent / relative).resolve()
        kind = "directory" if resolved.is_dir() else "file"
        items.append(
            {
                "attachment_id": name,
                "path": str(resolved),
                "relative_path": relative,
                "kind": kind,
                "read": "List files, then read the desired local file"
                if kind == "directory"
                else "Read this local file as text",
            }
        )
    return items


def catalog_items(data, kind, query, dataset_id, society_collection_id):
    database = data.database
    if database in SUPPLEMENTAL:
        if dataset_id is not None or society_collection_id is not None:
            raise ValueError(f"{database} has no dataset/collection selectors")
        items = _supplemental_catalog(data, kind)
    elif database == "wals":
        if dataset_id is not None or society_collection_id is not None:
            raise ValueError("WALS has no dataset/collection selectors")
        if kind == "variables":
            items = data.variables(query)
        elif kind == "languages":
            items = list(data.languages(columns=["language_id", "name", "glottocode"]))
        elif kind == "chapters":
            items = data.chapters(query)
        elif kind == "topics":
            items = list(data.table("topics"))
        elif kind == "datasets":
            items = [_wals_dataset(data)]
        elif kind == "attachments":
            items = _attachments(data)
        elif kind == "tables":
            items = [
                {"table": name, "source_table": data.schema(name)["source_table"]}
                for name in data.metadata["tables"]
            ]
        else:
            raise ValueError(
                "WALS catalog kind must be datasets, variables, languages, chapters, topics, attachments or tables"
            )
    elif database == "grambank":
        if dataset_id is not None or society_collection_id is not None:
            raise ValueError("Grambank has no dataset/collection selectors")
        if kind == "variables":
            items = data.variables(query)
        elif kind == "languages":
            items = list(
                data.languages(columns=["language_id", "name", "glottocode", "level"])
            )
        elif kind == "datasets":
            items = [_grambank_dataset(data)]
        elif kind == "attachments":
            items = _attachments(data)
        elif kind == "tables":
            items = [
                {"table": name, "source_table": data.schema(name)["source_table"]}
                for name in data.metadata["tables"]
            ]
        else:
            raise ValueError(
                "Grambank kind must be datasets, variables, languages, attachments or tables"
            )
    elif kind == "variables":
        values = data.variables(query, dataset_id, society_collection_id)
        fields = [
            "variable_id",
            "name",
            "dataset_id",
            "source_type",
            "unit",
            "category",
        ]
        items = [{key: row[key] for key in fields if key in row} for row in values]
    elif kind == "datasets":
        if society_collection_id is not None:
            raise ValueError("Use dataset_id to select a dataset catalog entry")
        values = data.datasets()
        if dataset_id is not None:
            values = [r for r in values if r["contribution_id"] == dataset_id]
            if not values:
                raise KeyError(f"Unknown D-PLACE dataset: {dataset_id}")
        fields = ["contribution_id", "name", "society_count", "variable_count"]
        items = [{key: row[key] for key in fields} for row in values]
    elif kind == "societies":
        if dataset_id is not None:
            raise ValueError("Use society_collection_id for the society catalog")
        values = data.societies(
            collection_ids=None
            if society_collection_id is None
            else [society_collection_id],
            columns=["society_id", "name", "society_collection_id", "glottocode"],
        )
        items = list(values)
    elif kind == "attachments":
        if dataset_id is not None or society_collection_id is not None:
            raise ValueError(
                "Attachment catalog has no dataset/collection filter; use data_read"
            )
        items = list(data.table("media"))
    elif kind == "tables":
        if dataset_id is not None or society_collection_id is not None:
            raise ValueError("Table catalog has no dataset/collection filter")
        items = [
            {"table": name, "source_table": data.schema(name)["source_table"]}
            for name in data.metadata["tables"]
        ]
    else:
        raise ValueError(
            "kind must be datasets, variables, societies, attachments or tables"
        )
    return items


def catalog_details(database, kind):
    if kind == "attachments":
        if database == "dplace":
            return {
                "tool": "data_read",
                "database": database,
                "form": "table",
                "table": "media",
                "filter_field": "media_id",
            }
        return {
            "database": database,
            "read": "Read the resolved local file path; for directories list files and read the desired file.",
        }
    object_kind, identifier_field = {
        "variables": ("variable", "variable_id"),
        "datasets": (
            "dataset",
            "contribution_id" if database == "dplace" else "dataset_id",
        ),
        "societies": ("society", "society_id"),
        "languages": ("language", "language_id"),
        "tables": ("table", "table"),
        "chapters": ("chapter", "chapter_id"),
        "topics": ("topic", "topic_id"),
        "areas": ("area", "Area"),
        "nodes": ("node", "glottocode"),
        "roots": ("node", "glottocode"),
        "trees": ("tree", "tree_id"),
        "taxa": ("language", "language_id"),
    }[kind]
    return {
        "tool": "data_describe",
        "database": database,
        "kind": object_kind,
        "identifier_field": identifier_field,
    }


def describe_object(data, kind, identifier):
    database = data.database
    if kind != "source" and not identifier:
        raise ValueError(
            "identifier is required for variable, dataset, society, language or table"
        )
    if database in SUPPLEMENTAL:
        if kind == "source":
            value = {
                **data.metadata["source"],
                "resolved_attachments": _attachments(data),
            }
        elif kind == "table":
            value = data.schema(identifier)
        elif kind == "dataset" and identifier == database:
            value = _supplemental_dataset(data)
        elif kind == "language" and database in {"autotyp", "edge"}:
            value = next(data.languages(language_ids=[identifier]), None)
        elif kind == "area" and database == "autotyp":
            value = next(data.table("areas", filters={"Area": identifier}), None)
        elif kind == "node" and database == "glottolog":
            value = data.node(identifier)
        elif kind == "tree" and database == "edge":
            value = next(data.table("trees", filters={"tree_id": identifier}), None)
        else:
            raise ValueError(
                f"{database} does not support describe kind={kind}; use source/table or its source-specific objects"
            )
        if value is None:
            raise KeyError(f"Unknown {kind}: {identifier}")
    elif kind == "variable":
        value = data.describe(identifier)
    elif kind == "chapter" and database == "wals":
        value = data.chapter(identifier)
    elif kind == "topic" and database == "wals":
        value = next(data.table("topics", filters={"topic_id": identifier}), None)
        if value is None:
            raise KeyError(f"Unknown topic: {identifier}")
    elif kind == "dataset" and database == "wals":
        if identifier != "wals":
            raise KeyError(f"Unknown dataset: {identifier}")
        value = _wals_dataset(data)
    elif kind == "dataset" and database == "grambank":
        if identifier != "grambank":
            raise KeyError(f"Unknown dataset: {identifier}")
        value = _grambank_dataset(data)
    elif kind == "language" and database in {"grambank", "wals"}:
        value = next(data.languages(language_ids=[identifier]), None)
        if value is None:
            raise KeyError(f"Unknown language: {identifier}")
    elif kind in {"dataset", "society"}:
        table, field = (
            ("datasets", "contribution_id")
            if kind == "dataset"
            else ("societies", "society_id")
        )
        value = next(data.table(table, filters={field: identifier}), None)
        if value is None:
            raise KeyError(f"Unknown {kind}: {identifier}")
    elif kind == "table":
        value = data.schema(identifier)
    elif kind == "source":
        value = (
            {**data.metadata["source"], "resolved_attachments": _attachments(data)}
            if database in {"grambank", "wals"}
            else data.metadata["source"]
        )
    else:
        raise ValueError(
            "kind must be variable, dataset, society, language, table or source"
        )
    return value


def resource_source(data) -> dict:
    if data.database in ASSOCIATIONS:
        return ASSOCIATIONS[data.database].source(data)
    return source_metadata(data)


def _source_directories(prepared, source):
    """Protect the locations declared at preparation, including mounted attachments."""
    yield prepared
    for key in ("upstream_path", "upstream"):
        if relative := source.get(key):
            yield prepared / relative
    if metadata := source.get("metadata_path"):
        target = prepared / metadata
        yield target.parent
        yield target.resolve().parent
    # A stand-alone CLDF source may share a README with its host project.
    # A file protects itself, a directory protects its complete subtree.
    for relative in source.get("attachments", {}).values():
        yield prepared / relative


def protected_source_paths(data, *, root, path):
    """Use the actual installation and source manifests, never a host project marker."""
    yield Path(__file__).resolve().parent.parent
    stores = {data.path}
    if path is not None:
        stores.add(Path(path).expanduser().absolute())
    elif configured := root or os.environ.get("RESEARCH_DATA_ROOT"):
        yield Path(configured).expanduser()
    association = data.database in ASSOCIATIONS
    family = "associations" if association else "databases"
    installations = set()
    for store in stores:
        yield store.parent
        if store.parts[-4:] == (family, data.database, "prepared", "data.sqlite"):
            installations.add(store.parents[3])
    yield from installations
    if not association:
        yield from _source_directories(data.path.parent, data.metadata["source"])
        return

    # A copied association can point to another installation at build time.
    if recorded := data.metadata.get("root"):
        yield Path(recorded)
    for name, item in data.metadata["inputs"].items():
        copies = {Path(item["path"])}
        for installation in installations:
            copies.add(installation / "databases" / name / "prepared" / "data.sqlite")
        for store in copies:
            for parent in {store.parent, store.resolve().parent}:
                yield from _source_directories(parent, item["source"])


def row_summary(data, query):
    database, form, raw = data.database, query["form"], query["raw"]
    if form == "wide":
        count_unit = {
            "wals": "WALS language object; classification nodes excluded",
            "grambank": "published language object (including dialect and family records)",
        }.get(database, "society")
    else:
        count_unit = "observation" if form == "long" else "table_row"
    missingness = (
        (
            "Nulls denote absent optional association metadata or no branch "
            "for group/independent references, not missing measurements"
        )
        if database == "language-references"
        else ("Source nulls are not decoded in raw table reads")
        if raw
        else (
            "JSON null counts; source_missing identifies source-declared nulls when selected; use coverage to distinguish unknown and unrecorded objects"
        )
        if database in {"grambank", "wals"}
        else (
            "JSON null counts; source_missing and number_error distinguish causes when selected"
        )
    )
    return {"count_unit": count_unit, "raw_cells": raw, "missingness": missingness}
