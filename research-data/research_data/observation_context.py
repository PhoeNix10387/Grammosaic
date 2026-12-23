"""Project the native CLDF evidence without assigning an observation scope by inference."""

from __future__ import annotations

import re
from pathlib import Path

from .access import open_database

SOURCES = ("grambank", "wals", "dplace")


def citation_strings(raw):
    """Accept a raw CLDF cell or its decoded list, preserving page locators."""
    if raw is None:
        return []
    parts = raw.split(";") if isinstance(raw, str) else raw
    return [part.strip() for part in parts if part and part.strip()]


def work_keys(source, raw):
    if source not in SOURCES or raw is None or "source" not in raw:
        return None
    works = {part.partition("[")[0].strip() for part in citation_strings(raw["source"])}
    return sorted(works - {""})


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
    fields = ("sub_case", "comment", "source_coded_data", "admin_comment", "source_comment")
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
