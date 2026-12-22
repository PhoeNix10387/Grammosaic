"""Adopt explicit code output as an ordinary research-owned measurement."""

import hashlib
from typing import Any, Literal

from pydantic import ConfigDict, Field, ValidationError
from sqlalchemy import text

from grammosaic.app.storage import TransformRow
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
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import code
from grammosaic.research.materials import material_for, publish_materials
from grammosaic.research.measurement_interpretations import (
    product_reading,
    saved_reading,
    store_for,
)
from grammosaic.research.operation_basis import record_operation
from grammosaic.research.transforms import output_scope, product_storage, saved_products
from grammosaic.research.workspace import now, output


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


def _prepare(service, owner, research_id, run, name, products):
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
    path, _ = code.read_artifact(service, owner, research_id, run.id, name)
    artifact = next(a for a in run.artifacts if a.name == name)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != artifact.sha256:
        raise ConflictError("代码运行保存的测量声明已改变。")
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
                value.model_copy(update={"sources": [
                    ref.model_copy(update={"file": names.get(ref.file, ref.file)})
                    for ref in value.sources
                ]}) if value.sources else value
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
    # Normalizing two aliases of the same file must not bypass uniqueness checks.
    declaration = CodeMeasurement.model_validate(declaration.model_dump())
    inputs, materials = {}, {}
    normalized_inputs = []
    external_bindings = {}
    # Existing material populations can supply a verified object axis to an output
    # table regardless of declaration order. Matching still uses exact object keys.
    for declared in sorted(declaration.inputs, key=lambda s: bool(s.fields)):
        source = files.get(declared.file)
        if source is None or source.kind not in {"materials", "observations", "upload", "artifact"}:
            raise InvalidInputError(
                f"{declared.file} 必须指向本次运行的测量、上传或已保存产物文件。"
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
        if source.kind in {"upload", "artifact"}:
            if not declared.fields or declared.variable_ids:
                raise InvalidInputError("上传和产物输入须声明原文件字段、对象键及对象对应。")
            anchor_population = (
                inputs[declaration.anchor.file].population
                if declaration.anchor and declaration.anchor.file in inputs
                else None
            )
            if declared.object_kind == "external" and anchor_population is None:
                raise InvalidInputError(
                    "加入材料架须明确语言或社会对象：使用实际对象键并声明language或society，"
                    "或提供原记录到已知对象的一一对应。未对应记录仍可用于开放代码、图表和报告。"
                )
            assets = service.exploration_assets()
            targets = list(declared.object_mapping.values())
            try:
                objects = (
                    {obj["object_id"]: obj for obj in assets.connections.objects(targets)}
                    if targets
                    else {obj["object_id"]: obj for obj in assets.connections.objects()}
                )
            except KeyError as error:
                raise InvalidInputError("对象对应包含未知对象。") from error
            frozen, identifiers, mapping = external_population(
                declared,
                data,
                sha256=source.sha256,
                kind=source.kind,
                file_format=source.format,
                read_assets_id=assets.id,
                objects=objects,
                classification_nodes=assets.connections.classification_nodes(),
                file_provenance=source.provenance,
                anchor_population=anchor_population,
            )
            inputs[source.name] = frozen
            normalized_inputs.append(
                declared.model_copy(
                    update={
                        "variable_ids": identifiers,
                        "object_kind": frozen.population.variables[0].measurement.object_kind,
                        "object_mapping": mapping,
                    }
                )
            )
            external_bindings[source.name] = (
                dict(zip([f.field for f in declared.fields], identifiers, strict=True)),
                mapping,
            )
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
        binding, mapping = external_bindings[declaration.object_source["file"]]
        try:
            values = [
                v.model_copy(update={"object_key": mapping[v.object_key]})
                for v in declaration.values
            ]
            members = {
                field: None
                if getattr(declaration, field) is None
                else [mapping[key] for key in getattr(declaration, field)]
                for field in ("estimation_members", "application_members")
            }
        except KeyError as error:
            raise InvalidInputError("输出值和成员必须引用原文件中的对象键。") from error
        normalized = declaration.model_copy(
            update={
                "inputs": normalized_inputs,
                "object_source": None,
                "anchor": CodeMeasurementAnchor(
                    file=declaration.object_source["file"],
                    variable_id=binding[declaration.object_source["field"]],
                ),
                "values": values,
                **members,
            }
        )
    elif external_bindings:
        normalized = declaration.model_copy(update={"inputs": normalized_inputs})
    identity = hashlib.sha256(f"{run.id}:{name}:{artifact.sha256}".encode()).hexdigest()
    variable_id = "derived:" + identity
    product = build_code_measurement(
        normalized,
        inputs,
        variable_id=variable_id,
        run_id=run.id,
        artifact_name=name,
        artifact_sha256=artifact.sha256,
        products={key: value for key, value in products.items() if key != variable_id},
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
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        products = saved_products(session, research_id)
    items = []
    for artifact in run.artifacts:
        if not artifact.name.endswith(".measurement.json"):
            continue
        item = CodeMeasurementPreview(artifact_name=artifact.name)
        try:
            declaration, product, materials = _prepare(
                service, owner, research_id, run, artifact.name, products
            )
            _, _, material = _storage(product, materials)
        except (ValidationError, InvalidInputError, ConflictError) as error:
            item.error = str(error)
        else:
            # This card describes the original code output, not an arbitrary
            # research interpretation or a differently scoped use of it.
            with service.database.session() as session:
                record = service.owned(session, owner, research_id)
                store = store_for(session)
                original = product_reading(product)
                saved = None
                for candidate in sorted(record.payload["materials"], key=lambda m: m["id"]):
                    if (
                        candidate["measurement"] != material["measurement"]
                        or candidate["scope"] != material["scope"]
                    ):
                        continue
                    reading = saved_reading(store, research_id, candidate)
                    if reading and reading.interpretation_refs == original.interpretation_refs:
                        saved = candidate
                        break
                bag = set(record.payload["bag"])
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
            item.in_bag = bool(saved and saved["id"] in bag)
        items.append(item)
    return items


def save(service, owner, research_id, run_id, name, *, task_context=None, shelf_item=None):
    run = code.read_run(service, owner, research_id, run_id)
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        source_task = service.check_task(session, research_id, task_context)
        products = saved_products(session, research_id)
    try:
        _, product, materials = _prepare(service, owner, research_id, run, name, products)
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
        record.updated_at = now()
        result = output(record)
        if selection is not None:
            result["shelf_delivery_selection"] = selection
        session.commit()
        return result
