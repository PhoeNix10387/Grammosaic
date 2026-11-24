"""Scientific objects independent of source prefixes and presentation cards."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictInt, model_validator

from grammosaic.platform.contracts import Model

Name = Annotated[str, Field(min_length=1)]
Ordinal = Annotated[StrictInt, Field(ge=1)]


class SourceIdentity(Model):
    source: Name
    version: Name


class SourceLocation(Model):
    source: SourceIdentity
    table: Name
    ordinal: Ordinal
    path: list[str | int] = Field(default_factory=list)


class ContentReference(Model):
    id: Name
    digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Category(Model):
    code: JsonValue
    label: str | None = None
    description: str | None = None
    evidence: list[SourceLocation] = Field(default_factory=list)


class ValueDomain(Model):
    datatype: JsonValue = None
    declared_scale: str | None = None
    unit: str | None = None
    categories: list[Category] = Field(default_factory=list)
    category_order: list[JsonValue] | None = None
    missing_markers: list[JsonValue] = Field(default_factory=list)

    @model_validator(mode="after")
    def explicit_category_order(self):
        if self.category_order is not None:
            import json

            ordered = [json.dumps(code, sort_keys=True) for code in self.category_order]
            declared = {json.dumps(category.code, sort_keys=True) for category in self.categories}
            if (
                self.declared_scale != "ordinal"
                or len(ordered) != len(set(ordered))
                or set(ordered) != declared
            ):
                raise ValueError("Explicit ordinal order must include each declared category once")
        return self


class SourceBinding(Model):
    """An observation query, not a global eligibility or matching policy."""

    source: SourceIdentity
    table: Name
    selector: dict[str, JsonValue] = Field(default_factory=dict)
    object_fields: Annotated[list[Name], Field(min_length=1)]
    object_table: Name
    object_key_fields: Annotated[list[Name], Field(min_length=1)]
    value_path: Annotated[list[str | int], Field(min_length=1)]
    code_path: list[str | int] | None = None
    condition_paths: dict[str, list[str | int]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def matching_object_keys(self):
        if len(self.object_fields) != len(self.object_key_fields):
            raise ValueError("Observation and object key fields must have the same arity")
        return self


class Derivation(Model):
    inputs: Annotated[list[ContentReference], Field(min_length=1)]
    input_interpretations: dict[str, list[ContentReference]] = Field(default_factory=dict)
    execution_ref: Name
    operation: Name
    parameters: dict[str, JsonValue] = Field(default_factory=dict)


class MeasurementDefinition(Model):
    id: Name
    name: Name
    definition: str | None = None
    object_kind: Name
    observation_unit: Name
    value_domain: ValueDomain
    evidence: list[SourceLocation] = Field(default_factory=list)
    bindings: list[SourceBinding] = Field(default_factory=list)
    derivation: Derivation | None = None
    research_id: Name | None = None

    @model_validator(mode="after")
    def actual_origin(self):
        if not self.bindings and self.derivation is None:
            raise ValueError("A measurement needs source bindings or an actual derivation")
        return self


class Observation(Model):
    measurement: ContentReference
    location: SourceLocation
    source_id: str | None
    object_table: str
    object_key: dict[str, JsonValue]
    value: JsonValue
    code: JsonValue = None
    physical_state: Literal["present", "null", "empty", "absent_field"]
    conditions: dict[str, JsonValue] = Field(default_factory=dict)


Semantic = Literal[
    "substantive",
    "source_missing",
    "unknown",
    "not_applicable",
    "uncertain",
    "mixed",
    "uninterpreted",
]
Support = Literal["source_declared", "project_interpreted", "conflicting", "insufficient"]


class CategoryInterpretation(Model):
    """An interpretation of one original code, without copying its codebook label."""

    code: JsonValue
    semantic: Semantic
    support: Support
    basis: Name
    known_information: str | None = None
    unresolved_information: str | None = None
    evidence: list[SourceLocation] = Field(default_factory=list)


class Interpretation(Model):
    id: Name
    measurement: ContentReference
    research_id: Name | None = None
    author: Name
    statement: Name
    known_information: str | None = None
    unresolved_information: str | None = None
    evidence: list[SourceLocation] = Field(default_factory=list)
    # A correction can be well-founded locally without changing public facts.
    basis: Name
    category_rules: list[CategoryInterpretation] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_category_rules(self):
        # JSON booleans and numbers are distinct source codes.
        import json

        codes = [json.dumps(rule.code, sort_keys=True) for rule in self.category_rules]
        if len(codes) != len(set(codes)):
            raise ValueError("An interpretation cannot repeat a category code")
        return self


class ValueInterpretation(Model):
    semantic: Semantic
    support: Support
    reason: Name
    known_information: str | None = None
    unresolved_information: str | None = None


class InterpretedObservation(ValueInterpretation):
    observation: Observation


class Adoption(Model):
    included_codes: list[JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    research_id: Name
    material_id: Name
    measurement: ContentReference
    interpretations: list[ContentReference] = Field(default_factory=list)
    scope: dict[str, JsonValue] = Field(default_factory=dict)
    representation: dict[str, JsonValue] = Field(default_factory=dict)
    reason: str | None = None


class AdoptedReadingReference(Model):
    adoption: ContentReference | None = None
    measurement: ContentReference
    interpretations: list[ContentReference]


class ExecutionInput(Model):
    research_id: Name
    execution_id: Name
    materials: Annotated[list[Adoption], Field(min_length=1)]
    parameters: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def same_research(self):
        if any(item.research_id != self.research_id for item in self.materials):
            raise ValueError("Execution materials must belong to the execution research")
        return self
