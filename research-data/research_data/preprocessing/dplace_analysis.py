"""Source-declared numeric values and structural D-PLACE coverage."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from decimal import Decimal, InvalidOperation

DERIVED_COLUMNS = {
    "value_number": {
        "name": "value_number",
        "datatype": "double",
        "description": (
            "Finite numeric representation of a source Continuous value; "
            "original text retains precision."
        ),
    },
    "number_error": {
        "name": "number_error",
        "datatype": "string",
        "description": "Explicit numeric parsing or constraint failure; not source missingness.",
    },
    "source_missing": {
        "name": "source_missing",
        "datatype": "integer",
        "description": "Whether Value matches its effective source null declaration (1 or 0).",
    },
}
COVERAGE_COLUMNS = {
    "variable_id": "string",
    "society_collection_id": "string",
    "society_count": "integer",
    "observation_count": "integer",
    "recorded_society_count": "integer",
    "nonempty_society_count": "integer",
    "empty_only_society_count": "integer",
    "unrecorded_society_count": "integer",
    "repeated_society_count": "integer",
    "number_error_count": "integer",
}


def _number(raw: str, spec: dict) -> tuple[float | None, str | None]:
    datatype = spec.get("datatype", "decimal")
    constraints = datatype if isinstance(datatype, dict) else {}
    base = constraints.get("base", "decimal") if isinstance(datatype, dict) else datatype
    if base not in ("decimal", "integer", "double", "float", "number"):
        return None, f"unsupported numeric datatype: {base}"
    text = raw.strip()
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None, "malformed numeric value"
    if not number.is_finite():
        return None, "nonfinite numeric value"
    pattern = r"[+-]?\d+" if base == "integer" else r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
    if not re.fullmatch(pattern, text):
        return None, f"malformed {base} value"
    # ColumnSpec normally nests constraints in datatype; also accept explicit facets.
    facets = {**spec, **constraints}
    for key, fails in (
        ("minimum", lambda bound: number < bound),
        ("maximum", lambda bound: number > bound),
        ("minInclusive", lambda bound: number < bound),
        ("maxInclusive", lambda bound: number > bound),
        ("minExclusive", lambda bound: number <= bound),
        ("maxExclusive", lambda bound: number >= bound),
    ):
        if key in facets:
            try:
                bound = Decimal(str(facets[key]))
                if not bound.is_finite():
                    return None, f"invalid {key} constraint"
                if fails(bound):
                    return None, f"violates {key}={facets[key]}"
            except InvalidOperation:
                return None, f"invalid {key} constraint"
    try:
        value = float(number)
    except (OverflowError, ValueError):
        return None, "numeric overflow in REAL representation"
    if not math.isfinite(value):
        return None, "numeric overflow in REAL representation"
    if value == 0 and number != 0:
        return None, "numeric underflow in REAL representation"
    return value, None


def add_analysis(
    connection: sqlite3.Connection, metadata: dict, definition: dict, table_info: dict
) -> int:
    """Add derived facts without changing any stored source cell."""
    nulls = [""]
    for scope in (
        metadata,
        definition,
        definition["tableSchema"],
        next(
            column for column in definition["tableSchema"]["columns"] if column["name"] == "Value"
        ),
    ):
        if "null" in scope:
            nulls = scope["null"]
    if not isinstance(nulls, list):
        nulls = [nulls]
    nulls = set(nulls)
    variables = {}
    for identifier, source_type, raw_spec in connection.execute(
        "SELECT variable_id, source_type, column_spec FROM variables"
    ):
        if source_type == "Continuous":
            try:
                spec = json.loads(raw_spec) if raw_spec else {}
                variables[identifier] = spec if isinstance(spec, dict) else None
            except (ValueError, TypeError):
                variables[identifier] = None
    for name, sql_type in (
        ("value_number", "REAL"),
        ("number_error", "TEXT"),
        ("source_missing", "INTEGER"),
    ):
        connection.execute(f'ALTER TABLE observations ADD COLUMN "{name}" {sql_type}')
    cursor = connection.execute("SELECT observation_id, variable_id, value_raw FROM observations")
    while rows := cursor.fetchmany(10000):
        updates = []
        for identifier, variable, raw in rows:
            missing = raw in nulls
            value, error = None, None
            if not missing and variable in variables:
                spec = variables[variable]
                value, error = (
                    _number(raw, spec) if spec is not None else (None, "invalid ColumnSpec JSON")
                )
            updates.append((value, error, int(missing), identifier))
        connection.executemany(
            "UPDATE observations SET value_number=?, number_error=?, source_missing=? "
            "WHERE observation_id=?",
            updates,
        )
    table_info["observations"]["derived_columns"] = DERIVED_COLUMNS
    definitions = ", ".join(
        f'"{name}" {"TEXT" if kind == "string" else "INTEGER"} NOT NULL'
        for name, kind in COVERAGE_COLUMNS.items()
    )
    connection.execute(
        f"CREATE TABLE variable_coverage ({definitions}, _source_row INTEGER NOT NULL, "
        "PRIMARY KEY(variable_id, society_collection_id))"
    )
    connection.execute("""
        INSERT INTO variable_coverage
        WITH sizes AS (
            SELECT society_collection_id, COUNT(*) AS total FROM societies
            GROUP BY society_collection_id
        ), cells AS (
            SELECT o.variable_id, s.society_collection_id, o.society_id,
                   COUNT(*) AS rows, MAX(o.source_missing=0) AS nonempty,
                   SUM(o.number_error IS NOT NULL) AS errors
            FROM observations o JOIN societies s USING(society_id)
            GROUP BY o.variable_id, s.society_collection_id, o.society_id
        ), coverage AS (
            SELECT variable_id, society_collection_id, SUM(rows) AS observations,
                   COUNT(*) AS recorded, SUM(nonempty) AS nonempty,
                   SUM(rows>1) AS repeated, SUM(errors) AS errors
            FROM cells GROUP BY variable_id, society_collection_id
        )
        SELECT variable_id, society_collection_id, total, observations, recorded, nonempty,
               recorded-nonempty, total-recorded, repeated, errors,
               ROW_NUMBER() OVER (ORDER BY variable_id, society_collection_id)
        FROM coverage JOIN sizes USING(society_collection_id)
        ORDER BY variable_id, society_collection_id
    """)
    table_info["variable_coverage"] = {
        "source_table": None,
        "columns": {
            name: {"name": name, "datatype": kind, "derived": True}
            for name, kind in COVERAGE_COLUMNS.items()
        },
        "primary_key": ["variable_id", "society_collection_id"],
        "source_metadata": {},
        "schema_metadata": {},
    }
    return connection.execute("SELECT COUNT(*) FROM variable_coverage").fetchone()[0]
