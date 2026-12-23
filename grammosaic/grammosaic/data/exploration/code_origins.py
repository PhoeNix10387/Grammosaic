"""Resolve an author's per-value contribution declarations against frozen inputs."""

from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field, StrictInt, model_validator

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
    record_keys: list[str | StrictInt] = Field(default_factory=list)
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def selector(self):
        selectors = [self.observation_ids, self.object_keys, self.record_keys, self.row_indices]
        if sum(map(bool, selectors)) != int(self.scope == "records"):
            raise ValueError(
                "Select by observation_ids, object_keys, record_keys or row_indices, "
                "or name a whole table or unused input"
            )
        keys = next((items for items in selectors if items), [])
        if len(keys) != len(set(keys)) or any(isinstance(k, str) and not k.strip() for k in keys):
            raise ValueError("Record selectors must be unique and nonempty within each source")
        return self


class ValueOrigins:
    """Keep the object anchor separate from declared contributions to each value."""

    def __init__(self, declaration, groups):
        self.anchor = (declaration.anchor.file, declaration.anchor.variable_id)
        self.objects = {}
        self.aliases = {}
        self.lookups = {}
        self.external = {}
        for source in declaration.inputs:
            for vid in source.variable_ids:
                key = (source.file, vid)
                self.objects[key] = groups[source.file][vid]
            if not source.fields:
                continue  # Installed measurements already use their native identities.
            for field, vid in zip(source.fields, source.variable_ids, strict=True):
                key = (source.file, vid)
                self.aliases[source.file, field.field] = key
                self.external[key] = source

    def _index(self, key, selector):
        """Index only the selectors actually used, in the source's own key space."""
        if (key, selector) in self.lookups:
            return self.lookups[key, selector]
        source = self.external.get(key)
        if selector == "object_keys" and not source:
            return self.objects[key]
        if selector == "record_keys" and not (source and source.record_key):
            raise InvalidInputError("Name the record_key column or select mounted row_indices")
        if selector == "row_indices" and not source:
            raise InvalidInputError("Use observation_ids for an installed measurement")
        lookup = defaultdict(list)
        for rows in self.objects[key].values():
            for row in rows:
                raw = row.raw_record or {}
                if selector == "observation_ids":
                    value = row.observation_id
                elif selector == "row_indices":
                    value = raw.get("mount_index", row.ordinal - 1)
                elif selector == "record_keys":
                    value = raw.get("record_id")
                else:
                    value = raw["record"].get(source.object_key)
                if type(value) in (str, int):
                    lookup[value].append(row)
        self.lookups[key, selector] = lookup
        return lookup

    def _selected(self, key, use):
        for selector in ("observation_ids", "object_keys", "record_keys", "row_indices"):
            values = getattr(use, selector)
            if not values:
                continue
            lookup = self._index(key, selector)
            for value in values:
                matches = lookup.get(value)
                if not matches or (selector != "object_keys" and len(matches) > 1):
                    raise InvalidInputError(
                        f"{selector} entry {value!r} is absent or ambiguous in {key[0]!r}, "
                        f"{use.variable_id!r}. Select exact frozen records."
                    )
                yield from matches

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
            rows = list(self._selected(key, use)) if use and use.scope == "records" else []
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
