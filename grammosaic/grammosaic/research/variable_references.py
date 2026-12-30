"""Resolve an exact variable citation without treating a new catalogue as an old source."""

from typing import Literal

from sqlalchemy import func, literal_column, select, true

from grammosaic.data.measurements.models import ContentReference, MeasurementDefinition
from grammosaic.data.measurements.semantics import same_declaration
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.material_versions import SourceMeasurementReading, store_for
from grammosaic.research.measurement_interpretations import (
    definition_reading,
    saved_product_readings,
)
from grammosaic.research.objects import Measurement
from grammosaic.storage.workspace import ArtifactRow, EventRow, TaskRow


class VariableDefinitionRequest(Model):
    measurement: Measurement
    adoption: ContentReference | None = None
    definition: ContentReference | None = None


class VariableDefinitionComparison(Model):
    status: Literal["exact", "equivalent", "changed", "unverified"]
    original: SourceMeasurementReading | None
    current: SourceMeasurementReading | None
    current_measurement: Measurement | None


def _saved_definition(store, study, card, reference, interpretations=()):
    if reference.id != card.id:
        raise InvalidInputError("原定义与所选变量不一致。")
    definition = store.definition(reference)
    if definition.research_id not in (None, study):
        raise KeyError("Definition outside this study")
    readings = [store.interpretation(item) for item in interpretations]
    if any(r.measurement != reference or r.research_id not in (None, study) for r in readings):
        raise ConflictError("原判读与变量定义不一致。")
    return definition_reading(definition, readings)


def _read_receipt(session, study, card):
    """Only successful first-party variable returns can attest a catalogue/definition pair."""
    payload = ArtifactRow.payload
    items = func.json_each(payload, "$.data.items").table_valued("value")
    query = (
        select(
            func.json_extract(items.c.value, "$.definition"),
            func.json_extract(items.c.value, "$.measurement_ref"),
        )
        .select_from(ArtifactRow)
        .join(TaskRow)
        .join(items, true())
        .where(
            TaskRow.research_id == study,
            func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False),
            func.json_extract(payload, literal_column("'$.tool'")) == "variables.read",
            func.json_extract(payload, literal_column("'$.status'")) == "ok",
            func.json_extract(payload, "$.research_id") == study,
            func.json_extract(payload, "$.result_ref") == ArtifactRow.ref,
            func.json_extract(items.c.value, "$.measurement.id") == card.id,
            func.json_extract(items.c.value, "$.measurement.sha256") == card.sha256,
        )
    )
    original = None
    for raw, ref in session.execute(query.distinct()):
        definition = MeasurementDefinition.model_validate_json(raw)
        reference = ContentReference.model_validate_json(ref)
        if (
            definition.id != card.id
            or definition.research_id is not None
            or content_reference(definition) != reference
            or original is not None
            and original.measurement_ref != reference
        ):
            raise ConflictError("变量读取回执中的定义与所存依据不一致，无法确认原定义。")
        # A card by itself does not select any one reader's interpretation.
        original = definition_reading(definition, [])
    return original


def _original(session, record, request):
    """A preview may name an adoption. A new send has only its server-resolved card."""
    from grammosaic.research.history_reading import visible_generation

    store, study, card = store_for(session), record.id, request.measurement
    if request.adoption:
        adoption = store.adoption_content(study, request.adoption)
        if request.definition and request.definition != adoption.measurement:
            raise InvalidInputError("材料采用与原定义不一致。")
        return _saved_definition(store, study, card, adoption.measurement, adoption.interpretations)
    for material in record.payload["materials"]:
        if material["measurement"] == card.model_dump() and material.get("adoption"):
            ref = ContentReference.model_validate(material["adoption"])
            adoption = store.adoption_content(study, ref)
            return _saved_definition(store, study, card, adoption.measurement)
    if original := _read_receipt(session, study, card):
        return original
    # A user may have attached a variable without ever asking the assistant to read it.
    entries = func.json_each(EventRow.payload, "$.data.references").table_valued("value")
    ref = session.scalar(
        select(func.json_extract(entries.c.value, "$.original_definition"))
        .select_from(EventRow)
        .join(TaskRow)
        .join(entries, true())
        .where(
            TaskRow.research_id == study,
            *visible_generation(EventRow.generation),
            EventRow.payload["kind"].as_string() == "message",
            EventRow.payload["data"]["role"].as_string() == "user",
            func.json_extract(entries.c.value, "$.kind") == "variable",
            func.json_extract(entries.c.value, "$.request.measurement.id") == card.id,
            func.json_extract(entries.c.value, "$.request.measurement.sha256") == card.sha256,
            func.json_type(entries.c.value, "$.original_definition") == "object",
        )
        .limit(1)
    )
    if ref:
        return _saved_definition(store, study, card, ContentReference.model_validate_json(ref))
    return None


def compare_variable(service, owner, study, request):
    """Compare definitions only. Observation, sample and tree checks belong to the use."""
    card = request.measurement
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        product = next(
            (
                p["measurement"]
                for p in record.payload["products"]
                if p["measurement"]["id"] == card.id
            ),
            None,
        )
        if product:
            installed = Measurement.model_validate(product)
            current = saved_product_readings(session, study, {card.id})[card.id]
        else:
            service.evidence.check()
            entry = service.evidence.cards.get(card.id)
            installed = Measurement(id=card.id, sha256=entry["sha256"]) if entry else None
            current = (
                definition_reading(service.evidence.foundation.definition(card.id), [])
                if installed
                else None
            )
        if card == installed and not request.adoption:
            original = current
        else:
            try:
                original = _original(session, record, request)
            except (KeyError, ValueError):
                original = None
        if request.definition and original and request.definition != original.measurement_ref:
            raise InvalidInputError("所选定义与原变量依据不一致。")
    if original is None or current is None:
        status = "unverified"
    elif card == installed and original.measurement_ref == current.measurement_ref:
        status = "exact"
    elif not product and same_declaration(original.measurement, current.measurement):
        status = "equivalent"
    else:
        status = "changed"
    return VariableDefinitionComparison(
        status=status, original=original, current=current, current_measurement=installed
    )


def variable_snapshot(service, owner, study, request, definitions):
    """Keep the citation in request and give the next operation only a proven card."""
    from grammosaic.research.discussion_contracts import VariableSnapshot

    comparison = compare_variable(
        service, owner, study, VariableDefinitionRequest(measurement=request.measurement)
    )
    identity = request.measurement.id
    if comparison.status == "changed":
        raise ConflictError(f"{identity} 的定义或编码已变化。请核对两版定义再选择变量。")
    if not comparison.current:
        raise ConflictError(f"现库没有 {identity}。仍可查看原讨论和已保存的成果。")
    if comparison.status == "unverified":
        raise ConflictError(f"无法核实 {identity} 引用时的定义。请查看原讨论或选择现库变量。")
    reading = comparison.original
    if definitions is not None and reading.measurement.research_id is None:
        definitions[reading.measurement_ref.digest] = reading.measurement
    return VariableSnapshot(
        request=request,
        value=comparison.current_measurement,
        original_definition=reading.measurement_ref,
    ).model_dump(mode="json")


def save_definitions(session, definitions):
    """Write only inside an accepted message's transaction, once per distinct definition."""
    if definitions:
        store = store_for(session)
        for definition in definitions.values():
            store.save_definition(definition)
