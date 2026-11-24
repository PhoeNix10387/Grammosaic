"""Source-declared missingness and coverage for published language objects."""

from __future__ import annotations

import json
import sqlite3

DERIVED_COLUMNS = {
    "source_missing": {
        "name": "source_missing",
        "datatype": "integer",
        "description": "Whether Value matches its effective source null declaration (1 or 0).",
    }
}
COVERAGE_COLUMNS = {
    "variable_id": "string",
    "object_count": "integer",
    "observation_count": "integer",
    "recorded_object_count": "integer",
    "nonmissing_object_count": "integer",
    "missing_only_object_count": "integer",
    "unrecorded_object_count": "integer",
    "repeated_object_count": "integer",
    "source_missing_observation_count": "integer",
}


def coverage_rows(
    connection: sqlite3.Connection,
    variable_ids: list[str] | None = None,
    language_ids: list[str] | None = None,
    *,
    language_only: bool = False,
) -> list[dict]:
    """Count source objects and rows, retaining variables without observations.

    IDs must be validated by the caller. None selects the full source scope;
    an empty list selects no variables or no objects, respectively.
    """
    variable_filter = (
        ""
        if variable_ids is None
        else ("WHERE variable_id IN (SELECT value FROM json_each(:variables))")
    )
    language_filter = (
        ""
        if language_ids is None
        else ("WHERE language_id IN (SELECT value FROM json_each(:languages))")
    )
    if language_only:
        language_filter = "WHERE record_kind='language'" + (
            " AND language_id IN (SELECT value FROM json_each(:languages))"
            if language_ids is not None
            else ""
        )
    cursor = connection.execute(
        f"""
        WITH selected_variables AS (
            SELECT variable_id FROM variables {variable_filter}
        ), selected_objects AS (
            SELECT language_id FROM languages {language_filter}
        ), size AS (
            SELECT COUNT(*) AS total FROM selected_objects
        ), cells AS (
            SELECT o.variable_id, o.language_id, COUNT(*) AS rows,
                   MAX(o.source_missing=0) AS nonmissing,
                   SUM(o.source_missing) AS missing
            FROM observations o
            JOIN selected_variables v USING(variable_id)
            JOIN selected_objects l USING(language_id)
            GROUP BY o.variable_id, o.language_id
        ), coverage AS (
            SELECT variable_id, SUM(rows) AS observations, COUNT(*) AS recorded,
                   SUM(nonmissing) AS nonmissing, SUM(rows>1) AS repeated,
                   SUM(missing) AS missing
            FROM cells GROUP BY variable_id
        )
        SELECT v.variable_id, size.total AS object_count,
               COALESCE(c.observations, 0) AS observation_count,
               COALESCE(c.recorded, 0) AS recorded_object_count,
               COALESCE(c.nonmissing, 0) AS nonmissing_object_count,
               COALESCE(c.recorded-c.nonmissing, 0) AS missing_only_object_count,
               size.total-COALESCE(c.recorded, 0) AS unrecorded_object_count,
               COALESCE(c.repeated, 0) AS repeated_object_count,
               COALESCE(c.missing, 0) AS source_missing_observation_count
        FROM selected_variables v CROSS JOIN size
        LEFT JOIN coverage c USING(variable_id)
        ORDER BY v.variable_id
        """,
        {"variables": json.dumps(variable_ids), "languages": json.dumps(language_ids)},
    )
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def add_analysis(
    connection: sqlite3.Connection,
    metadata: dict,
    definition: dict,
    table_info: dict,
    *,
    language_only: bool = False,
) -> int:
    """Add source-derived facts without changing stored source cells."""
    nulls = [""]
    for scope in (
        metadata,
        definition,
        definition["tableSchema"],
        next(c for c in definition["tableSchema"]["columns"] if c["name"] == "Value"),
    ):
        if "null" in scope:
            nulls = scope["null"]
    if not isinstance(nulls, list):
        nulls = [nulls]
    connection.execute("ALTER TABLE observations ADD COLUMN source_missing INTEGER")
    connection.execute(
        "UPDATE observations SET source_missing = "
        "CASE WHEN value_raw IN (SELECT value FROM json_each(?)) THEN 1 ELSE 0 END",
        (json.dumps(nulls),),
    )
    table_info["observations"]["derived_columns"] = DERIVED_COLUMNS
    definitions = ", ".join(
        f'"{name}" {"TEXT" if kind == "string" else "INTEGER"} NOT NULL'
        for name, kind in COVERAGE_COLUMNS.items()
    )
    connection.execute(
        f"CREATE TABLE variable_coverage ({definitions}, _source_row INTEGER NOT NULL, "
        "PRIMARY KEY(variable_id))"
    )
    rows = coverage_rows(connection, language_only=language_only)
    connection.executemany(
        "INSERT INTO variable_coverage VALUES ("
        + ",".join("?" for _ in range(10))
        + ")",
        [
            tuple(row[name] for name in COVERAGE_COLUMNS) + (number,)
            for number, row in enumerate(rows, 1)
        ],
    )
    table_info["variable_coverage"] = {
        "source_table": None,
        "columns": {
            name: {"name": name, "datatype": kind, "derived": True}
            for name, kind in COVERAGE_COLUMNS.items()
        },
        "primary_key": "variable_id",
        "source_metadata": {},
        "schema_metadata": {},
    }
    return len(rows)
