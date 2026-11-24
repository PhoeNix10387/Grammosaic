"""Source-local identity, field and selected-record helpers for the current wide producer."""

import json
from pathlib import Path

from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.variables.structured import _column


def _key(value) -> str | None:
    return None if value is None or value == "" else str(value)


def _identity(report: dict) -> SourceIdentity:
    provenance = report.get("provenance", {})
    return SourceIdentity(
        snapshot=Path(report["source"]).name,
        version=provenance.get("commit") or provenance.get("version"),
        archive_sha256=provenance.get("archive_sha256"),
    )


def _at_path(record: dict, path: list[str]):
    value = record
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return False, None
        value = value[key]
    return True, value


def _object_facts(schema: dict, record: dict | None) -> tuple[dict, dict]:
    if record is None:
        return {}, {}

    def field(term: str, fallback: str):
        column = _column(schema, term, required=False)
        return record.get(column["name"] if column else fallback)

    geography = {
        "latitude": field("latitude", "Latitude"),
        "longitude": field("longitude", "Longitude"),
        "region": record.get("region") or field("macroarea", "Macroarea"),
    }
    genealogy = {
        key: value
        for key, value in record.items()
        if key
        in {
            "Family",
            "Family_name",
            "Family_level_ID",
            "Genus",
            "Subfamily",
            "lineage",
        }
    }
    family = record.get("Family_name") or record.get("Family")
    if family:
        genealogy["family"] = family
    return geography, genealogy


def _selected_rows(db, table: str, descriptions: list):
    selectors = [description.reading.selector for description in descriptions]
    arguments = [table]
    where = "table_name=?"
    if all(selector for selector in selectors):
        fields = {field for selector in selectors for field in selector}
        if len(fields) == 1:
            field = next(iter(fields))
            values = list(dict.fromkeys(selector[field] for selector in selectors))
            where += " AND json_extract(payload, ?) IN (" + ",".join("?" for _ in values) + ")"
            arguments.extend(["$." + json.dumps(field), *values])
        else:
            clauses = []
            for selector in selectors:
                terms = []
                for field, value in selector.items():
                    terms.append("json_extract(payload, ?)=?")
                    arguments.extend(["$." + json.dumps(field), value])
                clauses.append("(" + " AND ".join(terms) + ")")
            where += " AND (" + " OR ".join(clauses) + ")"
    for ordinal, source_id, payload in db.execute(
        "SELECT ordinal,source_id,payload FROM records WHERE " + where + " ORDER BY ordinal",
        arguments,
    ):
        yield ordinal, source_id, json.loads(payload)
