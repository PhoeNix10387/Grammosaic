"""Research-scoped readings of measurements, shared by HTTP and assistant tools."""

from pydantic import Field
from sqlalchemy import text

from grammosaic.data.measurements.models import (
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
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.adoption_changes import record_change
from grammosaic.research.material_scope import classification_labels
from grammosaic.research.material_versions import (
    SourceMeasurementReading,
    adopted_reading,
    measurement_reading,
    resolve_version,
    saved_adoption,
    saved_reading,
    store_for,
)
from grammosaic.research.objects import Material
from grammosaic.research.operation_basis import OperationBasis, record_operation, resolve_basis


class MaterialReadingSummary(Model):
    """A catalogue row. The cited version opens the full original reading."""

    material: Material
    scope_labels: dict[str, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    interpretation: str
    basis: str | None = None
    source_declaration: bool
    included_labels: list[str | None] = Field(
        default_factory=list, description="Source labels in the same order as the included codes."
    )


def _label_scopes(service, readings):
    requested = {}
    for row in readings:
        scope = row.material.scope
        if scope.kind == "language":
            for code in (scope.family_roots or []) + scope.excluded_family_roots:
                requested.setdefault(code, []).append(row)
    for code, label in classification_labels(service, set(requested)).items():
        for row in requested[code]:
            row.scope_labels[code] = label


def reading_summaries(service, owner, research_id, references: list[ContentReference]):
    """Resolve visible adoptions together without returning definitions or observations."""
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        items = {item["id"]: item for item in record.payload["materials"]}
        store = store_for(session)
        rows = []
        for reference in references:
            if reference.id not in items:
                raise InvalidInputError("这份材料没有登记在当前研究中。")
            material, version = resolve_version(store, research_id, items[reference.id], reference)
            readings = [store.interpretation(ref) for ref in version.interpretations]
            labels = {}
            if material.included_codes:
                domain = store.definition(version.measurement).value_domain
                labels = {code_key(item.code): item.label for item in domain.categories}
            local = [
                value for value in readings
                if value.id != f"{version.measurement.id}:default-interpretation"
            ]
            derived = len(local) == 1 and local[0].author == "explicit-measurement-derivation"
            rows.append(
                MaterialReadingSummary(
                    material=material,
                    source_declaration=bool(readings) and not local,
                    included_labels=[
                        labels.get(code_key(value)) for value in material.included_codes or ()
                    ],
                    interpretation=(
                        "按保存的加工规则判读" if derived
                        else "\n".join(value.statement for value in local)
                    ),
                    basis=None if derived else "\n".join(value.basis for value in local) or None,
                )
            )
    _label_scopes(service, rows)
    return rows


class SaveMeasurementInterpretation(Model):
    operation_basis: OperationBasis | None = None
    measurement: ContentReference
    expected_interpretations: list[ContentReference]
    statement: str = Field(min_length=1)
    basis: str = Field(min_length=1)
    category_rules: list[CategoryInterpretation] = Field(default_factory=list)


def material_in(payload, identity):
    matches = [item for item in payload["materials"] if item["id"] == identity]
    if not matches:
        raise InvalidInputError("Material is not in this research")
    return matches[0]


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


def read(
    service, owner, research_id, material_id, *,
    adoption_digest=None, include_current_material=False,
):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        material = material_in(record.payload, material_id)
        store = store_for(session)
        reference = None
        if adoption_digest is not None:
            try:
                reference = ContentReference(id=material_id, digest=adoption_digest)
            except ValueError as error:
                raise InvalidInputError("请提供完整的材料采用版本摘要。") from error
        elif include_current_material and material.get("adoption"):
            reference = ContentReference.model_validate(material["adoption"])
        if reference is not None:
            retained, version = resolve_version(store, research_id, material, reference)
            reading = adopted_reading(store, material, version)
            reading.material = retained
            _label_scopes(service, [reading])
            return reading
        saved = saved_reading(store, research_id, material)
        if saved is None:
            raise InvalidInputError(
                "Material has no saved adoption; select the source measurement as a material "
                "before reading its adopted meaning. For source meanings use variables.read."
            )
        return saved


def definition_reading(definition, readings):
    return SourceMeasurementReading(
        measurement=definition,
        measurement_ref=content_reference(definition),
        interpretations=readings,
        interpretation_refs=[content_reference(value) for value in readings],
    )


def source_read(service, identifier):
    service.evidence.check()
    definition = service.evidence.foundation.definition(identifier)
    with service.database.session() as session:
        shared = [
            value for value in store_for(session).interpretations_for(content_reference(definition))
            if value.author != "deterministic-source-reader"
        ]
    # A current shared reading is a starting point, not a mutation of an adoption.
    return definition_reading(definition, [default_interpretation(definition), *shared])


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
        previous = saved_adoption(store, research_id, material)
        if (
            previous is None
            or previous.measurement != current.measurement_ref
            or previous.interpretations != current.interpretation_refs
        ):
            raise ConflictError("Another operation changed this material interpretation")
        # Keep the actual shared starting point. Later public corrections never replace it.
        readings = [value for value in current.interpretations if value.id != interpretation.id]
        readings.append(interpretation)
        references = [ref for ref in previous.interpretations if ref.id != interpretation.id]
        references.append(store.save_interpretation(interpretation))
        adoption = previous.model_copy(
            update={"interpretations": references, "reason": command.basis}
        )
        reference = store.adopt(adoption)
        from grammosaic.platform.time import utc_now_iso

        updated = {**material, "adoption": reference.model_dump(mode="json")}
        origin = service.choice_origin(session, task)
        record_change(record, updated, material.get("adoption"), origin=origin)
        from grammosaic.research.materials import refresh_materials

        refresh_materials(record, [updated])
        record.updated_at = utc_now_iso()
        record_operation(
            session,
            record,
            operation_id=f"{material_id}:{reference.digest}",
            operation="interpretation_updated",
            basis=basis,
            before={"material_id": material_id, "adoption": material.get("adoption")},
            after={"material_id": material_id, "adoption": updated["adoption"]},
            targets=[{"kind": "material", "id": material_id}],
            origin=origin,
        )
        session.commit()
    return measurement_reading(material_id, current.measurement, readings, adoption)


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
    return definition_reading(product.definition, [product.interpretation])


def saved_product_readings(session, research_id, identities):
    """Read saved meanings in one projection, without observations or upstream products."""
    from sqlalchemy import select

    from grammosaic.storage.workspace import TransformRow

    if not identities:
        return {}
    rows = session.execute(
        select(
            TransformRow.variable_id,
            TransformRow.payload["definition"],
            TransformRow.payload["interpretation"],
        ).where(
            TransformRow.research_id == research_id, TransformRow.variable_id.in_(identities)
        )
    )
    readings = {}
    for identity, definition, interpretation in rows:
        reading = definition_reading(
            MeasurementDefinition.model_validate(definition),
            [Interpretation.model_validate(interpretation)],
        )
        if reading.measurement.id != identity or reading.measurement.research_id != research_id:
            raise ConflictError("加工产物与本研究的测量不符。")
        readings[identity] = reading
    if readings.keys() != identities:
        raise InvalidInputError("Derived measurement is not saved in this research")
    return readings


def prepare_readings(service, owner, research_id, measurements):
    """Load new source definitions outside the write transaction; reuse saved products."""
    identities = dict.fromkeys(item["id"] for item in measurements)
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        service.validate_measurements(record, measurements)
        product_ids = {item["measurement"]["id"] for item in record.payload["products"]}
        readings = saved_product_readings(session, research_id, product_ids & identities.keys())
    for identity in identities:
        if identity not in readings:
            readings[identity] = source_read(service, identity)
    return readings
