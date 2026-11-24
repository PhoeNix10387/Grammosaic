"""Read declared measurements and their exact, unfiltered source observations."""

from __future__ import annotations

import json

from grammosaic.data.measurements.models import (
    Category,
    MeasurementDefinition,
    Observation,
    SourceBinding,
    SourceIdentity,
    SourceLocation,
    ValueDomain,
)
from grammosaic.data.sources.database import SourceDatabase

_ABSENT = object()


def _path(value, path):
    for key in path:
        if (
            isinstance(value, dict)
            and isinstance(key, str)
            and key in value
            or isinstance(value, list)
            and type(key) is int
            and 0 <= key < len(value)
        ):
            value = value[key]
        else:
            return _ABSENT
    return value


class MeasurementSource:
    @classmethod
    def from_foundation(cls, reader):
        """Explicitly select the 0.2 reader without changing frozen legacy reads."""
        from grammosaic.data.measurements.foundation import FoundationMeasurementSource

        return FoundationMeasurementSource(reader)

    def __init__(self, database: SourceDatabase):
        self.database = database
        preparation = database.description()
        provenance = preparation.get("provenance", {})
        self.identity = SourceIdentity(
            source=preparation["database"],
            version=provenance.get("commit") or provenance.get("version"),
        )
        self.tables = database.tables()
        self._definition_rows = {}

    def definition_rows(self, table):
        """Reuse immutable parameter/code declarations within this source reader."""
        if table not in self._definition_rows:
            self._definition_rows[table] = list(self.database.read_rows(table))
        return self._definition_rows[table]

    def _validate(self, identity: SourceIdentity):
        if identity != self.identity:
            raise ValueError("Source identity/version disagrees with prepared database")

    def _location(self, table, ordinal, path=()):
        return SourceLocation(source=self.identity, table=table, ordinal=ordinal, path=list(path))

    def read_location(self, location: SourceLocation):
        self._validate(location.source)
        rows = list(self.database.read_rows(location.table, ordinal=location.ordinal))
        if len(rows) != 1:
            raise KeyError(f"Source row not found: {location}")
        value = _path(rows[0]["payload"], location.path)
        if value is _ABSENT:
            raise KeyError(f"Source field not found: {location}")
        return value

    def observations(
        self,
        measurement: MeasurementDefinition,
        binding: SourceBinding | None = None,
        *,
        rows=None,
    ):
        """Parse originals from this source, optionally supplied by a verified source locator.

        Supplied rows must be original read_rows-shaped records from binding.table in
        this exact source version. The caller owns that provenance boundary; this
        reader validates the binding, selectors, row locations and object fields.
        """
        from grammosaic.data.measurements.store import content_reference

        if binding is None:
            if len(measurement.bindings) != 1:
                raise ValueError("Choose one explicit observation binding")
            binding = measurement.bindings[0]
        elif binding not in measurement.bindings:
            raise ValueError("Observation binding does not belong to measurement")
        self._validate(binding.source)
        if binding.object_table not in self.tables:
            raise KeyError(binding.object_table)
        reference = content_reference(measurement)
        for row in self.database.read_rows(binding.table) if rows is None else rows:
            if type(row["ordinal"]) is not int or row["ordinal"] < 1:
                raise ValueError("Observation ordinal must identify an original source row")
            payload = row["payload"]
            if any(
                key not in payload
                or json.dumps(payload[key], sort_keys=True) != json.dumps(value, sort_keys=True)
                for key, value in binding.selector.items()
            ):
                continue
            object_key = {}
            for field, key in zip(binding.object_fields, binding.object_key_fields, strict=True):
                if field not in payload:
                    raise ValueError(f"Missing observation object field: {field}")
                object_key[key] = payload[field]
            value = _path(payload, binding.value_path)
            state = (
                "absent_field"
                if value is _ABSENT
                else "null"
                if value is None
                else "empty"
                if value == "" or value == [] or value == {}
                else "present"
            )
            code = _path(payload, binding.code_path) if binding.code_path is not None else None
            conditions = {}
            for name, path in binding.condition_paths.items():
                condition = _path(payload, path)
                if condition is not _ABSENT:
                    conditions[name] = condition
            yield Observation(
                measurement=reference,
                location=self._location(binding.table, row["ordinal"], binding.value_path),
                source_id=row["source_id"],
                object_table=binding.object_table,
                object_key=object_key,
                value=None if value is _ABSENT else value,
                code=None if code is _ABSENT else code,
                physical_state=state,
                conditions=conditions,
            )

    def _role(self, role, selected=None, *, optional=False):
        candidates = [
            name
            for name, schema in self.tables.items()
            if str(schema.get("dc:conformsTo", "")).endswith("#" + role)
        ]
        if selected is not None:
            if selected not in candidates:
                raise ValueError(f"Table {selected} is not a CLDF {role}")
            return selected
        if optional and not candidates:
            return None
        if len(candidates) != 1:
            raise ValueError(f"Expected one CLDF {role}; choose a table explicitly")
        return candidates[0]

    def _column(self, table, term, *, required=True):
        columns = [
            column
            for column in self.tables[table].get("tableSchema", {}).get("columns", [])
            if str(column.get("propertyUrl", "")).endswith("#" + term)
        ]
        if not columns and not required:
            return None
        if len(columns) != 1:
            raise ValueError(f"Expected one CLDF {term} column in {table}")
        return columns[0]

    def _foreign_key(self, table, column, target_table, target_column):
        def columns(value):
            return value if isinstance(value, list) else [value]

        links = [
            key.get("reference", {})
            for key in self.tables[table].get("tableSchema", {}).get("foreignKeys", [])
            if columns(key.get("columnReference")) == [column]
        ]
        if (
            len(links) != 1
            or links[0].get("resource") != target_table
            or columns(links[0].get("columnReference")) != [target_column]
        ):
            raise ValueError(
                f"CLDF foreign key {table}.{column} must reference {target_table}.{target_column}"
            )

    def cldf_measurement(
        self,
        parameter_id,
        *,
        measurement_id: str,
        object_kind: str,
        observation_unit: str,
        parameter_table=None,
        value_table=None,
        code_table=None,
        object_table=None,
        unit_field: str | None = None,
        scale_field: str | None = None,
    ):
        parameters = self._role("ParameterTable", parameter_table)
        values = self._role("ValueTable", value_table)
        codes = self._role("CodeTable", code_table, optional=True)
        objects = self._role("LanguageTable", object_table)

        def field(table, term, required=True):
            column = self._column(table, term, required=required)
            return column["name"] if column else None

        parameter_key = field(parameters, "id")
        self._foreign_key(values, field(values, "parameterReference"), parameters, parameter_key)
        self._foreign_key(values, field(values, "languageReference"), objects, field(objects, "id"))
        code_field = field(values, "codeReference", False)
        if code_field and not codes:
            raise ValueError("CLDF codeReference requires a selected CodeTable")
        if codes:
            self._foreign_key(codes, field(codes, "parameterReference"), parameters, parameter_key)
            if code_field:
                self._foreign_key(values, code_field, codes, field(codes, "id"))
        matches = [
            row
            for row in self.definition_rows(parameters)
            if row["payload"].get(parameter_key) == parameter_id
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one original parameter row for {parameter_id!r}")
        parameter = matches[0]
        payload = parameter["payload"]
        name_field = field(parameters, "name", False)
        definition_field = field(parameters, "description", False)
        categories = []
        if codes:
            code_parameter = field(codes, "parameterReference")
            code_key = field(codes, "id")
            code_name = field(codes, "name", False)
            code_description = field(codes, "description", False)
            for row in self.definition_rows(codes):
                data = row["payload"]
                if data.get(code_parameter) == parameter_id:
                    categories.append(
                        Category(
                            code=data[code_key],
                            label=data.get(code_name),
                            description=data.get(code_description),
                            evidence=[self._location(codes, row["ordinal"])],
                        )
                    )
        value_column = self._column(values, "value")
        binding = SourceBinding(
            source=self.identity,
            table=values,
            selector={field(values, "parameterReference"): parameter_id},
            object_fields=[field(values, "languageReference")],
            object_table=objects,
            object_key_fields=[field(objects, "id")],
            value_path=[value_column["name"]],
            code_path=[code_field] if code_field else None,
        )
        declarations = {}
        evidence = [self._location(parameters, parameter["ordinal"])]
        for declaration, source_field in (("unit", unit_field), ("declared_scale", scale_field)):
            if source_field is not None:
                if source_field not in payload:
                    raise ValueError(f"Missing parameter declaration field: {source_field}")
                declarations[declaration] = payload[source_field]
                evidence.append(self._location(parameters, parameter["ordinal"], [source_field]))
        return MeasurementDefinition(
            id=measurement_id,
            name=payload.get(name_field) or str(parameter_id),
            definition=payload.get(definition_field),
            object_kind=object_kind,
            observation_unit=observation_unit,
            value_domain=ValueDomain(
                **declarations,
                datatype=value_column.get("datatype"),
                categories=categories,
                missing_markers=value_column.get("null", [])
                if isinstance(value_column.get("null", []), list)
                else [value_column["null"]],
            ),
            evidence=evidence,
            bindings=[binding],
        )
