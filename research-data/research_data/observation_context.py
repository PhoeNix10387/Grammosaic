"""Project the native CLDF evidence without assigning an observation scope by inference."""

from __future__ import annotations

import re
from pathlib import Path

from .access import open_database
from .citations import citation_strings, cited_works
from .selection import source_row_number

SOURCES = ("grambank", "wals", "dplace")


def work_keys(source, raw):
    if source not in SOURCES or raw is None or "source" not in raw:
        return None
    return cited_works(raw["source"])


def observation_context(source, raw):
    """Absent fields, present empty fields and populated fields remain distinguishable."""
    if source not in SOURCES or raw is None:
        return {}
    result = {}
    if (works := work_keys(source, raw)) is not None:
        result["source_works"] = works
        if works:
            result["source_citations"] = citation_strings(raw["source"])
    if source == "dplace" and "year" in raw:
        value = raw["year"]
        literal = str(value).strip() if value is not None else ""
        result["observation_time"] = {
            "source": source,
            "field": "year",
            "meaning": "year_attached_to_value",
            "raw": value,
            "year": int(literal) if re.fullmatch(r"-?[0-9]{1,4}", literal) else None,
        }
    fields = (
        "sub_case",
        "comment",
        "source_coded_data",
        "admin_comment",
        "source_comment",
    )
    if notes := {key: raw[key] for key in fields if raw.get(key) not in (None, "")}:
        result["source_notes"] = notes
    return result


def society_context(record):
    if record is None:
        return {"status": "source_unavailable"}
    fields = (
        "society_id",
        "society_collection_id",
        "xd_id",
        "name_and_id_in_source",
        "comment",
        "glottocode_comment",
        "main_focal_year",
        "region",
    )
    return {"status": "retrieved", **{k: record[k] for k in fields if k in record}}


def snapshot_bibliography(root, source, version):
    """Return only the local bibliography declared by a matching installed CLDF version."""
    if source not in SOURCES or not version:
        return None
    folder = Path(root) / "databases" / source
    database = folder / "prepared" / "data.sqlite"
    if not database.is_file():
        return None
    with open_database(source, path=database) as reader:
        info = reader.metadata["source"]
    if info.get("snapshot_commit") != version:
        return None
    metadata = info.get("metadata_path")
    bibliography = info.get("metadata", {}).get("dc:source")
    if not metadata or bibliography != "sources.bib":
        return None
    path = (database.parent / metadata).with_name(bibliography).resolve()
    if not path.is_relative_to((folder / "original").resolve()) or not path.is_file():
        return None
    return path


def snapshot_observation(root, source, version, observation_id, *, ordinal=None):
    """Read one CLDF observation and its direct references in the saved edition.

    A locator in a source cell is the editor's citation, not evidence that
    the primary text was consulted. Keep it separate from chapter metadata.
    """
    if (
        source not in SOURCES
        or not version
        or not isinstance(observation_id, str)
        or not observation_id
    ):
        return None
    database = Path(root) / "databases" / source / "prepared" / "data.sqlite"
    if not database.is_file():
        return None
    with open_database(source, path=database) as reader:
        if reader.metadata["source"].get("snapshot_commit") != version:
            return None

        def record(table, columns=None, **filters):
            return next(reader.table(table, columns, filters, raw=True), None)

        filters = {"observation_id": observation_id}
        if ordinal is not None:
            filters["_source_row"] = source_row_number(ordinal)
        entry = next(reader.table_records("observations", filters), None)
        if entry is None:
            return None
        raw, decoded = entry
        variable = record("variables", variable_id=raw["variable_id"])
        result = dict(
            observation=raw,
            variable=variable,
            code=record("codes", code_id=raw["code_id"], variable_id=raw["variable_id"])
            if raw["code_id"]
            else None,
            **observation_context(source, raw),
        )
        if source == "dplace":
            result["society"] = record("societies", society_id=raw["society_id"])
            result["dataset"] = (
                record(
                    "datasets",
                    [
                        "contribution_id",
                        "name",
                        "contributor",
                        "citation",
                        "doi",
                        "_source_row",
                    ],
                    contribution_id=variable["dataset_id"],
                )
                if variable
                else None
            )
            return result

        result["language"] = record("languages", language_id=raw["language_id"])
        if source == "wals":
            result["chapter"] = (
                record(
                    "chapters",
                    ["chapter_id", "name", "contributor", "citation", "_source_row"],
                    chapter_id=variable["chapter_id"],
                )
                if variable
                else None
            )
            result["examples"] = [
                record("examples", example_id=key)
                for key in decoded["example_ids"] or []
            ]
        else:
            result["coders"] = [
                record(
                    "contributors",
                    ["contributor_id", "name", "_source_row"],
                    contributor_id=key,
                )
                for key in decoded["coders"] or []
            ]
        return result
