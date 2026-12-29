"""Identity and capabilities of the prepared public source readers."""

import json
from functools import cache
from pathlib import Path
from typing import Literal, get_args

MeasurementSource = Literal["grambank", "wals", "dplace"]
ObjectSource = Literal[MeasurementSource, "autotyp"]
PublicSource = Literal[MeasurementSource, "glottolog", "autotyp", "edge"]

MEASUREMENT_SOURCES = get_args(MeasurementSource)
# Association readers expose source objects in this established sequence.
OBJECT_SOURCES = tuple(
    sorted(get_args(ObjectSource), key=lambda name: (name not in MEASUREMENT_SOURCES, name))
)
PUBLIC_SOURCES = get_args(PublicSource)

SOURCE_FORMATS = {
    "autotyp": "autotyp-register-prepared-v1",
    "dplace": "dplace-prepared-v2",
    "edge": "edge-summary-prepared-v1",
    "glottolog": "glottolog-prepared-v1",
    "grambank": "grambank-prepared-v2",
    "wals": "wals-prepared-v2",
}


@cache
def pinned_sources():
    return json.loads(
        (Path(__file__).parent / "preprocessing/public_sources.json").read_text(encoding="utf-8")
    )


def source_format(metadata):
    """Identify the store from its own format and pinned archive, never the requested name."""
    source = metadata.get("source")
    if (
        "tables" not in metadata
        or not isinstance(source, dict)
        or not isinstance(source.get("provenance", {}), dict)
    ):
        raise ValueError("Expected prepared source metadata")
    provenance = source.get("provenance", {})
    archive = provenance.get("archive_sha256")
    commit = source.get("snapshot_commit", provenance.get("commit"))
    if provenance.get("commit", commit) != commit:
        raise ValueError("Conflicting prepared source revisions")
    if "format" not in metadata:
        raise ValueError("Missing prepared source format")
    declared = metadata["format"]
    if declared not in SOURCE_FORMATS.values():
        raise ValueError(f"Unsupported prepared source format {declared!r}")
    for name, spec in pinned_sources().items():
        if archive != spec["archive_sha256"] and not (commit and commit == spec.get("commit")):
            continue
        matches_revision = (
            commit == spec["commit"] if "commit" in spec
            else provenance.get("version") == spec["version"]
        )
        if archive != spec["archive_sha256"] or not matches_revision:
            raise ValueError(f"Prepared {name} archive and revision do not match the source lock")
        if declared != SOURCE_FORMATS[name]:
            raise ValueError(f"Prepared format {declared!r} conflicts with the {name} archive")
        break
    return declared


_TABLE_POPULATIONS = {
    ("dplace", "societies"): (
        "One society_id per row. Multiple societies can share a glottocode."
    ),
    ("dplace", "observations"): (
        "One observation_id per row. Multiple observations can share a (society_id, variable_id) pair."
    ),
    ("glottolog", "nodes"): (
        "One glottocode per node. Check level (family, language or dialect). "
        "Empty parent_id marks a root, which can be a language."
    ),
    ("edge", "nodes"): (
        "One node per (tree_id, node_id). parent_id refers to the same tree. "
        "Use leaves to identify language tips."
    ),
}


def table_row_metadata(source: str, table: str, schema: dict) -> dict:
    """Explain source row identities independently of selected columns and filters."""
    if (source, table) == ("wals", "languages"):
        kind = schema["derived_columns"]["record_kind"]
        record_kind = {
            "column": "record_kind",
            "derived_from": kind["description"],
            "language_rows": (
                "Select record_kind=language for language entries. Other rows are classification nodes. "
                "Distinct WALS language_id values may share a glottocode."
            ),
        }
        if "parent_id" in schema["columns"]:
            record_kind["parent_id"] = (
                "Source parent_id links to the parent classification. Languages can have parents. "
                "Empty parent_id selects roots."
            )
        return {"record_kind": record_kind}
    if (source, table) == ("grambank", "languages"):
        note = "One published language_id per row. Check level (language, dialect or family)."
        if "language_level_id" in schema["columns"]:
            note += " Several records can share a language_level_id."
        return {"population": note}
    population = _TABLE_POPULATIONS.get((source, table))
    return {"population": population} if population else {}


def source_directory():
    """Raw source tables, measurement definitions/search and cross-source object lookup."""
    return [
        {
            "source": source,
            "raw_tables": True,
            "measurement_discovery": source in MEASUREMENT_SOURCES,
            "object_lookup": source in OBJECT_SOURCES,
        }
        for source in PUBLIC_SOURCES
    ]
