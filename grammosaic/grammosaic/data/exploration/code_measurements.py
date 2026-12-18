"""Validate declared code measurements against the actual saved input population."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from grammosaic.data.exploration.code_origins import ValueOrigins, ValueSource
from grammosaic.data.exploration.types import (
    CodeInputProvenance,
    CodeMeasurementAnchor,
    CodeMeasurementCoverage,
    CodeMeasurementInput,
    CodeMethod,
    ObservationPopulation,
    StoredTransformCommand,
    TransformProduct,
)
from grammosaic.data.measurements.derived import (
    derived_definition,
    derived_interpretation,
    derived_observation,
)
from grammosaic.data.measurements.models import Category, ValueDomain
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model


class CodeMeasurementCategory(Model):
    code: str = Field(min_length=1, strict=True)
    label: str = Field(min_length=1, strict=True)


class CodeMeasurementValue(Model):
    object_key: str = Field(min_length=1, strict=True)
    value: float | str | None
    reason: str | None = None
    sources: list[ValueSource] = Field(default_factory=list)

    @field_validator("value", mode="before")
    @classmethod
    def strict_value(cls, value):
        if (
            value is not None
            and not isinstance(value, str)
            and (
                isinstance(value, bool)
                or not isinstance(value, (float, int))
                or not isfinite(value)
            )
        ):
            raise ValueError("Values must be finite numbers, category strings or null")
        return value

    @model_validator(mode="after")
    def missing_reason(self):
        if self.value is None and (self.reason is None or not self.reason.strip()):
            raise ValueError("A null measurement requires an explicit reason")
        return self


class CodeMeasurement(Model):
    inputs: list[CodeMeasurementInput] = Field(min_length=1)
    anchor: CodeMeasurementAnchor | None = None
    object_source: dict[str, str] | None = None
    coverage: CodeMeasurementCoverage = "full"
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    declared_type: Literal["continuous", "nominal", "ordinal"]
    unit: str | None = None
    categories: list[CodeMeasurementCategory] = Field(default_factory=list)
    category_order: list[str] | None = None
    values: list[CodeMeasurementValue] = Field(min_length=1)
    # These are code-author declarations, not facts inferred from output rows.
    estimation_status: Literal["estimated", "not_applicable", "not_declared"] = "not_declared"
    fixed_parameters: dict[str, Any] | None = None
    estimation_members: list[str] | None = None
    application_members: list[str] | None = None

    @model_validator(mode="after")
    def declaration(self):
        files = {source.file: source.variable_ids for source in self.inputs}
        if len(files) != len(self.inputs) or any(not name.strip() for name in files):
            raise ValueError("Input file names must be nonempty and unique")
        for ids in files.values():
            if len(set(ids)) != len(ids) or any(not v.strip() for v in ids):
                raise ValueError("Input variable identities must be nonempty and unique per file")
        if self.anchor is None:
            if self.object_source is None or set(self.object_source) != {"file", "field"}:
                raise ValueError("External output requires object_source with file and field")
            source = next((s for s in self.inputs if s.file == self.object_source["file"]), None)
            if source is None or self.object_source["field"] not in {
                f.field for f in source.fields
            }:
                raise ValueError("Object source must identify an actual declared external field")
        elif self.object_source is not None:
            raise ValueError("Declare either an existing anchor or an external object source")
        elif self.anchor.variable_id not in files.get(self.anchor.file, []):
            raise ValueError("Output anchor must identify a declared variable in its named file")
        if not self.name.strip() or not self.description.strip():
            raise ValueError("Name and description must be nonempty")
        for members in (self.estimation_members, self.application_members):
            if members is not None and (
                len(set(members)) != len(members) or any(not key.strip() for key in members)
            ):
                raise ValueError("Declared members must have nonempty unique object keys")
        if self.estimation_status != "estimated" and self.estimation_members is not None:
            raise ValueError("Estimation members require estimated status")
        if any(not c.code.strip() or not c.label.strip() for c in self.categories):
            raise ValueError("Category codes and scientific labels must be nonempty")
        codes = [c.code for c in self.categories]
        if len(set(codes)) != len(codes):
            raise ValueError("Category codes must be unique")
        if self.category_order is not None and (
            self.declared_type != "ordinal"
            or len(self.category_order) != len(codes)
            or set(self.category_order) != set(codes)
        ):
            raise ValueError(
                "Explicit category order requires an exact ordinal category permutation"
            )
        if self.declared_type == "continuous":
            if codes or any(isinstance(v.value, str) for v in self.values):
                raise ValueError(
                    "Continuous measurements require numerical values and no categories"
                )
        elif not codes or any(v.value is not None and v.value not in codes for v in self.values):
            raise ValueError("Categorical measurements require exact declared category strings")
        keys = [v.object_key for v in self.values]
        if len(set(keys)) != len(keys):
            raise ValueError("Measurement object keys must be unique")
        return self


@dataclass(frozen=True)
class FrozenCodePopulation:
    population: ObservationPopulation
    kind: Literal["materials", "observations", "upload", "artifact"]
    sha256: str
    material_ids: tuple[str, ...] = ()
    file_provenance: dict | None = None


def build_code_measurement(
    declaration,
    inputs,
    *,
    variable_id,
    run_id,
    artifact_name,
    artifact_sha256,
    products=None,
    research_id=None,
) -> TransformProduct:
    """Materialize saved values without rerunning code or reading changed sources."""
    declaration = CodeMeasurement.model_validate(declaration)
    products = products or {}
    anchor = declaration.anchor
    if set(inputs) != {source.file for source in declaration.inputs}:
        raise InvalidInputError("Code measurement requires its declared frozen populations")
    population = inputs[anchor.file].population
    ids = list(dict.fromkeys(v for source in declaration.inputs for v in source.variable_ids))
    provenance = []
    groups = {}
    definitions, readings = {}, {}
    for source in declaration.inputs:
        frozen = inputs[source.file]
        actual = frozen.population
        if actual.read_assets_id != population.read_assets_id:
            raise InvalidInputError("Code inputs must use the same read asset snapshot")
        requested = set(source.variable_ids)
        for identifier in requested:
            columns = [v for v in actual.variables if v.variable_id == identifier]
            if len(columns) > 1:
                raise InvalidInputError(
                    f"Measurement registration needs one adopted column for {identifier} in "
                    f"{source.file}. Export the chosen material to its own input file; "
                    "parallel columns remain available for code analysis."
                )
        variables = {v.variable_id: v for v in actual.variables}
        if not requested <= variables.keys():
            raise InvalidInputError("Code measurement inputs must exist in their named populations")
        for identifier in source.variable_ids:
            variable = variables[identifier]
            measurement = variable.measurement
            if measurement is None:
                raise InvalidInputError("Frozen code input lacks an exact measurement definition")
            selected = variable.adopted_interpretations or [variable.interpretation]
            selected = [value for value in selected if value is not None]
            if identifier in definitions and (
                content_reference(definitions[identifier]) != content_reference(measurement)
                or [content_reference(value) for value in readings[identifier]]
                != [content_reference(value) for value in selected]
            ):
                raise InvalidInputError(
                    "Named code files disagree on an input measurement or reading"
                )
            definitions[identifier], readings[identifier] = measurement, selected
        if source.file == anchor.file:
            original = variables[anchor.variable_id].measurement
        file_groups = defaultdict(lambda: defaultdict(list))
        for row in actual.observations:
            if row.variable_id in requested and not row.outside_measurement_scope:
                file_groups[row.variable_id][row.object_key].append(row)
        groups[source.file] = file_groups
        provenance.append(
            CodeInputProvenance(
                **source.model_dump(),
                kind=frozen.kind,
                sha256=frozen.sha256,
                read_assets_id=actual.read_assets_id,
                query=actual.query,
                material_ids=list(frozen.material_ids),
                file_provenance=frozen.file_provenance or {},
            )
        )
    anchor_rows = groups[anchor.file][anchor.variable_id]
    keys = set(anchor_rows)
    declared_keys = {v.object_key for v in declaration.values}
    if declared_keys - keys:
        raise InvalidInputError("Code values must use original object keys from the output anchor")
    if declaration.coverage == "full" and declared_keys != keys:
        raise InvalidInputError(
            "Full code coverage requires a value or explicit null for every anchor object"
        )
    input_keys = {
        key
        for file_groups in groups.values()
        for variable_groups in file_groups.values()
        for key in variable_groups
    }
    for members in (declaration.estimation_members, declaration.application_members):
        if members is not None and not set(members) <= input_keys:
            raise InvalidInputError("Declared members must identify objects in the frozen inputs")
    science_facts = {
        "basis": "code_author_declaration",
        "membership_check": "object_keys_in_declared_frozen_inputs",
        "estimation_status": declaration.estimation_status,
        "fixed_parameters": declaration.fixed_parameters,
        "estimation_member_count": (
            len(declaration.estimation_members)
            if declaration.estimation_members is not None
            else None
        ),
        "application_member_count": (
            len(declaration.application_members)
            if declaration.application_members is not None
            else None
        ),
    }
    if not variable_id.strip() or variable_id in definitions or variable_id in products:
        raise InvalidInputError("Code output requires its own new measurement identity")
    definition = derived_definition(
        identifier=variable_id,
        name=declaration.name,
        description=declaration.description,
        anchor=original,
        domain=ValueDomain(
            datatype="decimal" if declaration.declared_type == "continuous" else "string",
            declared_scale=declaration.declared_type,
            unit=declaration.unit,
            categories=[Category(code=c.code, label=c.label) for c in declaration.categories],
            category_order=declaration.category_order,
        ),
        inputs=list(definitions.values()),
        input_interpretations=readings,
        execution_ref=run_id,
        operation="code",
        parameters={
            "artifact_name": artifact_name,
            "artifact_sha256": artifact_sha256,
            "anchor": anchor.model_dump(mode="json"),
            "coverage": declaration.coverage,
            "science_facts": science_facts,
        },
        research_id=research_id,
    )
    outputs = []
    origins = ValueOrigins(declaration, groups)
    for value in declaration.values:
        row = anchor_rows[value.object_key][0].model_copy(deep=True)
        row.variable_id = variable_id
        row.observation_id = "derived:" + value.object_key
        row.ordinal = None
        row.value_present = value.value is not None
        row.value = value.value
        row.raw_value = value.value
        row.raw_code = value.value if declaration.declared_type != "continuous" else None
        row.status = "usable" if value.value is not None else "transform_undefined"
        row.transform_reason = value.reason
        row.unit_observation_count = 1
        row.unit_usable = value.value is not None
        row.raw_record = origins.resolve(value)
        outputs.append(
            derived_observation(row, categorical=declaration.declared_type != "continuous")
        )
    method = CodeMethod(
        run_id=run_id,
        artifact_name=artifact_name,
        artifact_sha256=artifact_sha256,
        input_file=anchor.file,
        inputs=provenance,
        anchor=anchor,
        coverage=declaration.coverage,
    )
    return TransformProduct(
        variable_id=variable_id,
        source_variable_ids=list(
            dict.fromkeys(
                s
                for v in [anchor.variable_id, *ids]
                for s in (products[v].source_variable_ids if v in products else [v])
            )
        ),
        input_variable_ids=ids,
        read_assets_id=population.read_assets_id,
        definition=definition,
        interpretation=derived_interpretation(definition),
        input_definitions=list(definitions.values()),
        input_interpretations=readings,
        command=StoredTransformCommand(
            input_variable_ids=ids,
            method=method,
            name=declaration.name,
            scope=population.query,
            output_variable_id=variable_id,
        ),
        fixed_parameters=declaration.fixed_parameters,
        estimation_status=declaration.estimation_status,
        estimation_members=declaration.estimation_members,
        application_members=declaration.application_members,
        operation_chain=[
            {
                "input_variable_ids": ids,
                "method": method.model_dump(mode="json"),
                "parameters": science_facts,
            },
        ],
        counts=dict(Counter(r.status for r in outputs)),
        observations=outputs,
    )


def external_population(
    source,
    data,
    *,
    sha256,
    kind,
    file_format,
    read_assets_id,
    objects,
    classification_nodes=(),
    file_provenance=None,
    anchor_population=None,
):
    """Read actual frozen records, never scientific facts supplied by output rows."""
    import csv
    import hashlib
    import io
    import json
    from zipfile import BadZipFile

    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    from grammosaic.data.exploration.measurement_reading import observation_status
    from grammosaic.data.exploration.transforms import coverage
    from grammosaic.data.exploration.types import (
        ExplorationClassificationTopology,
        ExplorationObservation,
        ExplorationQuery,
        ExplorationVariable,
    )
    from grammosaic.data.measurements.models import (
        MeasurementDefinition,
        SourceBinding,
        SourceIdentity,
    )
    from grammosaic.data.measurements.semantics import code_key, default_interpretation
    from grammosaic.data.sources.record_files import delimited_rows, read_record_json, text_encoding

    try:
        selected_sheet = None
        if source.sheet is not None and file_format != "xlsx":
            raise ValueError("A sheet may only be selected for an XLSX input")
        if file_format in {"csv", "tsv"}:
            reader = delimited_rows(data, file_format)
            headers = next(reader, [])
            if (
                not headers
                or not all(value.strip() for value in headers)
                or len(headers) != len(set(headers))
            ):
                raise ValueError("Delimited input requires unique field names")
            records = []
            for row in reader:
                if not row:
                    continue
                if len(row) != len(headers):
                    raise ValueError(
                        f"Line {reader.line_num} has {len(row)} cells for {len(headers)} columns"
                    )
                records.append(dict(zip(headers, row, strict=True)))
        elif file_format == "xlsx":
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
            try:
                selected_sheet = source.sheet or workbook.sheetnames[0]
                if selected_sheet not in workbook.sheetnames:
                    raise ValueError("Selected XLSX sheet does not exist")
                rows = workbook[selected_sheet].iter_rows(values_only=True)
                headers = next(rows, ())
                if (
                    not headers
                    or any(not isinstance(h, str) or not h.strip() for h in headers)
                    or len(headers) != len(set(headers))
                ):
                    raise ValueError("XLSX requires unique nonempty string field names")
                records = [dict(zip(headers, row, strict=True)) for row in rows]
            finally:
                workbook.close()
        elif file_format == "json":
            records = read_record_json(data)
        else:
            raise ValueError("External measurement inputs require CSV, TSV, XLSX or JSON records")
        file_provenance = {**(file_provenance or {}), "format": file_format}
        if file_format in {"csv", "tsv"}:
            file_provenance["encoding"] = text_encoding(data)
        if selected_sheet is not None:
            file_provenance["sheet"] = selected_sheet
        original_file = {}
        if upload_id := file_provenance.get("upload", {}).get("id"):
            original_file["file_id"] = upload_id
        elif file_provenance.get("run_id") and file_provenance.get("artifact", {}).get("name"):
            original_file = {
                "run_id": file_provenance["run_id"],
                "artifact_name": file_provenance["artifact"]["name"],
            }
        if (
            not isinstance(records, list)
            or not records
            or any(not isinstance(r, dict) for r in records)
        ):
            raise ValueError("External measurement input requires nonempty record objects")
        required = {source.object_key, *(f.field for f in source.fields)}
        if any(not required <= row.keys() for row in records):
            raise ValueError("Declared input fields must exist in every frozen record")
        raw_keys = [r[source.object_key] for r in records]
        if any(not isinstance(key, str) or not key.strip() for key in raw_keys):
            raise ValueError("Object keys must be nonempty strings in the original file")
        if len(set(raw_keys)) != len(raw_keys):
            raise ValueError("External object keys must be unique; aggregate explicitly in code")
        object_kind = source.object_kind
        if object_kind == "external" and anchor_population is not None:
            kinds = {v.measurement.object_kind for v in anchor_population.variables}
            anchor_keys = {
                r.object_key
                for r in anchor_population.observations
                if not r.outside_measurement_scope
            }
            if len(kinds) != 1 or not kinds <= {"language", "society"}:
                raise ValueError("Output object axis requires one language or society population")
            if not set(raw_keys) <= anchor_keys:
                raise ValueError("Output table keys do not belong to the frozen anchor population")
            if source.object_mapping:
                raise ValueError("Declare mapped domain objects instead of external objects")
            object_kind = next(iter(kinds))
            mapping = {key: key for key in raw_keys}
        elif object_kind == "external":
            if source.object_mapping:
                raise ValueError("External objects do not accept domain object mappings")
            mapping = {
                key: "external:" + hashlib.sha256((sha256 + ":" + key).encode()).hexdigest()
                for key in raw_keys
            }
        else:
            mapping = source.object_mapping or {key: key for key in raw_keys}
            if set(mapping) != set(raw_keys):
                raise ValueError(
                    "Domain object mapping must cover every original object key exactly"
                )
        if object_kind != "external":
            if len(set(mapping.values())) != len(mapping):
                raise ValueError("Domain object mapping must be one-to-one; aggregate explicitly")
            for target in mapping.values():
                obj = objects.get(target)
                if obj is None or (obj["source"] == "dplace") != (object_kind == "society"):
                    raise ValueError(
                        "Object mapping must name existing objects of the declared kind"
                    )
        nodes = {node["glottocode"]: node for node in classification_nodes}
        key_mapping = {key: mapped for key, mapped in mapping.items() if key != mapped}
        observations, variables, identifiers = [], [], []
        for field in source.fields:
            identifier = (
                "uploaded:"
                + sha256
                + ":"
                + hashlib.sha256(
                    json.dumps(
                        {
                            "original": original_file,
                            "format": file_format,
                            "sheet": selected_sheet,
                            "key": source.object_key,
                            "kind": object_kind,
                            "mapping": key_mapping,
                            "field": field.model_dump(mode="json"),
                        },
                        sort_keys=True,
                    ).encode()
                ).hexdigest()
            )
            identifiers.append(identifier)
            domain = ValueDomain(
                datatype="decimal" if field.declared_type == "continuous" else "string",
                declared_scale=field.declared_type,
                unit=field.unit,
                categories=field.categories,
                category_order=field.category_order,
                missing_markers=field.missing_markers,
            )
            if field.declared_type == "continuous" and field.categories:
                raise ValueError("Continuous input fields cannot declare categories")
            if field.declared_type != "continuous" and not field.categories:
                raise ValueError("Categorical input fields require explicit categories")
            definition = MeasurementDefinition(
                id=identifier,
                name=field.field,
                definition=field.definition or "Explicit frozen external file field",
                object_kind=object_kind,
                observation_unit={
                    "language": "original_language_record",
                    "society": "original_society_record",
                    "external": "external_record",
                }[object_kind],
                value_domain=domain,
                bindings=[
                    SourceBinding(
                        source=SourceIdentity(source="uploaded", version=sha256),
                        table=selected_sheet or "records",
                        object_fields=[source.object_key],
                        object_table=selected_sheet or "records",
                        object_key_fields=[source.object_key],
                        value_path=[field.field],
                    )
                ],
            )
            reading = default_interpretation(definition)
            categories = {code_key(rule.code): rule for rule in reading.category_rules}
            markers = {code_key(marker) for marker in field.missing_markers}
            if categories.keys() & markers:
                raise ValueError(
                    "Declare a special code either in categories or in missing_markers, not both"
                )
            field_rows = []
            for ordinal, (record, raw_key) in enumerate(zip(records, raw_keys, strict=True), 1):
                raw = record[field.field]
                value = raw
                semantic, support = "substantive", "project_interpreted"
                reason = "Explicit external field declaration"
                if raw is None or raw == "":
                    value = None
                    semantic = "source_missing"
                    reason = "Empty external field"
                elif markers and code_key(raw) in markers:
                    value = None
                    semantic = "source_missing"
                    reason = "Declared missing marker in this version of the uploaded field"
                elif field.declared_type == "continuous":
                    if isinstance(raw, bool):
                        raise ValueError("Boolean values are not continuous measurements")
                    value = float(raw)
                    if not isfinite(value):
                        raise ValueError("Continuous fields require finite numeric values")
                else:
                    rule = categories.get(code_key(raw))
                    if rule is None:
                        raise ValueError("Original categories must match explicit category codes")
                    semantic, support, reason = rule.semantic, rule.support, rule.basis
                    if semantic != "substantive":
                        value = None
                obj = objects.get(mapping[raw_key], {})
                code = obj.get("glottocode") or None
                node = nodes.get(code)
                path = [*node["ancestors"], code] if node else []
                geo = obj.get("geography") or {}
                field_rows.append(
                    ExplorationObservation(
                        variable_id=identifier,
                        unit=definition.observation_unit,
                        object_id=obj.get("source_id", raw_key),
                        object_key=mapping[raw_key],
                        name=obj.get("name"),
                        glottocode=code,
                        family_root=path[0] if path else None,
                        family_name=nodes[path[0]]["name"] if path else None,
                        latitude=geo.get("latitude"),
                        longitude=geo.get("longitude"),
                        society_area=geo.get("area"),
                        value=value,
                        status=observation_status(value, semantic),
                        unit_observation_count=1,
                        unit_usable=value is not None,
                        source="uploaded",
                        source_version=sha256,
                        classification_status="available" if node else "not_matched",
                        observation_id=identifier + ":" + str(ordinal),
                        ordinal=ordinal,
                        value_present=True,
                        raw_value=raw,
                        raw_code=raw if field.declared_type != "continuous" else None,
                        raw_record={
                            "file": source.file,
                            **original_file,
                            "sha256": sha256,
                            "ordinal": ordinal,
                            "record": record,
                            **(
                                {"sheet": selected_sheet, "worksheet_row": ordinal + 1}
                                if selected_sheet is not None
                                else {}
                            ),
                            "object_mapping": {raw_key: mapping[raw_key]},
                        },
                        physical_state="null" if raw is None or raw == "" else "present",
                        semantic=semantic,
                        support=support,
                        semantic_reason=reason,
                    )
                )
            observations.extend(field_rows)
            variables.append(
                ExplorationVariable(
                    variable_id=identifier,
                    unit=definition.observation_unit,
                    measurement=definition,
                    interpretation=reading,
                    collection_id=None,
                    population_basis="frozen_external_file",
                    distribution_kind=field.declared_type,
                    coverage=coverage(field_rows),
                )
            )
        population = ObservationPopulation(
            read_assets_id=read_assets_id,
            query=ExplorationQuery(variables=identifiers),
            scope_basis="frozen_external_file",
            variables=variables,
            observations=observations,
            conditions=[],
            topology=ExplorationClassificationTopology(
                read_assets_id=read_assets_id,
                glottolog_source=None,
                glottolog_table_content_id=None,
                language_count=0,
                unknown_language_count=0,
                nodes=[],
                edges=[],
                display_root_ids=[],
                missing_node_ids=[],
                languages=[],
            ),
        )
        return (
            FrozenCodePopulation(population, kind, sha256, file_provenance=file_provenance),
            identifiers,
            mapping,
        )
    except (
        csv.Error,
        ValueError,
        TypeError,
        UnicodeDecodeError,
        BadZipFile,
        InvalidFileException,
        KeyError,
        IndexError,
        SyntaxError,
    ) as error:
        raise InvalidInputError("Invalid external measurement input: " + str(error)) from error
