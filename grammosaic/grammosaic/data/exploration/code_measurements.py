"""Validate declared code measurements against the actual saved input population."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from grammosaic.data.exploration.code_origins import ValueOrigins, ValueSource
from grammosaic.data.exploration.source_checks import input_checks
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
            if members and any(not key.strip() for key in members):
                raise ValueError("Declared members must have nonempty object keys")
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
        return self


@dataclass(frozen=True)
class FrozenCodePopulation:
    population: ObservationPopulation
    kind: Literal["materials", "observations", "upload", "artifact", "knowledge"]
    sha256: str
    material_ids: tuple[str, ...] = ()
    file_provenance: dict | None = None


def _resolve_subjects(declaration, mapping, bound):
    """Resolve raw file keys before testing uniqueness on the actual output axis."""

    def subject(value):
        if value in mapping:
            return mapping[value]
        if value in bound:
            return value
        raise InvalidInputError("输出值和成员必须引用原表已对应的对象。")

    updates = {
        "values": [
            value.model_copy(update={"object_key": subject(value.object_key)})
            for value in declaration.values
        ]
    }
    for field in ("estimation_members", "application_members"):
        if (members := getattr(declaration, field)) is not None:
            updates[field] = [subject(key) for key in members]
    return declaration.model_copy(update=updates)


def build_code_measurement(
    declaration,
    inputs,
    *,
    variable_id,
    run_id,
    artifact_name,
    artifact_sha256,
    product_sources: dict[str, list[str]] | None = None,
    research_id=None,
) -> TransformProduct:
    """Materialize saved values without rerunning code or reading changed sources."""
    declaration = CodeMeasurement.model_validate(declaration)
    product_sources = product_sources or {}
    anchor = declaration.anchor
    if set(inputs) != {source.file for source in declaration.inputs}:
        raise InvalidInputError("Code measurement requires its declared frozen populations")
    population = inputs[anchor.file].population
    ids = list(dict.fromkeys(v for source in declaration.inputs for v in source.variable_ids))
    provenance = []
    checks = []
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
            if measurement.derivation is not None and not product_sources.get(identifier):
                raise InvalidInputError("Missing sources for saved derived input: " + identifier)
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
        checks.extend(input_checks(actual, source=source, code=declaration))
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
    anchor_input = next(item for item in declaration.inputs if item.file == anchor.file)
    keys = set(anchor_rows)
    if anchor_input.fields:
        if original.object_kind not in {"language", "society"}:
            raise InvalidInputError(
                "保存为研究变量须明确语言或社会对象。可将原表作为辅助输入，并另指明输出对象。"
            )
        bound = set(anchor_input.object_mapping.values())
        if declaration.coverage == "full" and keys - bound:
            raise InvalidInputError(
                "原表有未对应的记录。如只为已对应的对象保存测量，请使用 coverage=subset。"
            )
        keys &= bound
        declaration = _resolve_subjects(declaration, anchor_input.object_mapping, bound)
    declared_keys = {v.object_key for v in declaration.values}
    if len(declared_keys) != len(declaration.values):
        raise InvalidInputError(
            "同一个对象有多个输出值。请在代码中明确如何归并，或保留逐行结果表。"
            "本次运行和其他产物仍可使用。"
        )
    if declared_keys - keys:
        raise InvalidInputError("Code values must use original object keys from the output anchor")
    if declaration.coverage == "full" and declared_keys != keys:
        raise InvalidInputError(
            "Full code coverage requires a value or explicit null for every anchor object"
        )
    if declaration.estimation_members or declaration.application_members:
        input_keys = {
            key
            for file_groups in groups.values()
            for variable_groups in file_groups.values()
            for key in variable_groups
        }
        for members in (declaration.estimation_members, declaration.application_members):
            if members and (len(set(members)) != len(members) or not set(members) <= input_keys):
                raise InvalidInputError(
                    "Declared members must identify distinct objects in the frozen inputs"
                )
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
    if not variable_id.strip() or variable_id in definitions or variable_id in product_sources:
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
        # Reuse the verified subject coordinates. All original observations remain
        # separately linked by ValueOrigins. Only the author supplies the output value.
        row = anchor_rows[value.object_key][0].model_copy()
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
        input_checks=checks,
        variable_id=variable_id,
        source_variable_ids=list(
            dict.fromkeys(
                s
                for v in [anchor.variable_id, *ids]
                for s in product_sources.get(v, [v])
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


def _external_subjects(source, records, anchor_population, table_id):
    """Interpret a subject column independently of the identity of each record."""
    from grammosaic.data.samples.identity import key

    kind = source.object_kind or "external"
    subjects = (
        {record.get(source.object_key) for record in records.values()}
        if source.object_key
        else set()
    )
    if any(value is not None and not isinstance(value, str) for value in subjects):
        raise ValueError("Object keys must be nonempty strings. Use record_key for native row IDs")
    named = {name for name in subjects if name and name.strip()}
    if kind == "external":
        if source.object_mapping:
            raise ValueError("Declare language or society for a domain object mapping")
        if source.object_kind and anchor_population is not None and named and named == subjects:
            # An existing material can supply the axis of an exact canonical output table.
            # An unrelated companion table keeps its own keys, even in the same run.
            kinds = {v.measurement.object_kind for v in anchor_population.variables}
            anchor_keys = {
                row.object_key
                for row in anchor_population.observations
                if not row.outside_measurement_scope
            }
            if len(kinds) == 1 and kinds <= {"language", "society"} and named <= anchor_keys:
                return next(iter(kinds)), {name: name for name in named}
        return kind, {name: "external:" + key(table_id, source.object_key, name) for name in named}
    mapping = source.object_mapping or {name: name for name in named}
    if not mapping.keys() <= named:
        raise ValueError("The domain mapping names a key absent from the frozen records")
    return kind, mapping


def external_population(
    source,
    data,
    *,
    sha256,
    kind,
    file_format,
    read_assets_id,
    objects=None,
    classification_nodes=(),
    file_provenance=None,
    anchor_population=None,
    connections=None,
    table_reader=None,
):
    """Read frozen records at their original locations, preserving repeated subjects."""
    import csv
    from zipfile import BadZipFile

    from openpyxl.utils.exceptions import InvalidFileException

    from grammosaic.data.exploration.coverage import coverage
    from grammosaic.data.exploration.measurement_reading import observation_status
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
    from grammosaic.data.samples.identity import key
    from grammosaic.data.sources.record_files import record_table, text_encoding

    try:
        table = (table_reader or record_table)(data, file_format, source.sheet)
        selected_sheet = table.sheet
        records = table.rows
        file_provenance = {**(file_provenance or {}), "format": file_format}
        if file_format in {"csv", "tsv"}:
            file_provenance["encoding"] = text_encoding(data)
        if selected_sheet is not None:
            file_provenance["sheet"] = selected_sheet
        original_file = {}
        version = sha256
        selection = file_provenance.get("selection") or {}
        positions = selection.get("row_indices")
        pointer = selection.get("pointer")
        if upload_id := file_provenance.get("upload", {}).get("id"):
            original_file["file_id"] = upload_id
        elif file_provenance.get("edition_id"):
            original_file["edition_id"]=file_provenance["edition_id"]
            if file_provenance.get("input_name"):
                original_file["input_name"]=file_provenance["input_name"]
        elif file_provenance.get("run_id") and file_provenance.get("artifact", {}).get("name"):
            artifact = file_provenance["artifact"]
            original_file = {"run_id": file_provenance["run_id"], "artifact_name": artifact["name"]}
            version = artifact.get("sha256") or sha256
            if pointer is not None:
                original_file["pointer"] = pointer
        table_name = selected_sheet or pointer or "records"
        table_id = key(original_file, version, file_format, table_name)
        required = {f.field for f in source.fields}
        required.update(name for name in (source.object_key, source.record_key) if name)
        required.update(name for f in source.fields for name in f.scope_columns.values())
        if missing := required - table.columns:
            raise ValueError(f"Unknown fields in the frozen table: {sorted(missing)}")
        object_kind, mapping = _external_subjects(source, records, anchor_population, table_id)
        objects = objects or {}
        if object_kind != "external":
            targets = set(mapping.values())
            if connections is not None and targets:
                try:
                    objects = {o["object_id"]: o for o in connections.objects(sorted(targets))}
                except KeyError as error:
                    raise ValueError("Unknown language or society in object mapping") from error
                if any(obj.get("glottocode") for obj in objects.values()):
                    classification_nodes = connections.classification_nodes()
            for target in targets:
                obj = objects.get(target)
                if obj is None or (obj["source"] == "dplace") != (object_kind == "society"):
                    raise ValueError(
                        "Object mapping must name existing objects of the declared kind"
                    )
        nodes = {node["glottocode"]: node for node in classification_nodes}
        # A record without a verified subject remains addressable. It cannot add a
        # language or society to the axis of a derived measurement.
        locations = {}
        for index, record in records.items():
            ordinal = (positions[index] if positions is not None else index) + 1
            raw_key = record.get(source.object_key)
            subject = mapping.get(raw_key)
            if not subject:
                identity = (
                    (source.object_key, raw_key) if raw_key and raw_key.strip() else (ordinal,)
                )
                subject = "external:" + key(table_id, *identity)
            locations[index] = (ordinal, raw_key, subject)
        counts = Counter(subject for _, _, subject in locations.values())
        object_fields = [source.object_key] if source.object_key else []
        selector = {} if object_fields else {"object_identity": "ordinal"}
        if source.record_key:
            selector["record_key"] = source.record_key
        observations, variables, identifiers = [], [], []
        for field in source.fields:
            identifier = (
                "uploaded:"
                + sha256
                + ":"
                + key(
                    table_id,
                    selection,
                    source.object_key,
                    source.record_key,
                    object_kind,
                    mapping,
                    field.model_dump(mode="json"),
                )
            )
            identifiers.append(identifier)
            domain = ValueDomain(
                datatype=(
                    "decimal"
                    if field.declared_type == "continuous"
                    else "string"
                    if field.declared_type
                    else None
                ),
                declared_scale=field.declared_type,
                unit=field.unit,
                categories=field.categories,
                category_order=field.category_order,
                missing_markers=field.missing_markers,
            )
            if field.declared_type == "continuous" and field.categories:
                raise ValueError("Continuous input fields cannot declare categories")
            if field.declared_type in {"nominal", "ordinal"} and not field.categories:
                raise ValueError("Categorical input fields require explicit categories")
            if not field.declared_type and (field.categories or field.category_order is not None):
                raise ValueError("Declare a categorical type when interpreting source categories")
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
                        source=SourceIdentity(source="uploaded", version=version),
                        table=table_name,
                        selector=selector,
                        object_fields=object_fields,
                        object_table=table_name,
                        object_key_fields=object_fields,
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
            for index, record in records.items():
                ordinal, raw_key, subject = locations[index]
                present = field.field in record
                raw = record.get(field.field)
                scope = (
                    {
                        role: column
                        for role, column in field.scope_columns.items()
                        if column in record
                    }
                    if field.scope_columns
                    else None
                )
                value = raw
                semantic, support = "substantive", "project_interpreted"
                reason = "Explicit external field declaration"
                physical_state = "present"
                if not present:
                    physical_state = "absent_field"
                    semantic, support = "uninterpreted", "insufficient"
                    reason = "Field absent from this source record"
                elif raw is None or raw == "":
                    physical_state = "null" if raw is None else "empty"
                    value = None
                    semantic = "source_missing"
                    reason = "Empty external field"
                elif markers and code_key(raw) in markers:
                    value = None
                    semantic = "source_missing"
                    reason = "Declared missing marker in this version of the uploaded field"
                elif field.declared_type is None:
                    value = None
                    semantic, support = "uninterpreted", "insufficient"
                    reason = "Original cell retained without a measurement scale"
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
                obj = objects.get(subject, {})
                code = obj.get("glottocode") or None
                node = nodes.get(code)
                path = [*node["ancestors"], code] if node else []
                geo = obj.get("geography") or {}
                field_rows.append(
                    ExplorationObservation(
                        variable_id=identifier,
                        unit=definition.observation_unit,
                        object_id=obj.get("source_id") or raw_key or str(ordinal),
                        object_key=subject,
                        name=obj.get("name"),
                        glottocode=code,
                        family_root=path[0] if path else None,
                        family_name=nodes[path[0]]["name"] if path else None,
                        latitude=geo.get("latitude"),
                        longitude=geo.get("longitude"),
                        society_area=geo.get("area"),
                        value=value,
                        status=observation_status(value, semantic),
                        unit_observation_count=counts[subject],
                        unit_usable=value is not None if counts[subject] == 1 else None,
                        source="uploaded",
                        source_version=version,
                        classification_status="available" if node else "not_matched",
                        observation_id=identifier + ":" + str(ordinal),
                        ordinal=ordinal,
                        value_present=present,
                        raw_value=raw,
                        raw_code=raw if field.declared_type in {"nominal", "ordinal"} else None,
                        raw_record={
                            "file": source.file,
                            **original_file,
                            "sha256": version,
                            "ordinal": ordinal,
                            "record": record,
                            **({"mount_index": index} if positions is not None else {}),
                            **(
                                {"record_id": record[source.record_key]}
                                if source.record_key and source.record_key in record
                                else {}
                            ),
                            **({"scope_columns": scope} if scope else {}),
                            **(
                                {"sheet": selected_sheet, "worksheet_row": ordinal + 1}
                                if selected_sheet is not None
                                else {}
                            ),
                            "object_mapping": {raw_key: subject} if raw_key in mapping else {},
                        },
                        physical_state=physical_state,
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
                    distribution_kind=field.declared_type or "nominal",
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
