"""Save research-owned variable products; descriptive reads never recalculate them."""

import json
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import func, select, text

from grammosaic.app.storage import ReceiptRecord, ReductionRow, TransformRow
from grammosaic.data.exploration.types import (
    ExplorationQuery,
    ReductionFit,
    TransformCommand,
    TransformProduct,
    TransformRequest,
)
from grammosaic.data.measurements.derived import product_sha256
from grammosaic.errors import NotFoundError
from grammosaic.research.materials import (
    derive_scope,
    execution_materials,
    material_for,
    publish_materials,
)
from grammosaic.research.measurement_interpretations import (
    exploration_readings,
    product_reading,
    register_product,
)
from grammosaic.research.objects import ReductionSummary, ResearchExplorationQuery, TransformSummary
from grammosaic.research.operation_basis import record_operation, resolve_basis
from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
from grammosaic.research.workspace import now


def saved_products(session, research_id, variable_ids=None):
    """Read selected products and their saved derived inputs without recomputing them."""
    query = select(TransformRow).where(TransformRow.research_id == research_id)
    if variable_ids is None:
        return {
            row.variable_id: TransformProduct.model_validate(row.payload)
            for row in session.scalars(query)
        }
    products, visited = {}, set()
    pending = set(variable_ids)
    while pending:
        requested = pending - visited
        if not requested:
            break
        visited.update(requested)
        pending = set()
        for row in session.scalars(query.where(TransformRow.variable_id.in_(requested))):
            product = TransformProduct.model_validate(row.payload)
            products[row.variable_id] = product
            pending.update(
                definition.id
                for definition in product.input_definitions
                if definition.derivation is not None and definition.id not in visited
            )
    return products


def read(service, owner, research_id, variable_id):
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        row = session.get(TransformRow, variable_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("本研究中没有该加工产物")
        return TransformProduct.model_validate(row.payload)


def read_overview(service, owner, research_id, variable_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        row = session.execute(
            select(
                func.json_remove(
                    TransformRow.payload,
                    "$.observations",
                    "$.estimation_members",
                    "$.application_members",
                    "$.input_definitions",
                    "$.input_interpretations",
                ),
                func.json_array_length(TransformRow.payload, "$.estimation_members"),
                func.json_type(TransformRow.payload, "$.estimation_members"),
                func.json_array_length(TransformRow.payload, "$.application_members"),
                func.json_type(TransformRow.payload, "$.application_members"),
            ).where(
                TransformRow.research_id == research_id, TransformRow.variable_id == variable_id
            )
        ).first()
        if row is None:
            raise NotFoundError("本研究中没有该加工产物")
        measurement = next(
            item["measurement"]
            for item in record.payload["products"]
            if item["measurement"]["id"] == variable_id
        )
        overview = json.loads(row[0])
        summarize_input_mappings(overview["command"]["method"])
        for operation in overview.get("operation_chain", []):
            summarize_input_mappings(operation.get("method", {}))
        return {
            **overview,
            "measurement": measurement,
            "estimation_object_count": row[1] if row[2] == "array" else None,
            "application_object_count": row[3] if row[4] == "array" else None,
        }


def compare(service, owner, research_id, variable_id):
    """Read the saved transformation, using metadata only for input labels."""
    from grammosaic.data.exploration.transform_comparison import compare_transform

    with service.database.session() as session:
        service.owned(session, owner, research_id)
        row = session.get(TransformRow, variable_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("本研究中没有该加工产物")
        product = TransformProduct.model_validate(row.payload)
    return compare_transform(product, product.input_definitions)


def read_reduction(service, owner, research_id, calculation_id):
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        row = session.get(ReductionRow, calculation_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("本研究中没有该降维计算")
        return ReductionFit.model_validate(row.payload)


def summarize_input_mappings(method):
    """Object-level mappings remain available in the complete saved product."""
    for source in method.get("inputs", []):
        if "object_mapping" in source:
            source["object_mapping_count"] = len(source.pop("object_mapping"))
    return method


def product_storage(product, input_materials):
    payload = product.model_dump(mode="json")
    summary = TransformSummary(
        measurement={"id": product.variable_id, "sha256": product_sha256(payload)},
        name=product.definition.name,
        definition=product.definition.definition,
        input_variable_ids=product.input_variable_ids,
        input_materials=input_materials,
        method=summarize_input_mappings(product.command.method.model_dump(mode="json")),
        fixed_parameters=product.fixed_parameters,
        estimation_status=product.estimation_status,
        estimation_object_count=(
            len(product.estimation_members) if product.estimation_members is not None else None
        ),
        application_object_count=(
            len(product.application_members) if product.application_members is not None else None
        ),
        counts=product.counts,
        estimation_scope=product.command.scope,
    ).model_dump(mode="json")
    return payload, summary


def output_scope(query, object_kind):
    """The saved estimation query retains the product's side-local range."""
    if object_kind == "society":
        return {
            "kind": "society",
            "society_areas": query.society_areas,
            "excluded_society_areas": query.excluded_society_areas or [],
        }
    return {
        "kind": "language",
        "family_roots": query.family_roots,
        "excluded_family_roots": query.excluded_family_roots or [],
    }


def execute(service, owner, research_id, command, *, task_context=None):
    from grammosaic.data.exploration.reductions import fit_reduction
    from grammosaic.data.exploration.transforms import execute_transform

    digest = request_digest(
        "transform_materials",
        research_id,
        None,
        command.model_dump(mode="json"),
    )
    with service.database.session() as session:
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        source_task = service.check_task(session, research_id, task_context)
        basis = resolve_basis(session, record, command.operation_basis)
        inputs = execution_materials(
            session, record, command.input_variable_ids, command.input_materials
        )
        request = TransformRequest.model_validate(
            command.model_dump(exclude={"operation_id", "input_materials", "operation_basis"})
        )
        service.validate_measurements(record, [item["measurement"] for item in inputs])
        products = saved_products(session, research_id)
        definitions, interpretations = exploration_readings(
            session,
            research_id,
            record.payload,
            ResearchExplorationQuery(
                variables=command.input_variable_ids,
                input_materials=inputs if command.input_materials is not None else None,
            ),
        )
    input_materials = [
        {
            key: deepcopy(item.get(key))
            for key in ("measurement", "name", "scope", "adoption", "included_codes")
        }
        for item in inputs
    ]
    input_ids = [item["measurement"]["id"] for item in inputs]
    category_selections = {
        item["measurement"]["id"]: item["included_codes"]
        for item in inputs
        if item.get("included_codes") is not None
    }
    material_scope = derive_scope(inputs)
    request = TransformRequest.model_validate(
        {
            **request.model_dump(mode="json"),
            "input_variable_ids": input_ids,
            "scope": ExplorationQuery(
                variables=input_ids, **material_scope.model_dump(exclude_none=True)
            ),
        }
    )
    product_scope = deepcopy(inputs[0]["scope"])
    if request.method.kind == "reduction":
        calculation = fit_reduction(
            service.exploration_assets(),
            service.evidence,
            request,
            calculation_id=str(uuid4()),
            products=products,
            measurement_definitions=definitions,
            interpretations=interpretations,
            research_id=research_id,
            category_selections=category_selections,
        )
        payload = calculation.model_dump(mode="json")
        summary = ReductionSummary(
            id=calculation.id,
            name=request.name or request.method.algorithm.upper(),
            input_variable_ids=request.input_variable_ids,
            input_materials=input_materials,
            method=request.method,
            component_count=len(calculation.components),
            counts=calculation.counts,
            estimation_scope=request.scope,
        ).model_dump(mode="json")
    else:
        variable_id = "derived:" + uuid4().hex
        product = execute_transform(
            service.exploration_assets(),
            service.evidence,
            TransformCommand(**request.model_dump(mode="json"), output_variable_id=variable_id),
            products=products,
            measurement_definitions=definitions,
            interpretations=interpretations,
            research_id=research_id,
            category_selections=category_selections,
        )
        payload, summary = product_storage(product, input_materials)
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        source_task = service.check_task(session, research_id, task_context)
        if request.method.kind == "reduction":
            session.add(ReductionRow(id=calculation.id, research_id=research_id, payload=payload))
            record.payload = {
                **record.payload,
                "reductions": [*record.payload.get("reductions", []), summary],
            }
        else:
            register_product(session, record, product)
            session.add(
                TransformRow(variable_id=variable_id, research_id=research_id, payload=payload)
            )
            material = material_for(
                {
                    "measurement": summary["measurement"],
                    "name": summary["name"],
                    "scope": product_scope,
                }
            )
            publish_materials(record, [material], readings={variable_id: product_reading(product)})
            record.payload = {
                **record.payload,
                "products": [*record.payload.get("products", []), summary],
            }
        record.updated_at = now()
        result = (
            {"reduction": summary}
            if request.method.kind == "reduction"
            else {"product": summary, "material": material}
        )
        record_operation(
            session,
            record,
            operation_id=command.operation_id,
            operation="transform_materials",
            basis=basis,
            origin=service.choice_origin(session, source_task),
            inputs=inputs,
            outputs=[summary] if request.method.kind == "reduction" else [material],
            targets=[{"kind": "reduction", "id": calculation.id}]
            if request.method.kind == "reduction"
            else [{"kind": "material", "id": material["id"]}],
        )
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=scoped_result(research_id, result),
            )
        )
        session.commit()
        return result


def select_components(service, owner, research_id, calculation_id, command, *, task_context=None):
    from grammosaic.data.exploration.reductions import component_product
    from grammosaic.errors import InvalidInputError

    digest = request_digest(
        "select_material_reduction_components",
        research_id,
        calculation_id,
        command.model_dump(mode="json"),
    )
    with service.database.session() as session:
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        source_task = service.check_task(session, research_id, task_context)
        row = session.get(ReductionRow, calculation_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("本研究中没有该降维计算")
        basis = resolve_basis(session, record, command.operation_basis)
        calculation = ReductionFit.model_validate(row.payload)
        input_materials = next(
            saved["input_materials"]
            for saved in record.payload["reductions"]
            if saved["id"] == calculation_id
        )
        already_selected = {
            item["component"]
            for saved in record.payload["reductions"]
            if saved["id"] == calculation_id
            for item in saved["outputs"]
        }
    if not set(command.components) <= {c.index for c in calculation.components}:
        raise InvalidInputError("所选成分不在本次计算中")
    # Projection scores already belong to this immutable calculation; no scientific reads or SVD.
    candidates = {}
    for index in command.components:
        if index in already_selected:
            continue
        variable_id = "derived:" + uuid4().hex
        candidates[index] = component_product(calculation, index, variable_id)
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        source_task = service.check_task(session, research_id, task_context)
        reductions = deepcopy(record.payload["reductions"])
        saved = next(item for item in reductions if item["id"] == calculation_id)
        outputs = {item["component"]: item["measurement"] for item in saved["outputs"]}
        all_products = list(record.payload.get("products", []))
        existing = {item["measurement"]["id"]: item for item in all_products}
        selected = []
        readings = {}
        for index in command.components:
            if index in outputs:
                identity = outputs[index]["id"]
                selected.append(existing[identity])
                from grammosaic.data.measurements.models import (
                    Interpretation,
                    MeasurementDefinition,
                )
                from grammosaic.data.measurements.store import content_reference
                from grammosaic.research.measurement_interpretations import SourceMeasurementReading

                definition, interpretation = session.execute(
                    select(
                        TransformRow.payload["definition"], TransformRow.payload["interpretation"]
                    ).where(
                        TransformRow.research_id == research_id,
                        TransformRow.variable_id == identity,
                    )
                ).one()
                definition = MeasurementDefinition.model_validate(definition)
                interpretation = Interpretation.model_validate(interpretation)
                readings[identity] = SourceMeasurementReading(
                    measurement=definition,
                    measurement_ref=content_reference(definition),
                    interpretations=[interpretation],
                    interpretation_refs=[content_reference(interpretation)],
                )
            else:
                product = register_product(session, record, candidates[index])
                readings[product.variable_id] = product_reading(product)
                payload, summary = product_storage(product, input_materials)
                session.add(
                    TransformRow(
                        variable_id=summary["measurement"]["id"],
                        research_id=research_id,
                        payload=payload,
                    )
                )
                all_products.append(summary)
                selected.append(summary)
                saved["outputs"].append({"component": index, "measurement": summary["measurement"]})
        scope = output_scope(
            calculation.request.scope, calculation.input_definitions[0].object_kind
        )
        materials = [
            material_for({"measurement": item["measurement"], "name": item["name"], "scope": scope})
            for item in selected
        ]
        publish_materials(record, materials, readings=readings)
        record.payload = {**record.payload, "products": all_products, "reductions": reductions}
        record.updated_at = now()
        result = {"reduction_id": calculation_id, "products": selected, "materials": materials}
        record_operation(
            session,
            record,
            operation_id=command.operation_id,
            operation="select_material_reduction_components",
            basis=basis,
            origin=service.choice_origin(session, source_task),
            inputs=input_materials,
            outputs=materials,
            targets=[
                {"kind": "reduction", "id": calculation_id},
                *[{"kind": "material", "id": item["id"]} for item in materials],
            ],
        )
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=scoped_result(research_id, result),
            )
        )
        session.commit()
        return result
