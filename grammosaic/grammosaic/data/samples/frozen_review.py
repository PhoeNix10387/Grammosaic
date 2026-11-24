"""Current single-wide reader entry and common immutable domain reads."""

from pathlib import Path

from grammosaic.data.samples.frozen_groups import group_options
from grammosaic.data.samples.frozen_review_types import (
    CodeOption,
    PreparationOptions,
    RequestIntent,
)


def pointer_part(value):
    return str(value).replace("~", "~0").replace("/", "~1")


class FrozenPreparationReader:
    @classmethod
    def open(
        cls,
        source_directory,
        catalog_path,
        *,
        expected_preparation_id,
        request_intent=None,
    ):
        from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader

        intent = (
            RequestIntent.model_validate(request_intent) if request_intent is not None else None
        )
        reader = AnalysisWideReader.open(
            Path(source_directory),
            catalog_path,
            expected_preparation_id=expected_preparation_id,
        )
        if intent is not None:
            reader._binding.request = intent
        return reader

    def check(self):
        if self._guard is not None:
            self._guard.check()
        self.catalog.check()

    def binding(self):
        self.check()
        return self._binding.model_copy(deep=True)

    def _require_binding(self):
        self.check()
        if self._binding.state != "verified":
            raise ValueError("Original single-wide binding is not verified")

    def catalog_contexts(self):
        self.check()
        return self._contexts

    def location(self, pointer, *, catalog=False):
        from grammosaic.data.samples.frozen_review_types import FrozenLocation

        return FrozenLocation(
            source_preparation_id=self.source.id,
            catalog_context_id=self.catalog.id if catalog else None,
            artifact="catalog" if catalog else "preparation",
            pointer=pointer,
        )

    def options(self, variable_ids):
        self._require_binding()
        if len(set(variable_ids)) != len(variable_ids) or any(
            v not in self._variables for v in variable_ids
        ):
            raise ValueError("Unknown or duplicate preparation variable")
        codes = []
        for vid in variable_ids:
            card = self._variables[vid].description
            from grammosaic.data.samples.measurement_metadata import (
                category_metadata,
                category_pointer,
            )

            for ci, code in enumerate(
                category_metadata(card, self._variables[vid].interpretations)
            ):
                codes.append(
                    CodeOption(
                        variable_id=vid,
                        code_id=code["code_id"],
                        label=code["label"],
                        definition=code["definition"],
                        semantic=code["semantic"],
                        source=self.location(
                            f"/measurements/{pointer_part(vid)}/{category_pointer(card, ci)}"
                        ),
                    )
                )
        return PreparationOptions(
            binding=self.binding(),
            codes=codes,
            groups=group_options(
                self._contexts,
                (o.object_key for o in self.source.population.languages),
                (o.object_key for o in self.source.population.societies),
            ),
            conditions=[
                "binary_language_y_explicit_substantive_codes",
                "nominal_ordinal_continuous_society_x_additive_terms",
                "wide-additive-binary-relationship-v3:reference_optional_display_only",
                "parameters_explicit_no_defaults",
            ],
        )


class RetainedPreparationReader:
    """Read historical bytes without inventing adoption snapshots or model eligibility.

    This deliberately does not implement FrozenPreparationReader's model-facing
    interface. Saved model inputs/results retain their own scientific bindings.
    """

    @classmethod
    def open(cls, directory, *, expected_preparation_id):
        import csv
        import json

        from grammosaic.data.samples.readable_store import _decode
        from grammosaic.data.samples.readable_types import ReadableColumn, ReadableTable
        from grammosaic.data.samples.readable_utils import key
        from grammosaic.data.sources.frozen import FrozenFiles, digest, identity

        directory = Path(directory)
        manifest_path = directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        version = manifest.get("version")
        if version not in {"analysis-wide-preparation-v1", "union-variable-preparation-v5"}:
            raise ValueError("Unsupported retained preparation format")
        if manifest.get("id") != expected_preparation_id:
            raise ValueError("Retained preparation identity differs")
        if set(manifest.get("files", {})) != {"preparation.json", "wide.csv"}:
            raise ValueError("Retained artifact set differs")
        guard = FrozenFiles(
            {
                manifest_path: digest(manifest_path),
                **{directory / name: checksum for name, checksum in manifest["files"].items()},
            }
        )
        payload = json.loads((directory / "preparation.json").read_text())
        if payload.get("id") != expected_preparation_id or payload.get("version") != version:
            raise ValueError("Retained header identity differs")
        original = {name: value for name, value in payload.items() if name != "id"}
        if version == "analysis-wide-preparation-v1":
            if any(
                name in payload for name in ("measurements", "interpretations", "execution_input")
            ):
                raise ValueError(
                    "Use the adopted wide reader for preparations with adoption snapshots"
                )
            columns = [ReadableColumn.model_validate(column) for column in payload["columns"]]
            with (directory / "wide.csv").open(newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                if reader.fieldnames != [column.name for column in columns]:
                    raise ValueError("Retained CSV columns differ")
                rows = []
                for row in reader:
                    if set(row) != set(reader.fieldnames) or any(v is None for v in row.values()):
                        raise ValueError("Retained CSV row width differs")
                    rows.append({c.name: _decode(row[c.name], c.datatype) for c in columns})
            table = ReadableTable(columns=columns, rows=rows)
            if key(version, original, table.rows) != expected_preparation_id:
                raise ValueError("Retained wide content identity differs")
        else:
            if identity(original) != expected_preparation_id:
                raise ValueError("Retained union content identity differs")
            rows = payload["rows"]
        result = cls()
        result.directory, result.id, result.version = directory, expected_preparation_id, version
        result._payload, result._rows, result._guard = payload, rows, guard
        result.check()
        return result

    def check(self):
        self._guard.check()

    def schema(self):
        from copy import deepcopy

        self.check()
        return {
            "preparation_id": self.id,
            "version": self.version,
            "retained_only": True,
            "columns": deepcopy(self._payload["columns"]),
            "adoption_snapshots_available": False,
        }

    def page(self, *, offset=0, limit=50):
        from copy import deepcopy

        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Nonnegative offset and limit 1..500 required")
        self.check()
        rows = deepcopy(self._rows[offset : offset + limit])
        return {
            "preparation_id": self.id,
            "total": len(self._rows),
            "offset": offset,
            "limit": limit,
            "rows": rows,
            "next_offset": offset + len(rows) if offset + len(rows) < len(self._rows) else None,
        }

    def export_csv(self):
        self.check()
        result = (self.directory / "wide.csv").read_text()
        self.check()
        return result

    def read_location(self, pointer):
        from copy import deepcopy

        self.check()
        if not isinstance(pointer, str) or not pointer.startswith("/"):
            raise ValueError("Original preparation JSON pointer required")
        value = self._payload
        for part in pointer[1:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            value = value[int(part)] if isinstance(value, list) else value[part]
        self.check()
        return deepcopy(value)
