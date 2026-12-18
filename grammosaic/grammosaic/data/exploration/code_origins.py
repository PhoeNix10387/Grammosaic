"""Resolve an author's per-value contribution declarations against frozen inputs."""

from collections import defaultdict
from typing import Literal

from pydantic import Field, model_validator

from grammosaic.data.measurements.derived import direct_input_record
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model


class ValueSource(Model):
    """A frozen file and measurement, never an output-key join inferred by the host."""

    file: str = Field(min_length=1)
    variable_id: str = Field(min_length=1)
    scope: Literal["records", "table", "unused"] = "records"
    observation_ids: list[str] = Field(default_factory=list)
    object_keys: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def selector(self):
        count = bool(self.observation_ids) + bool(self.object_keys)
        if count != int(self.scope == "records"):
            raise ValueError(
                "Select records by observation_ids or object_keys, or name a whole table or unused input"
            )
        keys = self.observation_ids or self.object_keys
        if len(keys) != len(set(keys)) or any(not key.strip() for key in keys):
            raise ValueError("Record selectors must be unique and nonempty within each source")
        return self


class ValueOrigins:
    """Index once per declaration. The object anchor and computational inputs have distinct roles."""

    def __init__(self, declaration, groups):
        self.anchor = (declaration.anchor.file, declaration.anchor.variable_id)
        self.objects = {}
        self.observations = {}
        self.aliases = {}
        self.original_keys = {}
        for source in declaration.inputs:
            for vid in source.variable_ids:
                key = (source.file, vid)
                self.objects[key] = groups[source.file][vid]
                self.observations[key] = lookup = defaultdict(list)
                for rows in self.objects[key].values():
                    for row in rows:
                        if row.observation_id:
                            lookup[row.observation_id].append(row)
            if not source.fields:
                continue  # Installed measurements already use their native identities.
            for field, vid in zip(source.fields, source.variable_ids, strict=True):
                key = (source.file, vid)
                self.aliases[source.file, field.field] = key
                self.original_keys[key] = source.object_mapping

    def resolve(self, value):
        declared = {}
        for use in value.sources:
            source = (use.file, use.variable_id)
            key = self.aliases.get(source, source)
            if key not in self.objects or key in declared:
                raise InvalidInputError(
                    f"Unknown or repeated measurement input {source!r} for {value.object_key}"
                )
            declared[key] = use
        records, bindings = {}, []
        for key, by_object in self.objects.items():
            file, vid = key
            entries = records.setdefault(vid, [])
            domain = key == self.anchor
            anchor_rows = by_object[value.object_key] if domain else []
            use = declared.get(key)
            rows = []
            if use and use.scope == "records":
                for oid in use.observation_ids:
                    matches = self.observations[key].get(oid, ())
                    if len(matches) != 1:
                        raise InvalidInputError(
                            f"Observation {oid!r} is absent or ambiguous in {file!r}, {vid!r}"
                        )
                    rows.extend(matches)
                for raw in use.object_keys:
                    obj = self.original_keys.get(key, {}).get(raw, raw)
                    matches = by_object.get(obj)
                    if not matches:
                        raise InvalidInputError(f"Object {raw!r} not in frozen {file!r}, {vid!r}")
                    rows.extend(matches)
            # Host-verified membership does not prove which records the algorithm used.
            binding = {
                "file": file,
                "variable_id": vid,
                "scope": use.scope if use else ("anchor" if domain else "unspecified"),
                "declared": use is not None,
            }
            if domain:
                binding["anchor_indices"] = list(
                    range(len(entries), len(entries) + len(anchor_rows))
                )
            index = {}
            for row in [*anchor_rows, *rows]:
                if id(row) not in index:
                    index[id(row)] = len(entries)
                    entries.append(direct_input_record(row))
            if rows:
                binding["record_indices"] = [index[id(row)] for row in rows]
            bindings.append(binding)
        return {"inputs": records, "origins": bindings}
