"""Material identity, scope composition and trial reading share one contract."""

from copy import deepcopy
from uuid import uuid4

from grammosaic.data.measurements.semantics import code_key
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.objects import CombinedMaterialScope, Material, MaterialContent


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


def derive_scope(materials):
    scopes = {}
    for value in materials:
        if hasattr(value, "model_dump"):
            value = value.model_dump(mode="json")
        content = normalized_content({key: value[key] for key in ("measurement", "name", "scope")})
        scope = content["scope"]
        side = scope["kind"]
        if side in scopes and scopes[side] != scope:
            raise ConflictError(
                "同侧材料范围不一致，请统一所选材料范围："
                + ", ".join(v.name if hasattr(v, "name") else v["name"] for v in materials)
            )
        scopes[side] = scope
    return CombinedMaterialScope(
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


def excluded(exclusion, material):
    return exclusion["id"] == (
        material["id"] if exclusion["kind"] == "material" else material["measurement"]["id"]
    )


def require_available(payload, materials):
    """Check explicit exclusions independently of display or shelf membership."""
    if any(
        excluded(entry, value)
        for value in materials
        for entry in payload.get("exclusions", ())
    ):
        raise ConflictError("所选材料或测量已明确排除，请先解除排除再取用。")


def matching_material(store, record, value, reading, *, include_excluded=False):
    """Pick a current registration for the same reading, scope and category selection.

    Prefer an already pinned copy. Publication also needs an excluded exact match
    as a last resort so a new ID cannot silently bypass the exclusion.
    """
    from grammosaic.research.measurement_interpretations import saved_reading

    if reading is None:
        return None
    pinned = set(record.payload["bag"])
    codes = code_key(value.get("included_codes"))
    saved = blocked = None
    for item in record.payload["materials"]:
        if (
            item.get("reference_only")
            or item["measurement"] != value["measurement"]
            or item["scope"] != value["scope"]
            or code_key(item.get("included_codes")) != codes
        ):
            continue
        unavailable = any(excluded(entry, item) for entry in record.payload["exclusions"])
        if unavailable and not include_excluded:
            continue
        adopted = saved_reading(store, record.id, item)
        if (
            not adopted
            or adopted.measurement_ref != reading.measurement_ref
            or adopted.interpretation_refs != reading.interpretation_refs
        ):
            continue
        if unavailable:
            blocked = blocked or item
        elif item["id"] in pinned:
            return item
        else:
            saved = saved or item
    return saved or blocked


def publish_materials(record, values, *, restore_excluded=False, readings=None, origins=None):
    from sqlalchemy.orm import object_session

    from grammosaic.research.measurement_interpretations import store_for

    # Repeated source selection may reuse identical content, never just matching scopes.
    store = store_for(object_session(record))
    registered = {item["id"] for item in record.payload["materials"]}
    for index, value in enumerate(values):
        if value.get("reference_only"):
            value = values[index] = {k: v for k, v in value.items() if k != "reference_only"}
        if value["id"] in registered or (origins or {}).get(value["id"]):
            continue
        reading = (readings or {}).get(value["measurement"]["id"])
        existing = matching_material(store, record, value, reading, include_excluded=True)
        if existing:
            values[index] = deepcopy(existing)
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
    """Update only current readings. Executions retain their original material revisions."""
    registry = {value["id"]: value for value in record.payload["materials"]}
    updates = {value["id"]: value for value in values}
    registry.update(updates)
    record.payload = {**record.payload, "materials": list(registry.values())}


def _material_inputs(payload, identities, supplied, *, overwrite=False):
    """Bind each working copy to a saved material before applying any edits."""
    current = saved_materials(payload, identities)
    require_available(payload, current)
    if supplied is None:
        return deepcopy(current)

    copies = [
        material_for(
            value.model_dump(mode="json", exclude={"id", "reference_only"}), identity=value.id
        )
        for value in supplied
    ]
    if [value["id"] for value in copies] != list(identities):
        raise InvalidInputError("Working inputs must match the selected materials in order")
    for original, value in zip(current, copies, strict=True):
        if value["measurement"] != original["measurement"] or not value.get("adoption"):
            raise InvalidInputError("Working inputs require their saved measurement and adoption")
        if value["adoption"]["id"] != value["id"]:
            raise InvalidInputError("Working input adoption belongs to a different material")
        if overwrite and value["adoption"] != original.get("adoption"):
            raise ConflictError("材料已更新，请刷新后保存，或将当前尝试另存为材料。")
        if original.get("reference_only"):
            value["reference_only"] = True
    return copies


def check_material_selection(store, research_id, material):
    """Validate the effective selection against the exact retained definition."""
    from grammosaic.research.measurement_interpretations import saved_adoption

    adoption = saved_adoption(store, research_id, material)
    if adoption is None:
        raise InvalidInputError("Working inputs require their saved measurement and adoption")
    definition = store.definition(adoption.measurement)
    if material["scope"]["kind"] != definition.object_kind:
        raise InvalidInputError("Working input scope must match its measurement object kind")
    if any(
        not entry.strip()
        for values in material["scope"].values()
        if isinstance(values, list)
        for entry in values
    ):
        raise InvalidInputError("材料范围中的分类节点或社会 Area 不能为空。")
    codes = material.get("included_codes")
    validate_categories(definition, codes)
    # Keep the retained serialization for a reorder of the same typed set.
    if (
        codes is not None
        and adoption.included_codes is not None
        and {code_key(c) for c in codes} == {code_key(c) for c in adoption.included_codes}
    ):
        material["included_codes"] = adoption.included_codes
    return adoption


def validate_categories(definition, codes):
    from grammosaic.data.measurements.selection import validate_included_codes

    try:
        validate_included_codes(definition, codes)
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc


def working_copies(store, study, payload, identities, supplied):
    """Pair each explicit copy with the exact version against which it was checked."""
    copies = _material_inputs(payload, identities, supplied)
    return [(item, check_material_selection(store, study, item)) for item in copies]


def execution_materials(session, record, identities, supplied=None):
    """Resolve current inputs or an explicit working copy's retained adoption."""
    from grammosaic.research.measurement_interpretations import store_for

    if supplied is None:
        return _material_inputs(record.payload, identities, None)
    copies = working_copies(store_for(session), record.id, record.payload, identities, supplied)
    return [item for item, _ in copies]


def saved_materials(payload, identities):
    """Resolve saved research materials without consulting the transient UI trial."""
    items = {item["id"]: item for item in payload["materials"]}
    if len(set(identities)) != len(identities):
        raise ConflictError("同一份已保存材料被重复选择，请只选择一次。")
    if not set(identities) <= items.keys():
        raise ConflictError("本研究中找不到所选材料。请先保存材料，再用保存时返回的材料编号选择。")
    return [items[identity] for identity in identities]


def scope_materials(service, owner, research_id, command, *, task_context=None):
    return _save_selection(
        service, owner, research_id, command, task_context,
        identities=command.material_ids,
        supplied=command.input_materials,
        changes={"scope": command.scope},
    )


def select_material_categories(service, owner, research_id, command, *, task_context=None):
    return _save_selection(
        service, owner, research_id, command, task_context,
        identities=[command.material_id],
        supplied=[command.input_material] if command.input_material is not None else None,
        changes={"included_codes": command.included_codes},
    )


def _save_selection(
    service, owner, research_id, command, task_context, *, identities, supplied, changes
):
    """Check the whole effective material before publishing any member of the edit."""
    from sqlalchemy import text

    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.research.adoption_changes import category_change_receipt
    from grammosaic.research.measurement_interpretations import store_for
    from grammosaic.research.operation_basis import record_operation, resolve_basis
    from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
    from grammosaic.research.workspace import now

    rescope = "scope" in changes
    digest = request_digest(
        "scope_materials" if rescope else "select_material_categories",
        research_id,
        None,
        command.model_dump(mode="json"),
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        basis = resolve_basis(session, record, command.operation_basis)
        inputs = _material_inputs(
            record.payload, identities, supplied, overwrite=not command.save_as_new
        )
        if rescope and any(item["scope"]["kind"] != command.scope.kind for item in inputs):
            raise ConflictError("材料范围须属于测量自身侧别")
        edited = [Material.model_validate({**item, **changes}) for item in inputs]
        service.normalize_material_scopes(edited, ())
        store = store_for(session)
        values = []
        for item in edited:
            value = item.model_dump(mode="json")
            check_material_selection(store, record.id, value)
            if command.save_as_new:
                value.pop("id")
                value.pop("reference_only", None)
                value = material_for(value)
            values.append(value)
        publish_materials(
            record,
            values,
            origins={value["id"]: original for value, original in zip(values, inputs, strict=True)},
        )
        record.updated_at = now()
        result = {"materials": values}
        if not rescope:
            result["change"] = category_change_receipt(session, research_id, inputs[0], values[0])
        record_operation(
            session,
            record,
            operation_id=command.operation_id,
            operation="material_scope_saved" if rescope else "material_categories_saved",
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
