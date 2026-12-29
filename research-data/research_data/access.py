"""Read prepared research data without changing source coding or observations."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from .selection import column_names, identifiers, source_row_number
from .source_catalog import SOURCE_FORMATS, source_format


def association_root(path: Path, name: str) -> Path | None:
    """Infer a data installation only for an association in the standard layout."""
    if path.parts[-4:] == ("associations", name, "prepared", "data.sqlite"):
        return path.parents[3]
    return None


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _decode(value: str | None, column: Mapping[str, Any]) -> Any:
    """Decode fields according to the prepared source CSVW schema."""
    if value is None:
        return None
    nulls = column.get("null", [""])
    if isinstance(nulls, str):
        nulls = [nulls]
    separator = column.get("separator")
    if separator is not None:
        if value in nulls:
            return []
        scalar_column = dict(column)
        del scalar_column["separator"]
        return [_decode(part, scalar_column) for part in value.split(separator)]
    if value in nulls:
        return None
    datatype = column.get("datatype", "string")
    if isinstance(datatype, str):
        datatype = {"base": datatype}
    base = datatype.get("base", "string")
    if base == "integer":
        return int(value)
    if base == "decimal":
        return Decimal(value)
    if base == "json":
        return json.loads(value)
    if base == "boolean":
        true_text, false_text = datatype.get("format", "true|false").split("|")
        if value == true_text:
            return True
        if value == false_text:
            return False
        raise ValueError(f"Invalid boolean value {value!r} for {column['name']}")
    # Strings and URI values keep their source representation.
    return value


class DuplicateObservationError(ValueError):
    """An explicit selection or aggregation is needed before pivoting."""

    def __init__(
        self,
        conflicts: list[dict[str, Any]],
        query: dict[str, Any],
        *,
        object_kind: str = "society",
    ):
        self.conflicts = conflicts
        self.query = query
        super().__init__(
            f"{len(conflicts)} {object_kind}/variable cells contain multiple observations. "
            "Read observations(**error.query), explicitly select or aggregate, then pivot."
        )


class _TableReader:
    """Shared read-only prepared-table access; consume iterators before closing."""

    database: str
    _code_fields = {
        "code_label": "name",
        "code_description": "description",
        "code_order": "source_order",
    }

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()
        self.connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row
        try:
            self.metadata = {
                row["key"]: json.loads(row["value"])
                for row in self.connection.execute("SELECT key, value FROM metadata")
            }
            actual = source_format(self.metadata)
            if actual != SOURCE_FORMATS[self.database]:
                raise ValueError(
                    f"Expected {self.database} prepared source, found {actual!r} at {self.path}"
                )
            self._tables = {}
            self._decoding = {}
            inherited_keys = ("datatype", "null", "separator")
            for name, schema in self.metadata["tables"].items():
                defaults = {}
                for level in (
                    self.metadata["source"].get("metadata", {}),
                    schema.get("source_metadata", {}),
                    schema.get("schema_metadata", {}),
                ):
                    defaults.update(
                        {key: level[key] for key in inherited_keys if key in level}
                    )
                effective = dict(schema)
                for group in ("columns", "derived_columns"):
                    if group in schema:
                        effective[group] = {
                            field: {**defaults, **column}
                            for field, column in schema[group].items()
                        }
                self._tables[name] = effective
                self._decoding[name] = {
                    **effective["columns"],
                    **effective.get("derived_columns", {}),
                }
        except Exception:
            self.connection.close()
            raise

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> _TableReader:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def schema(self, name: str) -> dict[str, Any]:
        """Return effective column declarations. Original declarations remain in metadata."""
        if name not in self._tables:
            raise ValueError(
                f"Unknown table {name!r}; choose from {', '.join(self._tables)}"
            )
        # Callers may inspect or modify the returned schema without altering reading.
        return json.loads(json.dumps(self._tables[name]))

    def _columns(
        self, name: str, columns: Sequence[str] | None, *, raw: bool
    ) -> list[str]:
        schema = self.schema(name)
        source_columns = list(schema["columns"])
        available = [*source_columns, *schema.get("derived_columns", {}), "_source_row"]
        default = [*source_columns, "_source_row"] if raw else available[:-1]
        return column_names(default if columns is None else columns, available)

    def _predicate(
        self, name: str, filters: Mapping[str, Any], alias: str = ""
    ) -> tuple[str, list[Any]]:
        self.schema(name)
        columns = self._decoding[name]
        conditions: list[str] = []
        parameters: list[Any] = []
        for key, value in filters.items():
            if key not in columns and key != "_source_row":
                raise ValueError(f"Unknown filter column for {name}: {key}")
            values = list(value) if isinstance(value, (list, tuple, set)) else [value]
            if not values:
                conditions.append("0")
                continue
            storage_values = []
            match_sql_null = False
            for item in values:
                if key == "_source_row":
                    storage_values.append(source_row_number(item))
                elif item is None:
                    if (
                        key in self._tables[name].get("derived_columns", {})
                        or self._tables[name].get("source_table") is None
                    ):
                        match_sql_null = True
                    else:
                        nulls = columns.get(key, {}).get("null", [""])
                        storage_values.extend(
                            [nulls] if isinstance(nulls, str) else nulls
                        )
                else:
                    datatype = columns.get(key, {}).get("datatype", "string")
                    base = (
                        datatype.get("base", "string")
                        if isinstance(datatype, dict)
                        else datatype
                    )
                    if isinstance(item, bool) and base == "boolean":
                        tokens = (
                            datatype.get("format", "true|false")
                            if isinstance(datatype, dict)
                            else "true|false"
                        ).split("|")
                        storage_values.append(tokens[0 if item else 1])
                    elif isinstance(item, bool) and base in {"integer", "double"}:
                        storage_values.append(int(item))
                    else:
                        storage_values.append(str(item))
            choices = []
            if storage_values:
                choices.append(
                    f"{alias}{_quote(key)} IN ({','.join('?' for _ in storage_values)})"
                )
                parameters.extend(storage_values)
            if match_sql_null:
                choices.append(f"{alias}{_quote(key)} IS NULL")
            conditions.append("(" + " OR ".join(choices) + ")" if choices else "0")
        return " AND ".join(conditions) or "1", parameters

    def _rows(
        self, name: str, sql: str, parameters: Sequence[Any], *, raw: bool = False
    ) -> Iterator[dict[str, Any]]:
        columns = self._decoding[name]
        if name == "observations":
            columns = {
                **columns,
                **{
                    alias: self._decoding["codes"][field]
                    for alias, field in self._code_fields.items()
                    if field in self._decoding["codes"]
                },
            }
        cursor = self.connection.execute(sql, parameters)
        try:
            for row in cursor:
                values = dict(row)
                if raw:
                    yield values
                else:
                    yield {
                        key: _decode(value, columns[key]) if key in columns else value
                        for key, value in values.items()
                    }
        finally:
            cursor.close()

    def table(
        self,
        name: str,
        columns: Sequence[str] | None = None,
        filters: Mapping[str, Any] | None = None,
        *,
        raw: bool = False,
    ) -> Iterator[dict[str, Any]]:
        """Read all matching rows. Filters match original scalar text; lists mean IN.

        raw=True returns exact CSV cells, including empty strings and separators.
        Default reads decode nulls, lists, declared numeric metadata and JSON.
        Observation value_raw remains text: measurement values are not recoded.
        """
        selected = self._columns(name, columns, raw=raw)
        where, parameters = self._predicate(name, filters or {})
        sql = (
            f"SELECT {','.join(map(_quote, selected))} FROM {_quote(name)} "
            f"WHERE {where} ORDER BY _source_row"
        )
        return self._rows(name, sql, parameters, raw=raw)

    def table_records(
        self, name: str, filters: Mapping[str, Any] | None = None
    ) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
        """Yield original cells and their decoded row together, in a single scan.

        Both carry the same _source_row. Derived fields belong only to the
        decoded row, never to the original record.
        """
        schema = self.schema(name)
        original = [*schema["columns"], "_source_row"]
        selected = [*original, *schema.get("derived_columns", {})]
        decoding = self._decoding[name]
        for row in self.table(name, columns=selected, filters=filters, raw=True):
            yield {k: row[k] for k in original}, {
                k: _decode(v, decoding[k]) if k in decoding else v for k, v in row.items()
            }

    def _selection(
        self, values: Iterable[str] | None, table: str, field: str
    ) -> list[str] | None:
        if values is None:
            return None
        selected = identifiers(values)
        if not selected:
            return []
        where, parameters = self._predicate(table, {field: selected})
        known = {
            row[0]
            for row in self.connection.execute(
                f"SELECT DISTINCT {_quote(field)} FROM {_quote(table)} WHERE {where}",
                parameters,
            )
        }
        missing = set(selected) - known
        if missing:
            raise KeyError(f"Unknown {field}: {', '.join(sorted(missing))}")
        return selected


class DplaceReader(_TableReader):
    """Read D-PLACE datasets, societies and observations."""

    database = "dplace"

    def _variable_metadata(self, raw):
        """Keep the prepared numeric diagnostics accessible even with a broken ColumnSpec."""
        variable = {}
        for key, column in self._decoding["variables"].items():
            try:
                variable[key] = _decode(raw[key], column)
            except json.JSONDecodeError:
                if key != "column_spec" or raw.get("source_type") != "Continuous":
                    raise
                variable.update(
                    column_spec=None,
                    column_spec_raw=raw[key],
                    column_spec_error="invalid ColumnSpec JSON",
                )
        return variable

    def datasets(self) -> list[dict[str, Any]]:
        datasets = list(self.table("datasets"))
        society_counts = dict(
            self.connection.execute(
                "SELECT society_collection_id, COUNT(*) FROM societies "
                "GROUP BY society_collection_id"
            )
        )
        variable_counts = dict(
            self.connection.execute(
                "SELECT dataset_id, COUNT(*) FROM variables GROUP BY dataset_id"
            )
        )
        for dataset in datasets:
            dataset_id = dataset["contribution_id"]
            dataset["society_count"] = society_counts.get(dataset_id, 0)
            dataset["variable_count"] = variable_counts.get(dataset_id, 0)
        return datasets

    def variables(
        self,
        query: str | None = None,
        dataset_id: str | None = None,
        society_collection_id: str | None = None,
    ) -> list[dict[str, Any]]:
        where = ["1"]
        parameters: list[Any] = []
        if dataset_id is not None:
            self._selection([dataset_id], "datasets", "contribution_id")
            where.append("v.dataset_id = ?")
            parameters.append(dataset_id)
        if society_collection_id is not None:
            self._selection([society_collection_id], "societies", "society_collection_id")
            where.append("""EXISTS (
                SELECT 1 FROM observations o JOIN societies s ON s.society_id = o.society_id
                WHERE o.variable_id = v.variable_id AND s.society_collection_id = ?
            )""")
            parameters.append(society_collection_id)
        if query:
            # Literal substring search, including '%' and '_' characters in user text.
            fields = [
                field
                for field in ("variable_id", "name", "description", "category")
                if field in self._tables["variables"]["columns"]
            ]
            where.append(
                "("
                + " OR ".join(
                    f"instr(lower(v.{_quote(field)}), lower(?)) > 0" for field in fields
                )
                + ")"
            )
            parameters.extend([query] * len(fields))
        selected = self._columns("variables", None, raw=False)
        sql = "SELECT " + ",".join(f"v.{_quote(col)}" for col in selected)
        sql += (
            " FROM variables v WHERE " + " AND ".join(where) + " ORDER BY v._source_row"
        )
        return [
            self._variable_metadata(row)
            for row in self._rows("variables", sql, parameters, raw=True)
        ]

    def describe(self, variable_id: str) -> dict[str, Any]:
        raw = next(
            self.table("variables", filters={"variable_id": variable_id}, raw=True), None
        )
        if raw is None:
            raise KeyError(f"Unknown D-PLACE variable: {variable_id}")
        variable = self._variable_metadata(raw)
        dataset = next(
            self.table("datasets", filters={"contribution_id": variable["dataset_id"]})
        )
        collections = [
            row[0]
            for row in self.connection.execute(
                """
            SELECT DISTINCT s.society_collection_id FROM observations o
            JOIN societies s ON s.society_id = o.society_id
            WHERE o.variable_id = ? ORDER BY s.society_collection_id
        """,
                (variable_id,),
            )
        ]
        return {
            "variable": variable,
            "codes": list(self.table("codes", filters={"variable_id": variable_id})),
            "dataset": dataset,
            "society_collections": collections,
            "coverage": self.coverage(variable_ids=[variable_id]),
        }

    def societies(
        self,
        collection_ids: Iterable[str] | None = None,
        society_ids: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if collection_ids is not None:
            filters["society_collection_id"] = self._selection(
                collection_ids, "societies", "society_collection_id"
            )
        if society_ids is not None:
            filters["society_id"] = self._selection(society_ids, "societies", "society_id")
        return self.table("societies", columns, filters)

    def observations(
        self,
        variable_ids: Iterable[str] | None = None,
        collection_ids: Iterable[str] | None = None,
        society_ids: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        return self._observation_rows(
            self._selection(variable_ids, "variables", "variable_id"),
            self._selection(collection_ids, "societies", "society_collection_id"),
            self._selection(society_ids, "societies", "society_id"),
            columns,
        )

    def _observation_rows(self, variable_ids, collection_ids, society_ids, columns):
        """Long and wide reads share the same validated source identities."""
        joined = {
            "code_label": "c.name",
            "code_description": "c.description",
            "code_order": "c.source_order",
            "dataset_id": "v.dataset_id",
            "society_collection_id": "s.society_collection_id",
        }
        selected = (
            self._columns("observations", None, raw=False)
            + ["code_label", "dataset_id", "society_collection_id"]
            if columns is None
            else column_names(columns)
        )
        own = [name for name in selected if name not in joined]
        if own:
            self._columns("observations", own, raw=False)
        filters: dict[str, Any] = {}
        if variable_ids is not None:
            filters["variable_id"] = variable_ids
        if society_ids is not None:
            filters["society_id"] = society_ids
        where, parameters = self._predicate("observations", filters, "o.")
        expressions = [
            f"{joined[name]} AS {_quote(name)}"
            if name in joined
            else f"o.{_quote(name)}"
            for name in selected
        ]
        sql = "SELECT " + ",".join(expressions) + " FROM observations o"
        if any(name.startswith("code_") and name in joined for name in selected):
            sql += " LEFT JOIN codes c ON c.code_id = o.code_id"
        if "dataset_id" in selected:
            sql += " JOIN variables v ON v.variable_id = o.variable_id"
        if collection_ids is not None or "society_collection_id" in selected:
            sql += " JOIN societies s ON s.society_id = o.society_id"
        if collection_ids is not None:
            collection_where, collection_parameters = self._predicate(
                "societies", {"society_collection_id": collection_ids}, "s."
            )
            where += " AND " + collection_where
            parameters.extend(collection_parameters)
        sql += " WHERE " + where + " ORDER BY o._source_row"
        return self._rows("observations", sql, parameters)

    def coverage(
        self,
        variable_ids: Iterable[str] | None = None,
        collection_ids: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Source record coverage, not a scientific sample-admission decision."""
        variables = self._selection(variable_ids, "variables", "variable_id")
        collections = self._selection(
            collection_ids, "societies", "society_collection_id"
        )
        filters = {}
        if variables is not None:
            filters["variable_id"] = variables
        if collections is not None:
            filters["society_collection_id"] = collections
        rows = list(self.table("variable_coverage", filters=filters))
        if collections is None:
            return rows
        # Explicitly requested pairs also report absence of observations.
        if variables is None:
            variables = [
                row[0]
                for row in self.connection.execute(
                    "SELECT variable_id FROM variables ORDER BY _source_row"
                )
            ]
        sizes = dict(
            self.connection.execute(
                "SELECT society_collection_id, COUNT(*) FROM societies "
                "GROUP BY society_collection_id"
            )
        )
        existing = {(r["variable_id"], r["society_collection_id"]): r for r in rows}
        result = []
        for variable_id in variables:
            for collection in collections:
                key = variable_id, collection
                if key in existing:
                    result.append(existing[key])
                else:
                    result.append(
                        {
                            "variable_id": variable_id,
                            "society_collection_id": collection,
                            "society_count": sizes[collection],
                            "observation_count": 0,
                            "recorded_society_count": 0,
                            "nonempty_society_count": 0,
                            "empty_only_society_count": 0,
                            "unrecorded_society_count": sizes[collection],
                            "repeated_society_count": 0,
                            "number_error_count": 0,
                        }
                    )
        return result

    def wide(
        self,
        variable_ids: Iterable[str],
        collection_ids: Iterable[str] | None = None,
        society_ids: Iterable[str] | None = None,
        representation: str | Mapping[str, str] = "auto",
    ) -> dict[str, Any]:
        """Build a society-indexed table without dropping missing or merging records.

        Representation is auto/number/code/label/raw, optionally per variable.
        Duplicate cells raise DuplicateObservationError with their original IDs.
        Parse errors remain explicit in issues; raw observations stay readable.
        """
        variables = self._selection(variable_ids, "variables", "variable_id")
        if not variables:
            raise ValueError("Select at least one variable for a wide table")
        collections = self._selection(
            collection_ids, "societies", "society_collection_id"
        )
        society_ids = self._selection(society_ids, "societies", "society_id")
        if isinstance(representation, Mapping):
            extra = set(representation) - set(variables)
            if extra:
                raise ValueError(
                    f"Representation specified for unselected variables: {sorted(extra)}"
                )
        societies = list(
            self.societies(
                collections, society_ids, ["society_id", "society_collection_id"]
            )
        )
        query = {
            "variable_ids": variables,
            "collection_ids": collections,
            "society_ids": society_ids,
        }
        cells = {}
        conflicts = {}
        uncoded_variables = set()
        used_codes = {variable: set() for variable in variables}
        for observation in self._observation_rows(
            **query,
            columns=[
                "observation_id",
                "society_id",
                "variable_id",
                "value_raw",
                "code_id",
                "source_missing",
                "value_number",
                "number_error",
            ],
        ):
            if not observation["source_missing"]:
                if not observation["code_id"]:
                    uncoded_variables.add(observation["variable_id"])
                else:
                    used_codes[observation["variable_id"]].add(observation["code_id"])
            key = observation["society_id"], observation["variable_id"]
            if key in cells:
                conflicts.setdefault(key, [cells[key]["observation_id"]]).append(
                    observation["observation_id"]
                )
            else:
                cells[key] = observation
        if conflicts:
            raise DuplicateObservationError(
                [
                    {
                        "society_id": society,
                        "variable_id": variable,
                        "observation_ids": ids,
                    }
                    for (society, variable), ids in conflicts.items()
                ],
                query,
            )
        definitions = []
        choices = {}
        code_maps = {}
        for variable_id in variables:
            raw = next(
                self.table("variables", filters={"variable_id": variable_id}, raw=True)
            )
            variable = self._variable_metadata(raw)
            codes = list(self.table("codes", filters={"variable_id": variable_id}))
            code_maps[variable_id] = {code["code_id"]: code for code in codes}
            requested = (
                representation.get(variable_id, "auto")
                if isinstance(representation, Mapping)
                else representation
            )
            if requested not in {"auto", "number", "code", "label", "raw"}:
                raise ValueError(
                    f"Unknown representation {requested!r} for {variable_id}"
                )
            uncoded = variable_id in uncoded_variables
            if requested == "auto":
                requested = (
                    "number"
                    if variable["source_type"] == "Continuous"
                    else "code"
                    if codes and not uncoded
                    else "raw"
                )
            if requested == "number" and variable["source_type"] != "Continuous":
                raise ValueError(
                    f"{variable_id} is not declared Continuous; use raw or code"
                )
            if requested in {"code", "label"} and (not codes or uncoded):
                raise ValueError(
                    f"{variable_id} has nonempty uncoded values or no codes; use raw"
                )
            if requested == "label" and any(
                code_maps[variable_id][code]["name"] is None
                for code in used_codes[variable_id]
            ):
                raise ValueError(
                    f"{variable_id} contains a code without a label; use code or raw"
                )
            choices[variable_id] = requested
            definitions.append(
                {**variable, "representation": requested, "codes": codes}
            )
        rows = []
        issues = []
        for society in societies:
            row = dict(society)
            for variable_id in variables:
                cell = cells.get((society["society_id"], variable_id))
                value = None
                if cell is not None and not cell["source_missing"]:
                    selected = choices[variable_id]
                    if cell["number_error"]:
                        issues.append(
                            {
                                "observation_id": cell["observation_id"],
                                "society_id": cell["society_id"],
                                "variable_id": variable_id,
                                "value_raw": cell["value_raw"],
                                "reason": cell["number_error"],
                            }
                        )
                    if selected == "number":
                        value = cell["value_number"]
                    elif selected == "code":
                        value = cell["code_id"]
                    elif selected == "label":
                        value = code_maps[variable_id][cell["code_id"]]["name"]
                    else:
                        value = cell["value_raw"]
                row[variable_id] = value
            rows.append(row)
        return {
            "rows": rows,
            "columns": definitions,
            "issues": issues,
            "query": query,
            "source": {
                "snapshot_commit": self.metadata["source"].get("snapshot_commit"),
                "database_path": str(self.path),
            },
        }


class _LanguageReader(_TableReader):
    """Common observation and pivot operations over source language identities."""

    def _language_selection(self, language_ids):
        return self._selection(language_ids, "languages", "language_id")

    def observations(
        self,
        variable_ids: Iterable[str] | None = None,
        language_ids: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if variable_ids is not None:
            filters["variable_id"] = self._selection(variable_ids, "variables", "variable_id")
        if language_ids is not None:
            filters["language_id"] = self._language_selection(language_ids)
        selected = (
            column_names(columns)
            if columns is not None
            else self._columns("observations", None, raw=False)
            + list(self._code_fields)
        )
        own = [name for name in selected if name not in self._code_fields]
        if own:
            self._columns("observations", own, raw=False)
        where, parameters = self._predicate("observations", filters, "o.")
        expressions = [
            f"c.{_quote(self._code_fields[name])} AS {_quote(name)}"
            if name in self._code_fields
            else f"o.{_quote(name)}"
            for name in selected
        ]
        sql = "SELECT " + ",".join(expressions) + " FROM observations o"
        if any(name in self._code_fields for name in selected):
            sql += " LEFT JOIN codes c ON c.code_id = o.code_id"
        sql += " WHERE " + where + " ORDER BY o._source_row"
        return self._rows("observations", sql, parameters)

    def coverage(
        self,
        variable_ids: Iterable[str] | None = None,
        language_ids: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Count published observation objects, independently of research inclusion."""
        variables = self._selection(variable_ids, "variables", "variable_id")
        languages = self._language_selection(language_ids)
        if languages is None:
            filters = {} if variables is None else {"variable_id": variables}
            return list(self.table("variable_coverage", filters=filters))
        from .preprocessing.language_analysis import coverage_rows

        return coverage_rows(
            self.connection, variable_ids=variables, language_ids=languages
        )

    def wide(
        self,
        variable_ids: Iterable[str],
        language_ids: Iterable[str] | None = None,
        representation: str | Mapping[str, str] = "code",
    ) -> dict[str, Any]:
        """Pivot original objects without dropping missing records or recoding categories.

        raw preserves the original Value text, including source null markers.
        code uses Code_ID; label uses the reader's declared source label field.
        """
        variables = self._selection(variable_ids, "variables", "variable_id")
        if not variables:
            raise ValueError("Select at least one variable")
        languages = self._language_selection(language_ids)
        if isinstance(representation, Mapping):
            extra = set(representation) - set(variables)
            if extra:
                raise ValueError(
                    f"Representation names unselected variables: {', '.join(sorted(extra))}"
                )
            choices = {
                variable: representation.get(variable, "code") for variable in variables
            }
        else:
            choices = dict.fromkeys(variables, representation)
        for variable, choice in choices.items():
            if choice not in {"code", "label", "raw"}:
                raise ValueError(
                    f"Unsupported representation for {variable}: {choice!r}; choose code, label or raw"
                )
        query = {"variable_ids": variables, "language_ids": languages}
        filters: dict[str, Any] = {"variable_id": variables}
        if languages is not None:
            filters["language_id"] = languages
        cells = {}
        conflicts = {}
        for row in self.table(
            "observations",
            columns=[
                "observation_id",
                "language_id",
                "variable_id",
                "value_raw",
                "code_id",
                "source_missing",
            ],
            filters=filters,
            raw=True,
        ):
            key = row["language_id"], row["variable_id"]
            if key in cells:
                conflicts.setdefault(key, [cells[key]["observation_id"]]).append(
                    row["observation_id"]
                )
            else:
                cells[key] = row
        if conflicts:
            raise DuplicateObservationError(
                [
                    {
                        "language_id": language,
                        "variable_id": variable,
                        "observation_ids": ids,
                    }
                    for (language, variable), ids in conflicts.items()
                ],
                query,
                object_kind="language",
            )
        code_maps = {}
        definitions = []
        for variable in variables:
            definition = next(
                self.table("variables", filters={"variable_id": variable})
            )
            codes = list(self.table("codes", filters={"variable_id": variable}))
            code_maps[variable] = {code["code_id"]: code for code in codes}
            definitions.append(
                {**definition, "codes": codes, "representation": choices[variable]}
            )
        rows = []
        issues = []
        for language in self.languages(language_ids=languages, columns=["language_id"]):
            result = dict(language)
            for variable in variables:
                cell = cells.get((language["language_id"], variable))
                value = None
                if cell is not None:
                    choice = choices[variable]
                    if choice == "raw":
                        value = cell["value_raw"]
                    elif not cell["source_missing"]:
                        code = code_maps[variable].get(cell["code_id"])
                        if code is None:
                            reason = "Nonmissing observation has no code; read the raw representation or original observation."
                        elif choice == "code":
                            value = cell["code_id"]
                            reason = None
                        else:
                            value = code.get(self._code_fields["code_label"])
                            reason = (
                                None
                                if value is not None
                                else "Source code has no label; read its code or raw representation."
                            )
                        if reason:
                            issues.append(
                                {
                                    "observation_id": cell["observation_id"],
                                    "language_id": cell["language_id"],
                                    "variable_id": variable,
                                    "value_raw": cell["value_raw"],
                                    "reason": reason,
                                }
                            )
                result[variable] = value
            rows.append(result)
        return {
            "rows": rows,
            "columns": definitions,
            "issues": issues,
            "query": query,
            "source": {
                "snapshot_commit": self.metadata["source"].get("snapshot_commit"),
                "database_path": str(self.path),
            },
        }


class GrambankReader(_LanguageReader):
    """Read published Grambank objects, definitions and original observations."""

    database = "grambank"
    _code_fields = {"code_value": "name", "code_label": "description"}

    def variables(self, query: str | None = None) -> list[dict[str, Any]]:
        fields = self._tables["variables"]["columns"]
        selected = [
            name
            for name in ("variable_id", "name", "grambank_id_desc")
            if name in fields
        ]
        parameters: list[Any] = []
        where = "1"
        if query:
            searchable = [
                name
                for name in ("variable_id", "name", "description", "grambank_id_desc")
                if name in fields
            ]
            clauses = [
                f"instr(lower(v.{_quote(name)}), lower(?)) > 0" for name in searchable
            ]
            parameters.extend([query] * len(searchable))
            for table in ("analysis_groups", "coding_groups"):
                if table not in self._tables:
                    continue
                group_fields = [
                    name
                    for name in self._tables[table]["columns"]
                    if name != "variable_id"
                ]
                if group_fields:
                    terms = " OR ".join(
                        f"instr(lower(g.{_quote(name)}), lower(?)) > 0"
                        for name in group_fields
                    )
                    clauses.append(
                        f"EXISTS (SELECT 1 FROM {_quote(table)} g WHERE g.variable_id = v.variable_id AND ({terms}))"
                    )
                    parameters.extend([query] * len(group_fields))
            where = "(" + " OR ".join(clauses) + ")"
        sql = "SELECT " + ",".join(f"v.{_quote(name)}" for name in selected)
        sql += " FROM variables v WHERE " + where + " ORDER BY v._source_row"
        return list(self._rows("variables", sql, parameters))

    def describe(self, variable_id: str) -> dict[str, Any]:
        variable = next(
            self.table("variables", filters={"variable_id": variable_id}), None
        )
        if variable is None:
            raise KeyError(f"Unknown Grambank variable: {variable_id}")
        return {
            "variable": variable,
            "codes": list(self.table("codes", filters={"variable_id": variable_id})),
            **{
                name: list(self.table(name, filters={"variable_id": variable_id}))
                if name in self._tables
                else []
                for name in ("analysis_groups", "coding_groups")
            },
            "coverage": self.coverage(variable_ids=[variable_id]),
            "source": self.metadata["source"],
        }

    def languages(
        self,
        language_ids: Iterable[str] | None = None,
        levels: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if language_ids is not None:
            filters["language_id"] = self._language_selection(language_ids)
        if levels is not None:
            filters["level"] = identifiers(levels)
        return self.table("languages", columns, filters)


class WalsReader(_LanguageReader):
    """Read WALS objects and their source chapter, code and example relations."""

    database = "wals"
    _code_fields = {
        "code_label": "name",
        "code_description": "description",
        "code_number": "number",
    }

    def _language_selection(self, language_ids):
        selected = self._selection(language_ids, "languages", "language_id")
        if selected is not None:
            actual = {
                r["language_id"]
                for r in self.table(
                    "languages", ["language_id"], {"record_kind": "language", "language_id": selected}
                )
            }
            nodes = set(selected) - actual
            if nodes:
                raise ValueError(
                    f"Classification nodes are not language observations: {', '.join(sorted(nodes))}; read table('languages') for classification data"
                )
        return selected

    def variables(
        self,
        query: str | None = None,
        topic_id: str | None = None,
        chapter_id: str | None = None,
    ) -> list[dict[str, Any]]:
        conditions = ["1"]
        parameters: list[Any] = []
        if topic_id is not None:
            conditions.append("ch.topic_id = ?")
            parameters.append(topic_id)
        if chapter_id is not None:
            conditions.append("v.chapter_id = ?")
            parameters.append(chapter_id)
        if query:
            conditions.append("""(
                instr(lower(v.variable_id), lower(?)) > 0 OR
                instr(lower(v.name), lower(?)) > 0 OR
                instr(lower(v.description), lower(?)) > 0 OR
                instr(lower(ch.name), lower(?)) > 0 OR
                instr(lower(t.name), lower(?)) > 0 OR
                EXISTS (SELECT 1 FROM codes c WHERE c.variable_id = v.variable_id
                    AND (instr(lower(c.name), lower(?)) > 0 OR
                         instr(lower(c.description), lower(?)) > 0)))""")
            parameters.extend([query] * 7)
        sql = (
            """SELECT v.variable_id, v.name, v.chapter_id,
            ch.name AS chapter_name, ch.topic_id, t.name AS topic_name
            FROM variables v LEFT JOIN chapters ch ON ch.chapter_id = v.chapter_id
            LEFT JOIN topics t ON t.topic_id = ch.topic_id
            WHERE """
            + " AND ".join(conditions)
            + " ORDER BY v._source_row"
        )
        return list(self._rows("variables", sql, parameters))

    def chapters(
        self,
        query: str | None = None,
        topic_id: str | None = None,
    ) -> list[dict[str, Any]]:
        filters = {} if topic_id is None else {"topic_id": topic_id}
        rows = list(self.table("chapters", filters=filters))
        members: dict[str, list[str]] = {}
        for row in self.table("variables", columns=["variable_id", "chapter_id"]):
            members.setdefault(row["chapter_id"], []).append(row["variable_id"])
        if query:
            rows = [
                row
                for row in rows
                if query.casefold()
                in " ".join(
                    str(row.get(field) or "")
                    for field in ("chapter_id", "name", "contributor")
                ).casefold()
            ]
        return [
            {**row, "variable_ids": members.get(row["chapter_id"], [])} for row in rows
        ]

    def chapter(self, chapter_id: str) -> dict[str, Any]:
        """Read the full prepared chapter once, together with its source locations."""
        row = next(self.table("chapters", filters={"chapter_id": chapter_id}), None)
        if row is None:
            raise KeyError(f"Unknown WALS chapter: {chapter_id}")
        return {
            "chapter": row,
            "content": next(
                self.table("chapter_texts", filters={"chapter_id": chapter_id})
            ),
            "variable_ids": [
                r["variable_id"]
                for r in self.table(
                    "variables",
                    columns=["variable_id"],
                    filters={"chapter_id": chapter_id},
                )
            ],
            "media": list(self.table("media", filters={"chapter_id": chapter_id})),
            "source": self.metadata["source"],
        }

    def describe(self, variable_id: str) -> dict[str, Any]:
        variable = next(
            self.table("variables", filters={"variable_id": variable_id}), None
        )
        if variable is None:
            raise KeyError(f"Unknown WALS variable: {variable_id}")
        chapter = next(
            self.table("chapters", filters={"chapter_id": variable["chapter_id"]})
        )
        related = {
            "chapter": chapter,
            "media": list(
                self.table("media", filters={"chapter_id": variable["chapter_id"]})
            ),
            "source": self.metadata["source"],
        }
        topic_id = related["chapter"]["topic_id"]
        topic = (
            next(self.table("topics", filters={"topic_id": topic_id}), None)
            if topic_id is not None
            else None
        )
        return {
            "variable": variable,
            "codes": list(self.table("codes", filters={"variable_id": variable_id})),
            "chapter": related["chapter"],
            "media": related["media"],
            "topic": topic,
            "coverage": self.coverage(variable_ids=[variable_id]),
            "chapter_read": {"chapter_id": variable["chapter_id"]},
            "source": related["source"],
        }

    def languages(
        self,
        language_ids: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        filters: dict[str, Any] = {"record_kind": "language"}
        if language_ids is not None:
            filters["language_id"] = self._language_selection(language_ids)
        return self.table("languages", columns, filters)


def open_database(
    database: str, *, root: str | Path | None = None, path: str | Path | None = None
) -> _TableReader:
    """Open a prepared source store read-only."""
    from .autotyp import AutotypReader
    from .edge import EdgeReader
    from .glottolog import GlottologReader

    adapters = (DplaceReader, GrambankReader, WalsReader, AutotypReader, GlottologReader, EdgeReader)
    readers = {reader.database: reader for reader in adapters}
    if database not in readers:
        raise ValueError(
            f"Database {database!r} is not implemented; currently available: {', '.join(readers)}"
        )
    if path is not None and root is not None:
        raise ValueError("Specify either a prepared database path or a project root")
    if path is None:
        root = Path(
            root or os.environ.get("RESEARCH_DATA_ROOT") or Path(__file__).parent.parent
        )
        path = root / "databases" / database / "prepared" / "data.sqlite"
    return readers[database](path)
