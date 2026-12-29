"""Adopt explicit code output as an ordinary research-owned measurement."""

import hashlib
from collections import OrderedDict
from functools import partial
from threading import Lock
from typing import Any, Literal

from pydantic import ConfigDict, Field, ValidationError
from sqlalchemy import select, text

from grammosaic.data.exploration.code_measurements import (
    CodeMeasurement,
    FrozenCodePopulation,
    build_code_measurement,
    external_population,
)
from grammosaic.data.exploration.types import (
    CodeMeasurementAnchor,
    CodeMeasurementCoverage,
    ExplorationObservation,
    ObservationPopulation,
)
from grammosaic.data.measurements.semantics import code_key
from grammosaic.data.sources.record_files import record_table
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now_iso
from grammosaic.research import code
from grammosaic.research.material_versions import store_for
from grammosaic.research.materials import matching_material, material_for, publish_materials
from grammosaic.research.measurement_interpretations import product_reading
from grammosaic.research.operation_basis import record_operation
from grammosaic.research.transforms import output_scope, product_storage
from grammosaic.research.workspace import output
from grammosaic.storage.workspace import TransformRow


class PreviewTables:
    """Reuse a recent parse within a study, never an authorization or a value decision."""

    def __init__(self):
        self._lock = Lock()
        self._tables = OrderedDict()
        self._epoch = 0

    def discard(self, owner, study):
        with self._lock:
            self._epoch += 1
            for key in list(self._tables):
                if key[:2] == (owner, study):
                    del self._tables[key]

    def read(self, owner, study, digest, data, fmt, sheet):
        key = (owner, study, digest, fmt, sheet)
        with self._lock:
            epoch = self._epoch
            if key in self._tables:
                self._tables.move_to_end(key)
                return self._tables[key]
        table = record_table(data, fmt, sheet)
        # Large inputs are always readable. Only small tables stay resident across requests.
        if len(data) <= 2 * 1024**2 and sum(map(len, table.rows.values())) <= 100_000:
            with self._lock:
                if epoch == self._epoch:
                    self._tables[key] = table
                    if len(self._tables) > 8:
                        self._tables.popitem(last=False)
        return table


class FrozenSourceObservation(ExplorationObservation):
    """The script's work index is derived from the original citation on this row."""

    source_works: list[str] | None = Field(default=None, exclude=True)


class FrozenObservationInput(ObservationPopulation):
    """Read the population fields from a hash-verified, host-exported code file."""

    model_config = ConfigDict(extra="ignore")
    observations: list[FrozenSourceObservation]


class SaveCodeMeasurement(Model):
    name: str = Field(min_length=1)


class CodeMeasurementPreview(Model):
    artifact_name: str
    name: str | None = None
    description: str | None = None
    declared_type: Literal["continuous", "nominal", "ordinal"] | None = None
    unit: str | None = None
    coverage: CodeMeasurementCoverage | None = None
    categories: list[dict[str, str]] = Field(default_factory=list)
    category_order: list[str] | None = None
    estimation_status: Literal["estimated", "not_applicable", "not_declared"] = "not_declared"
    fixed_parameters: dict[str, Any] | None = None
    estimation_members: list[str] | None = None
    application_members: list[str] | None = None
    facts_basis: Literal["code_author_declaration"] = "code_author_declaration"
    object_count: int = 0
    usable_count: int = 0
    missing_count: int = 0
    material_id: str | None = None
    in_bag: bool = False
    error: str | None = None


def _prepare(service, owner, research_id, run, name):
    if run.status != "succeeded":
        raise ConflictError("只有成功完成的代码运行可以保存新测量；请先处理执行错误。")
    available = [item.name for item in run.artifacts if item.name.endswith(".measurement.json")]
    if name not in available:
        if available:
            raise InvalidInputError(
                f"Use an exact artifact_name from this run. Received {name!r}. "
                f"Retry code.save_measurement with run_id={run.id!r} and artifact_name "
                f"from {available!r}; reuse the saved run and its existing output."
            )
        raise InvalidInputError(
            f"新测量须由 .measurement.json 文件声明；运行 {run.id} 没有测量声明。"
            " Use code.measurements on the successful run that already produced the declaration."
        )
    data, artifact = code.calculation_input(service, owner, research_id, run.id, name)
    declaration = CodeMeasurement.model_validate_json(data)
    files = {f.name: f for f in run.resolved_files}
    # Both the logical name and its actual mounted path identify the same frozen file.
    # Never resolve an arbitrary path supplied by a declaration.
    names = {key: f.name for f in files.values() for key in (f.name, f.path)}
    declaration = declaration.model_copy(
        update={
            "inputs": [
                s.model_copy(update={"file": names.get(s.file, s.file)}) for s in declaration.inputs
            ],
            "values": [
                value.model_copy(
                    update={
                        "sources": [
                            ref.model_copy(update={"file": names.get(ref.file, ref.file)})
                            for ref in value.sources
                        ]
                    }
                )
                if value.sources
                else value
                for value in declaration.values
            ],
            "anchor": declaration.anchor.model_copy(
                update={"file": names.get(declaration.anchor.file, declaration.anchor.file)}
            )
            if declaration.anchor
            else None,
            "object_source": {
                **declaration.object_source,
                "file": names.get(
                    declaration.object_source["file"], declaration.object_source["file"]
                ),
            }
            if declaration.object_source
            else None,
        }
    )
    if len({item.file for item in declaration.inputs}) != len(declaration.inputs):
        raise InvalidInputError(
            "Input file names must be nonempty and unique after resolving aliases"
        )
    inputs, materials = {}, {}
    normalized_inputs = []
    external_bindings = {}
    assets = None
    # Existing material populations can supply a verified object axis to an output
    # table regardless of declaration order. Matching still uses exact object keys.
    for declared in sorted(declaration.inputs, key=lambda s: bool(s.fields)):
        source = files.get(declared.file)
        if source is None or source.kind not in {
            "materials",
            "observations",
            "upload",
            "artifact",
            "knowledge",
        }:
            raise InvalidInputError(
                f"{declared.file} 必须指向本次运行的测量、上传或已保存产物文件。"
            )
        if source.provenance.get("borrowed"):
            raise InvalidInputError(
                "临时查阅的表不能作为长期测量的原件。请先获准另存到研究，再重算。"
            )
        try:
            source_path = code._safe_file(
                code._root(service, run.research_id, run.id) / "files", source.name
            )
            data = source_path.read_bytes()
        except (NotFoundError, FileNotFoundError) as error:
            raise ConflictError(f"代码运行使用的文件已无法读取：{source.name}") from error
        if hashlib.sha256(data).hexdigest() != source.sha256:
            raise ConflictError(f"代码运行使用的文件已改变：{source.name}")
        if source.kind in {"upload", "artifact", "knowledge"}:
            if not declared.fields or declared.variable_ids:
                raise InvalidInputError("上传文件和计算产物请用 fields 指出所用的原表字段。")
            anchor_population = (
                inputs[declaration.anchor.file].population
                if declaration.anchor and declaration.anchor.file in inputs
                else None
            )
            if assets is None:
                assets = service.exploration_assets()
            frozen, identifiers, mapping = external_population(
                declared,
                data,
                sha256=source.sha256,
                kind=source.kind,
                file_format=source.format,
                read_assets_id=assets.id,
                connections=assets.connections,
                file_provenance=source.provenance,
                anchor_population=anchor_population,
                table_reader=partial(
                    service.preview_tables.read, owner, research_id, source.sha256
                ),
            )
            inputs[source.name] = frozen
            kind = frozen.population.variables[0].measurement.object_kind
            normalized_inputs.append(
                declared.model_copy(
                    update={
                        "variable_ids": identifiers,
                        "object_kind": kind,
                        "object_mapping": mapping if kind != "external" else {},
                    }
                )
            )
            external_bindings[source.name] = normalized_inputs[-1]
            continue
        if declared.fields:
            raise InvalidInputError("既有测量输入应使用 variable_ids。")
        normalized_inputs.append(declared)
        try:
            population = FrozenObservationInput.model_validate_json(data)
        except ValidationError as error:
            raise ConflictError(f"代码运行保存的观察输入无法读取：{source.name}") from error
        if (
            population.read_assets_id != source.provenance["read_assets_id"]
            or population.query.model_dump(mode="json") != source.provenance["query"]
        ):
            raise ConflictError(f"代码运行文件与保存的读取来源不符：{source.name}")
        selected = []
        if source.kind == "materials":
            selected = [
                m
                for m in source.provenance["materials"]
                if m["measurement"]["id"] in declared.variable_ids
            ]
            if {m["measurement"]["id"] for m in selected} != set(declared.variable_ids):
                raise InvalidInputError(f"输入须来自文件保存的材料：{source.name}")
        materials.update({m["id"]: m for m in selected})
        inputs[source.name] = FrozenCodePopulation(
            population=population,
            kind=source.kind,
            sha256=source.sha256,
            material_ids=tuple(m["id"] for m in selected),
        )
    normalized = declaration
    if declaration.object_source is not None:
        binding = external_bindings[declaration.object_source["file"]]
        fields = dict(zip([f.field for f in binding.fields], binding.variable_ids, strict=True))
        normalized = declaration.model_copy(
            update={
                "inputs": normalized_inputs,
                "object_source": None,
                "anchor": CodeMeasurementAnchor(
                    file=declaration.object_source["file"],
                    variable_id=fields[declaration.object_source["field"]],
                ),
            }
        )
    elif external_bindings:
        normalized = declaration.model_copy(update={"inputs": normalized_inputs})
    identity = hashlib.sha256(f"{run.id}:{name}:{artifact.sha256}".encode()).hexdigest()
    variable_id = "derived:" + identity
    upstream = {
        column.variable_id: column.measurement
        for declared in normalized.inputs
        for column in inputs[declared.file].population.variables
        if column.variable_id in declared.variable_ids
        and column.measurement
        and column.measurement.derivation
    }
    product_sources = {}
    if upstream:
        # The mounted populations already hold the observations. Only direct
        # parents supply their ordered source IDs, including the object anchor.
        with service.database.session() as session:
            rows = session.execute(
                select(
                    TransformRow.variable_id,
                    TransformRow.payload["definition"],
                    TransformRow.payload["source_variable_ids"],
                ).where(
                    TransformRow.research_id == research_id,
                    TransformRow.variable_id.in_(upstream),
                )
            )
            for identity, definition, sources in rows:
                if code_key(definition) != code_key(upstream[identity].model_dump(mode="json")):
                    raise ConflictError("加工产物与代码运行时采用的测量定义不符。")
                product_sources[identity] = sources
    product = build_code_measurement(
        normalized,
        inputs,
        variable_id=variable_id,
        run_id=run.id,
        artifact_name=name,
        artifact_sha256=artifact.sha256,
        product_sources=product_sources,
        research_id=research_id,
    )
    return declaration, product, list(materials.values())


def _storage(product, materials):
    payload, summary = product_storage(
        product,
        [
            {
                key: m.get(key)
                for key in ("measurement", "name", "scope", "adoption", "included_codes")
            }
            for m in materials
        ],
    )
    material = material_for(
        {
            "measurement": summary["measurement"],
            "name": summary["name"],
            "scope": output_scope(product.command.scope, product.definition.object_kind),
        }
    )
    return payload, summary, material


def list_measurements(service, owner, research_id, run_id):
    run = code.read_run(service, owner, research_id, run_id)
    items = []
    for artifact in run.artifacts:
        if not artifact.name.endswith(".measurement.json"):
            continue
        item = CodeMeasurementPreview(artifact_name=artifact.name)
        try:
            declaration, product, materials = _prepare(
                service, owner, research_id, run, artifact.name
            )
            _, _, material = _storage(product, materials)
        except (ValidationError, InvalidInputError, ConflictError) as error:
            item.error = str(error)
        else:
            with service.database.session() as session:
                record = service.owned(session, owner, research_id)
                saved = matching_material(
                    store_for(session), record, material, product_reading(product)
                )
                item.in_bag = bool(saved and saved["id"] in record.payload["bag"])
            item.name = (saved or material)["name"]
            item.description = declaration.description
            item.declared_type = declaration.declared_type
            item.unit = declaration.unit
            item.coverage = declaration.coverage
            item.categories = [
                {"code": category.code, "label": category.label}
                for category in product.definition.value_domain.categories
            ]
            item.category_order = product.definition.value_domain.category_order
            item.estimation_status = product.estimation_status
            item.fixed_parameters = product.fixed_parameters
            item.estimation_members = product.estimation_members
            item.application_members = product.application_members
            item.object_count = len(declaration.values)
            item.usable_count = sum(v.value is not None for v in declaration.values)
            item.missing_count = item.object_count - item.usable_count
            item.material_id = saved["id"] if saved else None
        items.append(item)
    return items


def save(service, owner, research_id, run_id, name, *, task_context=None, shelf_item=None):
    result, _ = save_with_material(
        service, owner, research_id, run_id, name, task_context=task_context, shelf_item=shelf_item
    )
    return result


def save_with_material(
    service, owner, research_id, run_id, name, *, task_context=None, shelf_item=None
):
    """Return both the updated study and the exact material selected in this transaction."""
    run = code.read_run(service, owner, research_id, run_id)
    if task_context is not None:
        with service.database.session() as session:
            service.check_task(session, research_id, task_context)
    try:
        _, product, materials = _prepare(service, owner, research_id, run, name)
    except ValidationError as error:
        raise InvalidInputError("新测量声明无效：" + str(error)) from error
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        source_task = service.check_task(session, research_id, task_context)
        if code._row(session, research_id, run_id).payload["status"] != "succeeded":
            raise ConflictError("代码运行未成功完成，不能保存测量。")
        from grammosaic.research.measurement_interpretations import (
            register_product,
        )

        product = register_product(session, record, product)
        payload, summary, material = _storage(product, materials)
        existing = session.get(TransformRow, payload["variable_id"])
        if existing is None:
            session.add(
                TransformRow(
                    variable_id=payload["variable_id"], research_id=research_id, payload=payload
                )
            )
            record.payload = {
                **record.payload,
                "products": [*record.payload.get("products", []), summary],
            }
        elif existing.research_id != research_id or existing.payload != payload:
            raise ConflictError("这次代码产物已有不同的测量内容。")
        published = [material]
        publish_materials(
            record, published, readings={product.variable_id: product_reading(product)}
        )
        material = published[0]
        selection = None
        if shelf_item is not None:
            from grammosaic.research.shelf_delivery import select_code_material

            selection = select_code_material(session, record, source_task, shelf_item, material)
        if existing is None:
            record_operation(
                session,
                record,
                operation_id=f"code-measurement:{run.id}:{material['id']}",
                operation="save_code_measurement",
                basis=run.resolved_operation_basis,
                origin=service.choice_origin(session, source_task),
                inputs=materials,
                outputs=[material],
                targets=[
                    {"kind": "code", "id": run.id, "artifact_name": name},
                    {"kind": "material", "id": material["id"]},
                ],
            )
        record.updated_at = utc_now_iso()
        result = output(record)
        if selection is not None:
            result["shelf_delivery_selection"] = selection
        session.commit()
        return result, material
