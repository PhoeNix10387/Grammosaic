"""Material identity, scope composition and publication of working copies."""

from copy import deepcopy
from uuid import uuid4

from grammosaic.data.measurements.models import Adoption
from grammosaic.data.measurements.semantics import code_key
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.material_versions import (
    check_material_selection,
    saved_adoption,
    store_for,
    validate_categories,
)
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
    """Products are immutable. Public columns are checked against the source when read."""
    products = {p["measurement"]["id"]: p["measurement"] for p in payload.get("products", ())}
    for item in materials:
        card = item["measurement"]
        if card["id"] in products and products[card["id"]] != card:
            raise ConflictError("加工产物身份不一致")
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
    if reading is None:
        return None
    pinned = set(record.payload["bag"])
    codes = code_key(value.get("included_codes"))
    saved = blocked = None
    for item in record.payload["materials"]:
        if (
            item["measurement"] != value["measurement"]
            or item["scope"] != value["scope"]
            or code_key(item.get("included_codes")) != codes
        ):
            continue
        unavailable = any(excluded(entry, item) for entry in record.payload["exclusions"])
        if unavailable and not include_excluded:
            continue
        adopted = saved_adoption(store, record.id, item)
        if (
            not adopted
            or adopted.measurement != reading.measurement_ref
            or adopted.interpretations != reading.interpretation_refs
        ):
            continue
        if unavailable:
            blocked = blocked or item
        elif item["id"] in pinned:
            return item
        else:
            saved = saved or item
    return saved or blocked


def adopt_materials(store, record, values, *, readings=None, origins=None, actor=None):
    """Save each material's actual reading, including edits and explicit working copies."""
    from grammosaic.research.adoption_changes import record_change

    previous = {item["id"]: item.get("adoption") for item in record.payload["materials"]}
    for material in values:
        origin = (origins or {}).get(material["id"])
        if origin is not None:
            # Selection edits retain the checked version even when saved under a new ID.
            measurement = origin.measurement
            refs = origin.interpretations
        else:
            selected = (readings or {}).get(material["measurement"]["id"])
            if selected is None:
                raise InvalidInputError("Material adoption requires its actual measurement reading")
            if selected.measurement.object_kind != material["scope"]["kind"]:
                raise InvalidInputError("Material scope must match the measurement object kind")
            validate_categories(selected.measurement, material.get("included_codes"))
            measurement = selected.measurement_ref
            refs = selected.interpretation_refs
            # Derived content was registered with its frozen inputs by register_product.
            if selected.measurement.derivation is None:
                store.save_definition(selected.measurement)
                for reading in selected.interpretations:
                    store.save_interpretation(reading)
        adoption = Adoption(
            research_id=record.id,
            material_id=material["id"],
            measurement=measurement,
            interpretations=refs,
            scope=material["scope"],
            included_codes=material.get("included_codes"),
            representation=origin.representation if origin else {},
            reason=origin.reason if origin else "Material selected for this research",
        )
        material["adoption"] = store.adopt(adoption).model_dump(mode="json")
        record_change(record, material, previous.get(material["id"]), origin=actor)


def publish_materials(
    record, values, *, restore_excluded=False, readings=None, origins=None, actor=None
):
    from sqlalchemy.orm import object_session

    # Repeated source selection may reuse identical content, never just matching scopes.
    store = store_for(object_session(record))
    registered = {item["id"]: item for item in record.payload["materials"]}
    pending = []
    for index, value in enumerate(values):
        if value["id"] in (origins or {}):
            pending.append(value)
            continue
        if current := registered.get(value["id"]):
            # Reopening a saved ID only changes its presence on the shelf.
            if (
                not same_material(current, value)
                or saved_adoption(store, record.id, current) is None
            ):
                raise ConflictError("材料已更新，请刷新后重新选择。")
            values[index] = deepcopy(current)
            continue
        reading = (readings or {}).get(value["measurement"]["id"])
        existing = matching_material(store, record, value, reading, include_excluded=True)
        if existing:
            values[index] = deepcopy(existing)
        else:
            pending.append(value)
    exclusions = record.payload["exclusions"]
    affected = [entry for entry in exclusions if any(excluded(entry, value) for value in values)]
    if affected and not restore_excluded:
        raise ConflictError("所选材料或测量已明确排除，请先解除排除再取用。")

    if pending:
        adopt_materials(store, record, pending, readings=readings, origins=origins, actor=actor)
        refresh_materials(record, pending)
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
            value.model_dump(mode="json", exclude={"id"}), identity=value.id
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
        if overwrite:
            if value["adoption"] != original.get("adoption"):
                raise ConflictError("材料已更新，请刷新后保存，或将当前尝试另存为材料。")
            # Renames are independent of the adoption. Editing a selection never renames it.
            value["name"] = original["name"]
    return copies


def working_copies(store, study, payload, identities, supplied):
    """Pair each explicit copy with the exact version against which it was checked."""
    copies = _material_inputs(payload, identities, supplied)
    return [check_material_selection(store, study, item) for item in copies]


def saved_materials(payload, identities):
    """Resolve saved research materials in the requested order."""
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

    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research.adoption_changes import category_change_receipt
    from grammosaic.research.operation_basis import record_operation, resolve_basis
    from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result
    from grammosaic.storage.workspace import ReceiptRecord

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
        values, origins = [], {}
        for item in edited:
            value = item.model_dump(mode="json")
            column = check_material_selection(store, record.id, value)
            if command.save_as_new:
                value = material_for({key: val for key, val in value.items() if key != "id"})
            values.append(value)
            origins[value["id"]] = column.adoption
        origin = service.choice_origin(session, task)
        publish_materials(
            record,
            values,
            actor=origin,
            origins=origins,
        )
        record.updated_at = utc_now_iso()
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
            origin=origin,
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
