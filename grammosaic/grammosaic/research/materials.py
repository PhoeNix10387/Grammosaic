"""Material identity, scope composition and trial reading share one contract."""

from copy import deepcopy
from uuid import uuid4

from grammosaic.data.measurements.semantics import code_key
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.objects import Material, MaterialContent, PlanScope


def normalized_content(value):
    content = MaterialContent.model_validate(value).model_dump(mode="json")
    scope = content["scope"]
    for key, values in scope.items():
        if isinstance(values, list):
            scope[key] = sorted(set(values))
    return content


def material_for(value, *, identity=None):
    """Allocate a research identity independently of its editable scientific content."""
    content = normalized_content(value)
    return Material(id=identity or "material:" + uuid4().hex, **content).model_dump(mode="json")


def derive_scope(materials, *, strict=True):
    scopes = {}
    for value in materials:
        if hasattr(value, "model_dump"):
            value = value.model_dump(mode="json")
        content = normalized_content({key: value[key] for key in ("measurement", "name", "scope")})
        scope = content["scope"]
        side = scope["kind"]
        if side in scopes and scopes[side] != scope:
            if not strict:
                return None
            raise ConflictError(
                "同侧材料范围不一致，请统一所选材料范围："
                + ", ".join(v.name if hasattr(v, "name") else v["name"] for v in materials)
            )
        scopes[side] = scope
    return PlanScope(
        **{key: val for scope in scopes.values() for key, val in scope.items() if key != "kind"}
    )


def trial_query(trial, variable_ids=None):
    from grammosaic.data.exploration.types import ExplorationQuery

    focus = trial["focus"]
    selected = variable_ids if variable_ids is not None else focus["variable_ids"]
    sample = focus["sample_variables"]
    items = {item["id"]: item for item in trial["variables"]}
    ids = list(dict.fromkeys([*selected, *(sample or [])]))
    if not set(ids) <= items.keys():
        raise ConflictError("读取项目不在当前试验中")
    scope = derive_scope([items[identity] for identity in ids])
    return ExplorationQuery(
        variables=[items[i]["measurement"]["id"] for i in selected],
        sample_variables=[items[i]["measurement"]["id"] for i in sample]
        if sample is not None
        else None,
        **scope.model_dump(exclude_none=True),
    )


def exploration_query(payload, request):
    """Resolve only objects owned by this research, then derive their common scope."""
    from grammosaic.data.exploration.types import ExplorationQuery
    from grammosaic.research.objects import ResearchExplorationQuery

    request = ResearchExplorationQuery.model_validate(request)
    items = {item["id"]: item for item in payload["materials"]}
    if payload["trial"] is not None:
        items.update({item["id"]: item for item in payload["trial"]["variables"]})
    if request.input_materials is not None:
        items.update({item.id: item.model_dump(mode="json") for item in request.input_materials})
    identities = list(dict.fromkeys([*request.variables, *(request.sample_variables or [])]))
    if not set(identities) <= items.keys():
        raise InvalidInputError(
            "Exploration requires current research material IDs or trial item IDs, "
            "not measurement/variable IDs. Read the current materials or trial and correct "
            "the query; requested items may be absent or their trial may have been removed."
        )
    scope = derive_scope([items[identity] for identity in identities])

    def measurements(ids):
        return list(dict.fromkeys(items[identity]["measurement"]["id"] for identity in ids))

    return ExplorationQuery(
        variables=measurements(request.variables),
        society_collection_id=request.society_collection_id,
        matching_language_source=request.matching_language_source,
        sample_variables=measurements(request.sample_variables)
        if request.sample_variables is not None
        else None,
        offset=request.offset,
        limit=request.limit,
        **scope.model_dump(exclude_none=True),
    )


def material_identity(item):
    """Display names do not change the adopted scientific material."""
    return (
        item.get("id"), item.get("measurement"), item.get("scope"), item.get("adoption"),
        code_key(item.get("included_codes")),
    )


def same_material(left, right):
    return (
        left is not None
        and right is not None
        and material_identity(left) == material_identity(right)
    )


def same_materials(left, right):
    return len(left) == len(right) and all(
        same_material(a, b) for a, b in zip(left, right, strict=True)
    )


def plan_input_materials(plan):
    """Current material readings selected by the saved response and predictor roles."""
    definition = plan["definition"]
    selected = {definition["y_id"], *(term["variable_id"] for term in definition["terms"])}
    return [item for item in plan["variables"] if item["measurement"]["id"] in selected]


def same_plan_materials(left, right):
    """Compare material adoptions selected by the model roles."""

    def selected(plan):
        return sorted(plan_input_materials(plan), key=lambda material: material["id"])

    return same_materials(selected(left), selected(right))


def same_plan_inputs(left, right):
    """Compare executable design and its selected material adoptions."""
    return left["definition"] == right["definition"] and same_plan_materials(left, right)


def excluded(exclusion, material):
    return exclusion["id"] == (
        material["id"] if exclusion["kind"] == "material" else material["measurement"]["id"]
    )


def publish_materials(record, values, *, restore_excluded=False, readings=None, origins=None):
    from sqlalchemy.orm import object_session

    from grammosaic.research.measurement_interpretations import saved_reading, store_for

    # Repeated source selection may reuse identical content, never just matching scopes.
    store = store_for(object_session(record))
    for index, value in enumerate(values):
        if (origins or {}).get(value["id"]):
            continue
        reading = (readings or {}).get(value["measurement"]["id"])
        for existing in record.payload["materials"]:
            if existing["id"] == value["id"]:
                break
            if (
                existing["measurement"] != value["measurement"]
                or existing["scope"] != value["scope"]
                or code_key(existing.get("included_codes")) != code_key(value.get("included_codes"))
            ):
                continue
            adopted = saved_reading(store, record.id, existing)
            if reading and adopted and adopted.interpretation_refs == reading.interpretation_refs:
                values[index] = deepcopy(existing)
                break
    exclusions = record.payload["exclusions"]
    affected = [entry for entry in exclusions if any(excluded(entry, value) for value in values)]
    if affected and not restore_excluded:
        raise ConflictError("所选材料或测量已明确排除，请先解除排除再取用。")
    from grammosaic.research.measurement_interpretations import adopt_materials

    adopt_materials(record, values, readings=readings, origins=origins)
    refresh_materials(record, values)
    record.payload = {
        **record.payload,
        "bag": list(dict.fromkeys([*record.payload["bag"], *[v["id"] for v in values]])),
        "exclusions": [entry for entry in exclusions if entry not in affected],
    }


def refresh_materials(record, values):
    """Update current readers and editable plans, leaving executions and attachments alone."""
    registry = {value["id"]: value for value in record.payload["materials"]}
    updates = {value["id"]: value for value in values}
    changed = {key for key, value in updates.items() if not same_material(registry.get(key), value)}
    registry.update(updates)
    plans = deepcopy(record.payload["plans"])
    for plan in plans:
        ids = {item["id"] for item in plan["variables"]}
        plan["variables"] = [deepcopy(updates.get(item["id"], item)) for item in plan["variables"]]
        if ids & changed:
            plan["version"] += 1
            selected = plan_input_materials(plan)
            if any(item["id"] in changed for item in selected):
                scope = derive_scope(selected, strict=False)
                plan["scope"] = scope.model_dump(mode="json") if scope else None
                plan["preparation_job_id"] = None
                plan["analysis_plan_id"] = None
    record.payload = {**record.payload, "materials": list(registry.values()), "plans": plans}


def execution_materials(session, record, identities, supplied=None):
    """Resolve current inputs or an explicit working copy's retained adoption."""
    current = saved_materials(record.payload, identities)
    if supplied is None:
        return deepcopy(current)
    from grammosaic.research.measurement_interpretations import saved_reading, store_for

    copies = [value.model_dump(mode="json") for value in supplied]
    if [value["id"] for value in copies] != list(identities):
        raise InvalidInputError("Working inputs must match the selected materials in order")
    store = store_for(session)
    for original, value in zip(current, copies, strict=True):
        if value["measurement"] != original["measurement"] or not value.get("adoption"):
            raise InvalidInputError("Working inputs require their saved measurement and adoption")
        reading = saved_reading(store, record.id, value)
        if reading is None or value["adoption"]["id"] != value["id"]:
            raise InvalidInputError("Working input adoption belongs to a different material")
        if value["scope"]["kind"] != reading.measurement.object_kind:
            raise InvalidInputError("Working input scope must match its measurement object kind")
    return copies


def saved_materials(payload, identities):
    """Resolve saved research materials without consulting the transient UI trial."""
    items = {item["id"]: item for item in payload["materials"]}
    if len(set(identities)) != len(identities) or not set(identities) <= items.keys():
        raise ConflictError("请选择本研究中不重复的已保存材料")
    return [items[identity] for identity in identities]


def scope_materials(service, owner, research_id, command, *, task_context=None):
    from sqlalchemy import text

    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.research.material_scope import normalize_scope
    from grammosaic.research.operation_basis import record_operation, resolve_basis
    from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
    from grammosaic.research.workspace import now

    digest = request_digest("scope_materials", research_id, None, command.model_dump(mode="json"))
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        basis = resolve_basis(session, record, command.operation_basis)
        inputs = execution_materials(session, record, command.material_ids, command.input_materials)
        if not command.save_as_new and command.input_materials is not None:
            current = saved_materials(record.payload, command.material_ids)
            if any(
                a.get("adoption") != b.get("adoption") for a, b in zip(inputs, current, strict=True)
            ):
                raise ConflictError("材料已更新，请刷新后保存，或将当前尝试另存为材料。")
        if any(item["scope"]["kind"] != command.scope.kind for item in inputs):
            raise ConflictError("材料范围须属于测量自身侧别")
        scope = normalize_scope(service.exploration_assets(), command.scope)
        values = [
            material_for(
                {
                    "measurement": item["measurement"],
                    "name": item["name"],
                    "scope": scope.model_dump(mode="json"),
                    "included_codes": item.get("included_codes"),
                },
                identity=None if command.save_as_new else item["id"],
            )
            for item in inputs
        ]
        publish_materials(
            record,
            values,
            origins={value["id"]: original for value, original in zip(values, inputs, strict=True)},
        )
        record.updated_at = now()
        result = {"materials": values}
        record_operation(
            session,
            record,
            operation_id=command.operation_id,
            operation="material_scope_saved",
            basis=basis,
            inputs=inputs,
            outputs=values,
            targets=[{"kind": "material", "id": value["id"]} for value in values],
            origin=service.choice_origin(session, task),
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


def select_material_categories(service, owner, research_id, command, *, task_context=None):
    """Save category eligibility while retaining the material's complete adopted reading."""
    from sqlalchemy import text

    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.data.measurements.selection import validate_included_codes
    from grammosaic.research.measurement_interpretations import saved_reading, store_for
    from grammosaic.research.operation_basis import record_operation, resolve_basis
    from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
    from grammosaic.research.workspace import now

    digest = request_digest(
        "select_material_categories", research_id, None, command.model_dump(mode="json")
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        basis = resolve_basis(session, record, command.operation_basis)
        inputs = execution_materials(
            session,
            record,
            [command.material_id],
            [command.input_material] if command.input_material is not None else None,
        )
        original = inputs[0]
        if not command.save_as_new and command.input_material is not None:
            current = saved_materials(record.payload, [command.material_id])[0]
            if original.get("adoption") != current.get("adoption"):
                raise ConflictError("材料已更新，请刷新后保存，或将当前尝试另存为材料。")
        reading = saved_reading(store_for(session), research_id, original)
        if reading is None:
            raise InvalidInputError("Category selection requires the material's adopted reading")
        try:
            validate_included_codes(reading.measurement, command.included_codes)
        except ValueError as exc:
            raise InvalidInputError(str(exc)) from exc
        # Category eligibility is a typed set. Preserve the retained adoption's
        # serialization when only order changes, including for working copies.
        from grammosaic.data.measurements.models import ContentReference

        adopted_codes = (
            store_for(session)
            .adoption_content(research_id, ContentReference.model_validate(original["adoption"]))
            .included_codes
        )
        included_codes = command.included_codes
        if (
            adopted_codes is not None
            and included_codes is not None
            and {code_key(code) for code in adopted_codes}
            == {code_key(code) for code in included_codes}
        ):
            included_codes = adopted_codes
        value = material_for(
            {
                key: value
                for key, value in {**original, "included_codes": included_codes}.items()
                if key != "id"
            },
            identity=None if command.save_as_new else original["id"],
        )
        values = [value]
        publish_materials(record, values, origins={value["id"]: original})
        record.updated_at = now()
        result = {"materials": values}
        from grammosaic.research.adoption_changes import category_change_receipt

        result["change"] = category_change_receipt(session, research_id, original, value)
        record_operation(
            session,
            record,
            operation_id=command.operation_id,
            operation="material_categories_saved",
            basis=basis,
            inputs=inputs,
            outputs=values,
            targets=[{"kind": "material", "id": value["id"]}],
            origin=service.choice_origin(session, task),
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
