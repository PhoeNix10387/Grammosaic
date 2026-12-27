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
    declared = metadata.get("format")
    for name, spec in pinned_sources().items():
        if archive != spec["archive_sha256"] and not (commit and commit == spec.get("commit")):
            continue
        matches_revision = (
            commit == spec["commit"] if "commit" in spec
            else provenance.get("version") == spec["version"]
        )
        if archive != spec["archive_sha256"] or not matches_revision:
            raise ValueError(f"Prepared {name} archive and revision do not match the source lock")
        if "format" in metadata and declared != SOURCE_FORMATS[name]:
            raise ValueError(f"Prepared format {declared!r} conflicts with the {name} archive")
        return SOURCE_FORMATS[name]
    if declared not in SOURCE_FORMATS.values():
        raise ValueError(f"Unidentified prepared source or unsupported format {declared!r}")
    return declared


def record_kind_metadata(schema: dict) -> dict:
    """Describe mixed row populations without promoting derived fields to source cells."""
    kind = schema.get("derived_columns", {}).get("record_kind")
    if not kind:
        return {}
    return {"record_kind": {"column": "record_kind", "derived_from": kind["description"]}}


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
