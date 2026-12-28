"""Explicit measurement projection of research-data 0.2 prepared source readers.

Locations use normalized table names and the recorded original ``_source_row``.
They must never be passed to the legacy frozen-record reader.
"""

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


class FoundationMeasurementSource:
    """Consume an explicitly opened foundation reader; ownership stays with caller."""

    def __init__(self, reader):
        self.database = reader
        self.name = reader.database
        if self.name not in {"grambank", "dplace", "wals"}:
            raise ValueError(f"No measurement projection for {self.name}")
        self.identity = SourceIdentity(
            source=self.name, version=reader.metadata["source"]["snapshot_commit"]
        )

    def _location(self, table, row, path=()):
        return SourceLocation(
            source=self.identity, table=table, ordinal=row["_source_row"], path=list(path)
        )

    def read_location(self, location: SourceLocation, *, raw=True):
        """Resolve an exact recorded row, preserving original cell text by default."""
        if location.source != self.identity:
            raise ValueError("Source identity/version disagrees with foundation reader")
        rows = list(
            self.database.table(location.table, filters={"_source_row": location.ordinal}, raw=raw)
        )
        if len(rows) != 1:
            raise KeyError(f"Source row not unique or absent: {location}")
        value = rows[0]
        for key in location.path:
            value = value[key]
        return value

    def object_id(self, local_id, *, society_collection_id=None):
        """Keep source objects distinct across databases and society collections."""
        if self.name == "dplace":
            if not society_collection_id:
                raise ValueError("D-PLACE object identity requires its society collection")
            return f"dplace:{society_collection_id}:{local_id}"
        return f"{self.name}:{local_id}"

    def describe(self, variable_id):
        return self.database.describe(variable_id)

    def _nulls(self):
        schema = self.database.schema("observations")
        declaration = {}
        for level in (
            self.database.metadata["source"].get("metadata", {}),
            schema.get("source_metadata", {}),
            schema.get("schema_metadata", {}),
            schema["columns"]["value_raw"],
        ):
            declaration.update(level)
        nulls = declaration.get("null", [""])
        return nulls if isinstance(nulls, list) else [nulls]

    def _datatype(self, variable):
        try:
            spec = json.loads(variable.get("column_spec") or "{}")
        except json.JSONDecodeError:
            spec = None
        if isinstance(spec, dict):
            return spec.get(
                "datatype",
                self.database.schema("observations")["columns"]["value_raw"].get("datatype"),
            )
        if self.name == "dplace" and variable.get("source_type") == "Continuous":
            # The prepared reader records invalid ColumnSpec on each nonmissing cell.
            # Preserve access to those diagnostics and the original variable record.
            return None
        raise ValueError(f"Invalid ColumnSpec for {variable['variable_id']}")

    def value_domain(self, variable, *, categories=()):
        """Resolve the effective source declarations for an already read variable."""
        return ValueDomain(
            datatype=self._datatype(variable),
            declared_scale=(variable.get("source_type") or "").lower() or None,
            unit=variable.get("unit") or None,
            categories=list(categories),
            missing_markers=self._nulls(),
        )

    def definition(self, variable_id, *, measurement_id=None):
        rows = list(
            self.database.table("variables", filters={"variable_id": variable_id}, raw=True)
        )
        if len(rows) != 1:
            raise KeyError(f"Variable not unique or absent: {variable_id}")
        variable = rows[0]
        categorical = []
        for code in self.database.table("codes", filters={"variable_id": variable_id}, raw=True):
            categorical.append(
                Category(
                    code=code["code_id"],
                    label=code.get("name"),
                    description=code.get("description"),
                    evidence=[self._location("codes", code)],
                )
            )
        society = self.name == "dplace"
        object_field = "society_id" if society else "language_id"
        return MeasurementDefinition(
            id=measurement_id or f"{self.name}:{variable_id}",
            name=variable["name"],
            definition=variable.get("description") or None,
            object_kind="society" if society else "language",
            observation_unit="society" if society else "language",
            value_domain=self.value_domain(variable, categories=categorical),
            evidence=[self._location("variables", variable)],
            bindings=[
                SourceBinding(
                    source=self.identity,
                    table="observations",
                    selector={"variable_id": variable_id},
                    object_fields=[object_field],
                    object_table="societies" if society else "languages",
                    object_key_fields=[object_field],
                    value_path=["value_raw"],
                    code_path=["code_id"],
                )
            ],
        )

    def observations(self, measurement, binding=None, *, object_source_id=None):
        for observation, _ in self.observation_records(
            measurement, binding, object_source_id=object_source_id
        ):
            yield observation

    def observation_records(self, measurement, binding=None, *, object_source_id=None):
        """Read the measurement with its original row, including duplicate observations."""
        from grammosaic.data.measurements.store import content_reference

        if binding is None:
            if len(measurement.bindings) != 1:
                raise ValueError("Choose one explicit observation binding")
            binding = measurement.bindings[0]
        if binding not in measurement.bindings or binding.source != self.identity:
            raise ValueError("Binding does not belong to this measurement/source version")
        expected = self.definition(binding.selector["variable_id"]).bindings[0]
        if binding != expected:
            raise ValueError("Binding is not a declared foundation observation query")
        reference = content_reference(measurement)
        observation_schema = self.database.schema("observations")
        filters = dict(binding.selector)
        object_filters = {}
        if object_source_id is not None:
            object_filters[binding.object_fields[0]] = object_source_id
            filters.update(object_filters)
        societies = None
        if self.name == "dplace":
            [variable] = self.database.table(
                "variables", columns=["dataset_id"], filters=binding.selector
            )
            dataset = variable["dataset_id"]
            societies = {
                row["society_id"]: row
                for row in self.database.table(
                    "societies",
                    columns=["society_id", "society_collection_id", "xd_id"],
                    filters=object_filters,
                )
            }
        for raw, row in self.database.table_records("observations", filters=filters):
            local_id = row[binding.object_fields[0]]
            conditions = {
                "raw_value": raw["value_raw"],
                "source_missing": bool(row["source_missing"]),
                "observation_id": row["observation_id"],
                "source_table": observation_schema["source_table"],
            }
            if societies is not None:
                society = societies[local_id]
                collection = society["society_collection_id"]
                object_id = self.object_id(local_id, society_collection_id=collection)
                # Derived validation belongs to the observation, never to its raw CLDF row.
                if row.get("number_error") is not None:
                    conditions["number_error"] = row["number_error"]
                elif row.get("value_number") is not None:
                    conditions["value_number"] = row["value_number"]
                conditions.update(
                    dataset_id=dataset, society_collection_id=collection, xd_id=society["xd_id"]
                )
            else:
                object_id = self.object_id(local_id)
            conditions["object_id"] = object_id
            value = row["value_raw"]
            yield (
                Observation(
                    measurement=reference,
                    location=self._location("observations", raw, ["value_raw"]),
                    source_id=row["observation_id"],
                    object_table=binding.object_table,
                    object_key={binding.object_key_fields[0]: local_id},
                    value=value,
                    code=row["code_id"],
                    physical_state="null"
                    if value is None
                    else "empty"
                    if value == ""
                    else "present",
                    conditions=conditions,
                ),
                raw,
            )
