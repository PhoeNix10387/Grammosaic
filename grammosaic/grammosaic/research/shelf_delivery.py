"""Expert-requested reusable materials in a persistent research delegation."""

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import text

from grammosaic.errors import InvalidAuthorizationError, InvalidInputError, StaleVersionError
from grammosaic.platform.contracts import Model
from grammosaic.research.materials import excluded, same_material
from grammosaic.research.objects import Material, Measurement


class ShelfRequest(Model):
    label: str = Field(min_length=1, max_length=240)
    excerpt: str = Field(min_length=1, max_length=3000)
    material_kind: Literal["derived", "source"]


class ShelfDeliveryItem(ShelfRequest):
    id: str
    version: int = Field(ge=1)
    source_message_event_id: int | None
    material: Material | None = None
    withdrawn: bool = False


class RequireShelfMaterial(ShelfRequest):
    action: Literal["require"]


class ExistingShelfItem(Model):
    item_id: str = Field(min_length=1)
    expected_version: int = Field(ge=1)


class ReviseShelfMaterial(ExistingShelfItem, ShelfRequest):
    action: Literal["revise"]


class WithdrawShelfMaterial(ExistingShelfItem):
    action: Literal["withdraw"]
    excerpt: str = Field(min_length=1, max_length=3000)


class SelectShelfMaterial(ExistingShelfItem):
    action: Literal["select"]
    material_id: str = Field(min_length=1)
    measurement: Measurement


ShelfChange = Annotated[
    RequireShelfMaterial | ReviseShelfMaterial | WithdrawShelfMaterial | SelectShelfMaterial,
    Field(discriminator="action"),
]


class ShelfDeliveryUpdate(Model):
    changes: list[ShelfChange] = Field(min_length=1)


def new_item(request, text, event_id):
    if not request.excerpt.strip() or request.excerpt not in text:
        raise InvalidAuthorizationError("Quote the actual expert's shelf instruction")
    if not request.label.strip():
        raise InvalidInputError("Name the requested reusable material")
    return ShelfDeliveryItem(
        id="shelf:" + uuid4().hex,
        version=1,
        label=request.label,
        excerpt=request.excerpt,
        material_kind=request.material_kind,
        source_message_event_id=event_id,
    )


def _registered_material(payload, identity):
    """A pin is presentation state. Delivery depends on the reusable adoption."""
    material = next((value for value in payload["materials"] if value["id"] == identity), None)
    if not material or material.get("reference_only") or not material.get("adoption"):
        return None
    if any(
        excluded(exclusion, material) for exclusion in payload.get("exclusions", [])
    ):
        return None
    return material


def pending_shelf_items(payload, delegation):
    """Requested adoptions that have been removed, excluded, changed or never delivered."""
    for item in delegation.get("shelf_delivery", []):
        if item["withdrawn"]:
            continue
        selected = item["material"]
        if selected is None or not same_material(
            selected, _registered_material(payload, selected["id"])
        ):
            yield item


def require_shelf_delivery(record, delegation):
    missing = [
        f"{item['label']} ({item['id']}, v{item['version']})"
        for item in pending_shelf_items(record.payload, delegation)
    ]
    if missing:
        raise InvalidInputError(
            "Requested reusable materials are missing, excluded or changed: "
            + "; ".join(missing)
            + ". Save the requested materials and select their exact material IDs for delivery."
        )


def _items(delegation):
    items = (
        ShelfDeliveryItem.model_validate(value) for value in delegation.get("shelf_delivery", [])
    )
    return {item.id: item for item in items}


def _item(items, change):
    item = items.get(change.item_id)
    if item is None or item.version != change.expected_version:
        raise StaleVersionError("Read the current shelf delivery item and its version")
    return item


def _select(session, record, items, change):
    from grammosaic.research.measurement_interpretations import saved_reading, store_for

    item = _item(items, change)
    if item.withdrawn:
        raise InvalidInputError("The expert withdrew this shelf delivery item")
    material = _registered_material(record.payload, change.material_id)
    if material is not None and material["measurement"] != change.measurement.model_dump():
        raise InvalidInputError(
            "The shelf material does not carry the exact requested measurement identity"
        )
    reading = saved_reading(store_for(session), record.id, material) if material else None
    if reading is None:
        raise InvalidInputError(
            "Select an available saved adoption by exact material ID in this study"
        )
    definition = reading.measurement
    if item.material_kind == "derived":
        if definition.derivation is None or definition.research_id != record.id:
            raise InvalidInputError(
                "This delivery item requires a saved derivation in this research"
            )
    elif definition.derivation is not None:
        raise InvalidInputError("This delivery item requires the saved source measurement")
    if any(
        other.id != item.id
        and not other.withdrawn
        and other.material is not None
        and other.material.id == change.material_id
        for other in items.values()
    ):
        raise InvalidInputError("Select a distinct material for each delivery item")
    items[item.id] = item.model_copy(update={"material": Material.model_validate(material)})
    return reading.model_dump(mode="json")


def select_code_material(session, record, task, item, material):
    from grammosaic.research.autoresearch import active_for_task
    from grammosaic.research.delegations import put

    delegation = active_for_task(record, task)
    if delegation is None:
        raise InvalidAuthorizationError("Shelf delivery requires an active research delegation")
    items = _items(delegation)
    reading = _select(
        session,
        record,
        items,
        SelectShelfMaterial(
            action="select",
            **item.model_dump(),
            material_id=material["id"],
            measurement=material["measurement"],
        ),
    )
    selected = items[item.item_id].model_dump(mode="json")
    put(
        record,
        {
            **delegation,
            "shelf_delivery": [value.model_dump(mode="json") for value in items.values()],
        },
    )
    return {"item": selected, "reading": reading}


def update(service, owner, research_id, command, *, task_context):
    from grammosaic.app.research.user_messages import bound_user_message
    from grammosaic.research.autoresearch import active_for_task
    from grammosaic.research.delegations import put

    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        delegation = active_for_task(record, task)
        if delegation is None:
            raise InvalidAuthorizationError("Shelf delivery requires an active research delegation")
        items = _items(delegation)
        readings = {}
        message = (
            bound_user_message(session, task)
            if any(change.action != "select" for change in command.changes)
            else None
        )
        request = message.text if message else delegation["request"]
        event_id = message.event_id if message else delegation["message_event_id"]
        for change in command.changes:
            if change.action == "select":
                readings[change.item_id] = _select(session, record, items, change)
                continue
            if not change.excerpt.strip() or change.excerpt not in request:
                raise InvalidAuthorizationError("Quote the actual expert's shelf instruction")
            if change.action == "require":
                if any(
                    item.label == change.label
                    and item.source_message_event_id == event_id
                    and item.excerpt == change.excerpt
                    and item.material_kind == change.material_kind
                    for item in items.values()
                ):
                    continue
                item = new_item(change, request, event_id)
                items[item.id] = item
                continue
            item = _item(items, change)
            if event_id is None or event_id <= (item.source_message_event_id or 0):
                raise InvalidAuthorizationError("Revising a shelf item requires newer expert input")
            if change.action == "revise" and not change.label.strip():
                raise InvalidInputError("Name the requested reusable material")
            items[item.id] = item.model_copy(
                update={
                    "version": item.version + 1,
                    "source_message_event_id": event_id,
                    "excerpt": change.excerpt,
                    "label": change.label if change.action == "revise" else item.label,
                    "material_kind": (
                        change.material_kind if change.action == "revise" else item.material_kind
                    ),
                    "material": None,
                    "withdrawn": change.action == "withdraw",
                }
            )
        values = [item.model_dump(mode="json") for item in items.values()]
        put(record, {**delegation, "shelf_delivery": values})
        session.commit()
        return {"items": values, "readings": readings}
