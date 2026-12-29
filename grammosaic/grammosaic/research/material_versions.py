"""Read an exact, study-owned adoption and validate a proposed selection against it."""

from dataclasses import dataclass

from pydantic import Field

from grammosaic.data.measurements.models import (
    Adoption,
    ContentReference,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.measurements.selection import validate_included_codes
from grammosaic.data.measurements.semantics import code_key
from grammosaic.data.measurements.store import MeasurementStore
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Material
from grammosaic.research.publication import PublicationLink


class SourceMeasurementReading(Model):
    """Definition and available starting interpretations, not an observation export."""

    measurement: MeasurementDefinition
    measurement_ref: ContentReference
    interpretations: list[Interpretation]
    interpretation_refs: list[ContentReference]
    publication: PublicationLink | None = Field(default=None, exclude_if=lambda v: v is None)


class MeasurementReading(SourceMeasurementReading):
    material_id: str
    adopted: bool
    scope_labels: dict[str, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    material: Material | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Exact material for an explicitly requested adoption digest.",
    )


def store_for(session) -> MeasurementStore:
    """Read and write inside the caller's existing SQLite transaction."""
    return MeasurementStore(session.connection().connection.driver_connection)


def measurement_reading(material_id, definition, readings, adoption):
    return MeasurementReading(
        material_id=material_id,
        measurement=definition,
        measurement_ref=adoption.measurement,
        interpretations=readings,
        interpretation_refs=adoption.interpretations,
        adopted=True,
    )


def saved_adoption(store, research_id, material):
    reference = material.get("adoption")
    if not reference:
        return None
    reference = ContentReference.model_validate(reference)
    if reference.id != material["id"]:
        raise InvalidInputError("所选版本不属于这份材料。")
    try:
        adoption = store.adoption_content(research_id, reference)
    except KeyError as error:
        raise InvalidInputError("请使用本研究中已保存的材料版本。") from error
    if adoption.measurement.id != material["measurement"]["id"]:
        raise ConflictError("Saved interpretation refers to a different material measurement")
    return adoption


def resolve_version(store, study, material, reference):
    version = saved_adoption(store, study, {**material, "adoption": reference})
    retained = Material(
        id=material["id"],
        name=material["name"],
        measurement=material["measurement"],
        adoption=reference,
        scope=version.scope,
        included_codes=version.included_codes,
    )
    return retained, version


def read_version(store, study, material, reference: ContentReference) -> Material:
    """Restore this adoption's scientific selection, keeping the current display name."""
    retained, _ = resolve_version(store, study, material, reference)
    return retained


def saved_reading(store, research_id, material):
    adoption = saved_adoption(store, research_id, material)
    if adoption is None:
        return None
    return adopted_reading(store, material, adoption)


def adopted_reading(store, material, adoption, definition=None):
    return measurement_reading(
        material["id"],
        definition if definition is not None else store.definition(adoption.measurement),
        [store.interpretation(ref) for ref in adoption.interpretations],
        adoption,
    )


@dataclass(frozen=True)
class MaterialColumn:
    """A selected version and the exact definition if its draft needed validation."""

    material: dict
    adoption: Adoption
    definition: MeasurementDefinition | None = None


def check_material_selection(store, research_id, material):
    """Validate the effective selection against the exact retained definition."""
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
    return MaterialColumn(material, adoption, definition)


def validate_categories(definition, codes):
    try:
        validate_included_codes(definition, codes)
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
