"""Positions in an immutable, enumerable frame. A selection is not an eligibility decision."""

from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model


class ApplicabilityProbe(Model):
    """Question-specific reading of recorded codes. Never changes sample eligibility."""

    target: str
    indicator: str | None = Field(default=None, description="Another column, if checking scope.")
    supporting_codes: list[str] = Field(default_factory=list)
    contrary_codes: list[str] = Field(default_factory=list)
    relation: Literal["proxy", "prerequisite"] = Field(
        default="proxy",
        description="A prerequisite is necessary, not sufficient. Leave unlisted codes open.",
    )
    negative_codes: list[str] = Field(
        default_factory=list,
        description="Substantive target codes explicitly recording absence, per the cited basis.",
    )
    outside_construction_codes: list[str] = Field(
        default_factory=list,
        description="Recorded target categories lacking the construction for this comparison.",
    )
    basis: str = Field(
        min_length=1, pattern=r"\S", description="Source or reasoning for these code meanings."
    )

    @model_validator(mode="after")
    def distinct(self):
        if set(self.negative_codes) & set(self.outside_construction_codes):
            raise ValueError("Separate observed negatives from absence of the construction.")
        if self.indicator is None:
            if self.supporting_codes or self.contrary_codes or self.relation != "proxy":
                raise ValueError("Name the indicator for a coding condition.")
            if not (self.negative_codes or self.outside_construction_codes):
                raise ValueError("Supply an indicator or explicit target code meanings.")
        elif not self.supporting_codes and not self.contrary_codes:
            raise ValueError("Name the indicator codes to check.")
        if self.target == self.indicator or set(self.supporting_codes) & set(self.contrary_codes):
            raise ValueError("Use distinct columns and disjoint sets of codes.")
        return self


class WithinContrast(Model):
    column_id: str
    codes: Annotated[
        tuple[str, str],
        BeforeValidator(lambda v: tuple(v) if isinstance(v, list) else v),
    ]

    @model_validator(mode="after")
    def distinct(self):
        if self.codes[0] == self.codes[1]:
            raise ValueError("Choose two distinct codes for a within-group contrast.")
        return self


Grouping = Literal[
    "family_root",
    "language_area",
    "society_area",
    "language_key",
    "source",
    "wals_family",
    "wals_macroarea",
    "wals_genus",
    "wals_parent_id",
    "dplace_xd_id",
    "dplace_focal_year",
]


class LossPattern(Model):
    connection: Literal[
        "connected",
        "language_without_society",
        "society_without_language",
        "unresolved_correspondence",
        "single",
    ] = Field(description=(
        "single means a one-column sample. For multiple columns, matching the same "
        "language or society counts as connected, even if some values are unavailable."
    ))
    unavailable: list[str] = Field(
        description="Exact unavailable columns on present endpoints. Empty means none."
    )


class ColumnCodes(Model):
    column_id: str
    codes: list[str] = Field(min_length=1)


class MissingGroup(Model):
    dimension: str = Field(
        description="Saved family, area or a qualified published grouping field."
    )
    key: str | None = Field(description="Null is the unclassified group.")


class MissingScope(Model):
    """A reading of a combination, distinct from the inclusion rules of the sample."""

    base: Literal["all", "any", "column"]
    column_id: str | None = None
    group: MissingGroup | None = None


class AuditPosition(Model):
    base: Literal["candidates", "corresponding", "joint"] = "candidates"
    base_scope: MissingScope | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Retain a single-domain missing chart's group and availability denominator.",
    )
    base_codes: list[ColumnCodes] = Field(
        default_factory=list,
        description="Restrict the reference to these source codes by frozen column.",
    )
    codes: list[ColumnCodes] = Field(
        default_factory=list,
        description="Select a subset within the reference. Complement keeps the same reference.",
    )
    by: list[Grouping] = Field(default_factory=list, description="Cross the chosen dimensions.")
    contrast: WithinContrast | None = Field(
        default=None,
        description=(
            "Two codes in reference, comparison order. Add outcome to check distinct measured "
            "observations."
        ),
    )
    outcome: str | None = Field(
        default=None, description="Describe observed outcome variation in each group."
    )
    condition: ApplicabilityProbe | None = None
    pattern: LossPattern | None = None
    group: list[str | None] | None = Field(default=None, description="Group keys in by order.")
    lineage: str | None = Field(
        default=None, description="Match an actual Glottolog node on the frozen language path."
    )
    condition_state: (
        Literal[
            "attested",
            "supported",
            "not_applicable",
            "contrary",
            "unknown",
            "conflict",
            "outside_condition",
            "prerequisite_met",
            "observed_negative",
            "outside_construction",
            "mixed_readings",
            "no_target",
        ]
        | None
    ) = None
    site_indices: list[StrictInt] | None = Field(
        default=None,
        description="Exact positions in the frozen exploration's sample_sites, not in a page.",
    )
    members: list[str] | None = Field(
        default=None, min_length=1, description="Stable candidate IDs within this frozen frame."
    )
    complement: bool = False

    @model_validator(mode="after")
    def axes(self):
        if self.base_scope:
            if self.base != "candidates":
                raise ValueError("Use the chart denominator only with the candidate frame.")
            if (self.base_scope.base == "column") != bool(self.base_scope.column_id):
                raise ValueError("Specify one column only for a column availability denominator.")
        for filters in (self.base_codes, self.codes):
            if len({f.column_id for f in filters}) != len(filters):
                raise ValueError("List all included codes for a column together.")
        if len(set(self.by)) != len(self.by):
            raise ValueError("Use each grouping dimension only once.")
        if self.pattern and len(set(self.pattern.unavailable)) != len(self.pattern.unavailable):
            raise ValueError("List each unavailable column only once.")
        if self.group is not None and (not self.by or len(self.by) != len(self.group)):
            raise ValueError("Supply one key per grouping dimension.")
        if self.condition_state and not self.condition:
            raise ValueError("A conditional selection needs the original condition.")
        return self


class AuditQuery(Model):
    sample_ref: str = Field(
        description="Frozen sample. An exact_glottocode selection requires audit.base=joint. "
        "Use its parent sample to examine losses."
    )
    audit: AuditPosition = Field(default_factory=AuditPosition)
    view: Literal["overview", "groups", "members", "records", "points", "works"] = "overview"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)
