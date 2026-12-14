"""Research-scoped readings of measurements, shared by HTTP and assistant tools."""

from pydantic import Field
from sqlalchemy import text

from grammosaic.data.measurements.models import (
    Adoption,
    CategoryInterpretation,
    ContentReference,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.measurements.semantics import (
    code_key,
    default_interpretation,
    validate_interpretation,
)
from grammosaic.data.measurements.store import (
    MeasurementStore,
    content_reference,
)
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.operation_basis import OperationBasis, record_operation, resolve_basis


class SourceMeasurementReading(Model):
    """Definition and available starting interpretations, not an observation export."""

    measurement: MeasurementDefinition
    measurement_ref: ContentReference
    interpretations: list[Interpretation]
    interpretation_refs: list[ContentReference]


class MeasurementReading(SourceMeasurementReading):
    material_id: str
    adopted: bool


class SaveMeasurementInterpretation(Model):
    operation_basis: OperationBasis | None = None
    measurement: ContentReference
    expected_interpretations: list[ContentReference]
    statement: str = Field(min_length=1)
    basis: str = Field(min_length=1)
    category_rules: list[CategoryInterpretation] = Field(default_factory=list)


def store_for(session):
    return MeasurementStore(session.connection().connection.driver_connection)


def restore_material_adoptions(session, record, prior_materials):
    """Match the execution reader to the material versions restored by an edit."""
    before = {item["id"]: item.get("adoption") for item in prior_materials}
    after = {item["id"]: item.get("adoption") for item in record.payload.get("materials", [])}
    store = store_for(session)
    for identity in before.keys() | after.keys():
        ref = after.get(identity)
        if ref != before.get(identity):
            store.restore_current(
                record.id, identity, ContentReference.model_validate(ref) if ref else None
            )


def shared_readings(store, reference):
    exists = store.db.execute(
        "SELECT 1 FROM measurement_definitions WHERE id=? AND digest=?",
        (reference.id, reference.digest),
    ).fetchone()
    return (
        [
            value
            for value in store.interpretations_for(reference)
            if value.author != "deterministic-source-reader"
        ]
        if exists
        else []
    )


def material_in(payload, identity):
    items = payload["materials"] + (payload["trial"]["variables"] if payload.get("trial") else [])
    matches = [item for item in items if item["id"] == identity]
    if not matches:
        raise InvalidInputError("Material is not in this research")
    return matches[0]


def _reading(material_id, definition, readings, adopted):
    return MeasurementReading(
        material_id=material_id,
        measurement=definition,
        measurement_ref=content_reference(definition),
        interpretations=readings,
        interpretation_refs=[content_reference(value) for value in readings],
        adopted=adopted,
    )


def saved_reading(store, research_id, material):
    reference = material.get("adoption")
    if reference:
        try:
            adoption = store.adoption_content(
                research_id, ContentReference.model_validate(reference)
            )
        except KeyError as error:
            raise InvalidInputError(
                "This material adoption is not saved in this research"
            ) from error
    else:
        return None
    if adoption.measurement.id != material["measurement"]["id"]:
        raise ConflictError("Saved interpretation refers to a different material measurement")
    return _reading(
        material["id"],
        store.definition(adoption.measurement),
        [store.interpretation(ref) for ref in adoption.interpretations],
        True,
    )


def _definition_context(definition):
    if not definition:
        return {}
    if len(definition) <= 600:
        return {"definition": definition}
    paragraphs = definition.replace("\r\n", "\n").split("\n\n")
    lead = next(
        (part.strip() for part in paragraphs if part.strip() and not part.strip().startswith("#")),
        definition.strip(),
    )
    return {"definition_excerpt": lead[:600]}


def adopted_context(service, research_id, materials):
    """Project saved meanings of current materials without reading observations."""
    selected = [material for material in materials if material.get("adoption")]
    if not selected:
        return {}
    with service.database.session() as session:
        store = store_for(session)
        result = {}
        for material in selected:
            saved = saved_reading(store, research_id, material)
            result[material["id"]] = {
                "adoption": material["adoption"],
                "measurement": saved.measurement_ref.model_dump(mode="json"),
                **_definition_context(saved.measurement.definition),
                "observation_unit": saved.measurement.observation_unit,
                "scope": material["scope"],
                **(
                    {"included_codes": material["included_codes"]}
                    if material.get("included_codes") is not None
                    else {}
                ),
                "interpretations": [
                    {
                        "reference": ref.model_dump(mode="json"),
                        **value.model_dump(
                            mode="json",
                            include={
                                "author",
                                "statement",
                                "basis",
                                "known_information",
                                "unresolved_information",
                                "category_rules",
                            },
                            exclude_none=True,
                        ),
                    }
                    for ref, value in zip(
                        saved.interpretation_refs, saved.interpretations, strict=True
                    )
                    if value.author != "deterministic-source-reader"
                ],
                "read": {
                    "tool": "measurement.read",
                    "arguments": {"material_id": material["id"]},
                },
            }
            if (
                not saved.measurement.definition
                and saved.measurement.bindings
                and saved.measurement.research_id is None
            ):
                result[material["id"]]["public_source_directory"] = {
                    "tool": "variables.source",
                    "arguments": {"ids": [saved.measurement.id]},
                }
    return result


def read(service, owner, research_id, material_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        material = material_in(record.payload, material_id)
        store = store_for(session)
        saved = saved_reading(store, research_id, material)
        if saved is None:
            raise InvalidInputError(
                "Material has no saved adoption; select the source measurement as a material "
                "before reading its adopted meaning. For source meanings use variables.read."
            )
        return saved


def source_read(service, identifier):
    service.evidence.check()
    definition = service.evidence.foundation.definition(identifier)
    with service.database.session() as session:
        shared = shared_readings(store_for(session), content_reference(definition))
    # A current shared reading is a starting point, not a mutation of an adoption.
    readings = [default_interpretation(definition), *shared]
    return SourceMeasurementReading(
        measurement=definition,
        measurement_ref=content_reference(definition),
        interpretations=readings,
        interpretation_refs=[content_reference(value) for value in readings],
    )


def save(service, owner, research_id, material_id, command, *, task_context=None):
    command = SaveMeasurementInterpretation.model_validate(command)
    current = read(service, owner, research_id, material_id)
    if (
        command.measurement != current.measurement_ref
        or command.expected_interpretations != current.interpretation_refs
    ):
        raise ConflictError("Measurement interpretation changed; reread before updating")
    identity = f"{research_id}:{material_id}:interpretation"
    rules = {
        code_key(rule.code): rule
        for value in current.interpretations
        if value.id == identity
        for rule in value.category_rules
    }
    rules.update((code_key(rule.code), rule) for rule in command.category_rules)
    interpretation = Interpretation(
        id=identity,
        measurement=current.measurement_ref,
        research_id=research_id,
        author=f"task:{task_context['task_id']}" if task_context else f"user:{owner}",
        statement=command.statement,
        basis=command.basis,
        category_rules=list(rules.values()),
    )
    try:
        validate_interpretation(current.measurement, interpretation)
    except ValueError as error:
        raise InvalidInputError(str(error)) from error
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        task = service.check_task(session, research_id, task_context)
        basis = resolve_basis(session, record, command.operation_basis)
        material = material_in(record.payload, material_id)
        store = store_for(session)
        saved = saved_reading(store, research_id, material)
        if saved is not None and saved.interpretation_refs != current.interpretation_refs:
            raise ConflictError("Another operation changed this material interpretation")
        store.save_definition(current.measurement)
        # Keep the actual shared starting point. Later public corrections never replace it.
        readings = [value for value in current.interpretations if value.id != interpretation.id]
        readings.append(interpretation)
        references = [store.save_interpretation(value) for value in readings]
        previous = (
            store.adoption_content(
                research_id, ContentReference.model_validate(material["adoption"])
            )
            if material.get("adoption")
            else None
        )
        reference = store.adopt(
            Adoption(
                research_id=research_id,
                material_id=material_id,
                measurement=current.measurement_ref,
                interpretations=references,
                scope=material["scope"],
                included_codes=material.get("included_codes"),
                representation=previous.representation if previous else {},
                reason=command.basis,
            )
        )
        from grammosaic.research.workspace import now

        updated = {**material, "adoption": reference.model_dump(mode="json")}
        remember_reading(
            record,
            updated,
            current.measurement_ref,
            references,
            origin=service.choice_origin(session, task),
        )
        from grammosaic.research.materials import refresh_materials

        saved_material = any(item["id"] == material_id for item in record.payload["materials"])
        if saved_material:
            refresh_materials(record, [updated])
        else:
            trial = dict(record.payload["trial"])
            trial["variables"] = [
                updated if item["id"] == material_id else item for item in trial["variables"]
            ]
            record.payload = {**record.payload, "trial": trial}
        record.updated_at = now()
        record_operation(
            session,
            record,
            operation_id=f"{material_id}:{reference.digest}",
            operation="interpretation_updated",
            basis=basis,
            before={"material_id": material_id, "adoption": material.get("adoption")},
            after={"material_id": material_id, "adoption": updated["adoption"]},
            targets=[
                {
                    "kind": "material" if saved_material else "trial",
                    "id": material_id if saved_material else record.payload["trial"]["id"],
                }
            ],
            origin=service.choice_origin(session, task),
        )
        session.commit()
    return _reading(material_id, current.measurement, readings, True)


def exploration_inputs(session, research_id, payload, request):
    """Resolve independent material adoptions before any scientific read or join."""
    store = store_for(session)
    identities = list(dict.fromkeys([*request.variables, *(request.sample_variables or [])]))
    copies = {}
    if request.input_materials is not None:
        from grammosaic.research.materials import execution_materials

        supplied = {item.id: item for item in request.input_materials}
        if not set(identities) <= supplied.keys():
            raise InvalidInputError(
                f"Missing working material IDs {sorted(set(identities) - supplied.keys())}; "
                f"available working material IDs: {list(supplied)}. "
                "For current shelf materials, omit input_materials and use their material IDs."
            )
        from types import SimpleNamespace

        copies = {
            item["id"]: item
            for item in execution_materials(
                session,
                SimpleNamespace(id=research_id, payload=payload),
                identities,
                [supplied[identity] for identity in identities],
            )
        }
    selected = []
    for field in (request.variables, request.sample_variables or []):
        if len(field) != len(set(field)):
            raise InvalidInputError("Select each material once per description")
    for identity in identities:
        material = copies.get(identity) or material_in(payload, identity)
        saved = saved_reading(store, research_id, material)
        if saved is None:
            raise InvalidInputError(
                "Selected material has no saved adoption; select the source measurement as "
                "a material before exploring it. For original public observations use "
                "code.execute files of kind observations with measurement_ids."
            )
        selected.append((material, saved))
    return selected


def exploration_readings(session, research_id, payload, request):
    """Resolve measurement-indexed inputs for methods that require unique readings."""
    definitions, readings, states = {}, {}, {}
    for material, saved in exploration_inputs(session, research_id, payload, request):
        measurement_id = material["measurement"]["id"]
        state = saved.interpretation_refs
        if measurement_id in states and states[measurement_id] != state:
            raise InvalidInputError(
                "This method requires one interpretation per measurement. "
                "Joint exploration can read both material IDs; for this method select one "
                "reading or process the materials separately."
            )
        states[measurement_id] = state
        definitions[measurement_id] = saved.measurement
        readings[measurement_id] = saved.interpretations
    return definitions, readings


def register_product(session, record, product):
    """Register the actual calculation's definitions, never today's replacement inputs."""
    if product.definition.research_id != record.id:
        raise InvalidInputError("Derived measurement must belong to this research")
    store = store_for(session)
    for definition in product.input_definitions:
        store.save_definition(definition)
    for readings in product.input_interpretations.values():
        for reading in readings:
            store.save_interpretation(reading)
    store.save_definition(product.definition)
    store.save_interpretation(product.interpretation)
    return product


def product_reading(product):
    return SourceMeasurementReading(
        measurement=product.definition,
        measurement_ref=content_reference(product.definition),
        interpretations=[product.interpretation],
        interpretation_refs=[content_reference(product.interpretation)],
    )


def prepare_readings(service, owner, research_id, measurements):
    """Load new source definitions outside the write transaction; reuse saved products."""
    from sqlalchemy import select

    from grammosaic.app.storage import TransformRow

    readings = {}
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        service.validate_measurements(record, measurements)
        product_ids = {item["measurement"]["id"] for item in record.payload["products"]}
        for identity in dict.fromkeys(item["id"] for item in measurements):
            if identity in product_ids:
                row = session.execute(
                    select(
                        TransformRow.payload["definition"],
                        TransformRow.payload["interpretation"],
                    ).where(
                        TransformRow.variable_id == identity,
                        TransformRow.research_id == research_id,
                    )
                ).one_or_none()
                if row is None:
                    raise InvalidInputError("Derived measurement is not saved in this research")
                definition = MeasurementDefinition.model_validate(row[0])
                interpretation = Interpretation.model_validate(row[1])
                readings[identity] = SourceMeasurementReading(
                    measurement=definition,
                    measurement_ref=content_reference(definition),
                    interpretations=[interpretation],
                    interpretation_refs=[content_reference(interpretation)],
                )
    for identity in dict.fromkeys(item["id"] for item in measurements):
        if identity not in readings:
            readings[identity] = source_read(service, identity)
    return readings


def remember_reading(record, material, measurement, interpretations, *, origin=None):
    from grammosaic.research.adoption_changes import record_change

    previous = (
        record.payload.get("measurement_readings", {}).get(material["id"], {}).get("adoption")
    )
    record_change(record, material, previous, origin=origin)
    record.payload = {
        **record.payload,
        "measurement_readings": {
            **record.payload.get("measurement_readings", {}),
            material["id"]: {
                "measurement": measurement.model_dump(mode="json"),
                "interpretations": [ref.model_dump(mode="json") for ref in interpretations],
                "adoption": material["adoption"],
            },
        },
    }


def adopt_materials(record, values, *, readings=None, origins=None):
    """Save each material's actual reading, including edits and explicit working copies."""
    from sqlalchemy.orm import object_session

    store = store_for(object_session(record))
    for material in values:
        origin = (origins or {}).get(material["id"])
        selected = saved_reading(store, record.id, origin or material)
        if selected is None:
            selected = (readings or {}).get(material["measurement"]["id"])
        if selected is None:
            raise InvalidInputError("Material adoption requires its actual measurement reading")
        if selected.measurement.object_kind != material["scope"]["kind"]:
            raise InvalidInputError("Material scope must match the measurement object kind")
        store.save_definition(selected.measurement)
        refs = [store.save_interpretation(value) for value in selected.interpretations]
        base = origin or material
        base_adoption = (
            store.adoption_content(record.id, ContentReference.model_validate(base["adoption"]))
            if base.get("adoption")
            else None
        )
        adoption = Adoption(
            research_id=record.id,
            material_id=material["id"],
            measurement=selected.measurement_ref,
            interpretations=refs,
            scope=material["scope"],
            included_codes=material.get("included_codes"),
            representation=base_adoption.representation if base_adoption else {},
            reason=base_adoption.reason if base_adoption else "Material selected for this research",
        )
        material["adoption"] = store.adopt(adoption).model_dump(mode="json")
        remember_reading(record, material, selected.measurement_ref, refs)
