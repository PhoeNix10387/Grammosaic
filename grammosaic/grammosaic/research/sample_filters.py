"""Positions in an immutable, enumerable frame. A selection is not an eligibility decision."""

from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictInt, model_validator

from grammosaic.platform.contracts import Model


class ApplicabilityProbe(Model):
    """An independently coded proxy for a construction condition, never an automatic exclusion."""

    target: str
    indicator: str
    supporting_codes: list[str] = Field(min_length=1)
    contrary_codes: list[str] = Field(default_factory=list)
    basis: str = Field(
        min_length=1, description="Why the indicator may bear on the target condition."
    )

    @model_validator(mode="after")
    def distinct(self):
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


class AuditPosition(Model):
    base: Literal["candidates", "corresponding", "joint"] = "candidates"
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
