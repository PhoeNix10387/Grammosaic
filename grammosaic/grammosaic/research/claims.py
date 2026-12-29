"""Evidence-qualified research claims shared by views, reports and assistance."""

from typing import Literal

from pydantic import Field

from grammosaic.platform.contracts import Model

ScopeBasis = Literal["current", "frozen", "unspecified"]
ClaimBasis = Literal["source", "program_fact", "researcher_decision", "inference", "unknown"]


class Claim(Model):
    citation_status: Literal["resolved", "unresolved", "not_applicable"] = Field(
        default="not_applicable", json_schema_extra={"readOnly": True},
    )
    citation_issues: list[str] = Field(default_factory=list, json_schema_extra={"readOnly": True})
    scope_basis: ScopeBasis = Field(
        default="unspecified", exclude_if=lambda value: value == "unspecified",
        description="Whether this claim follows current adoption or describes only "
        "the cited frozen evidence.",
    )
    text: str = Field(min_length=1)
    basis: ClaimBasis
    evidence_refs: list[str]
    qualification: str = Field(
        description="Substantive conditions on this claim that are not already explained "
        "in text. Use an empty string when no additional condition is needed. Do not "
        "repeat report-wide limitations or execution status here."
    )


class ReplyClaim(Claim):
    """Only a turn can carry a notice about an operation alongside findings."""

    basis: Literal[ClaimBasis, "operation"] = Field(
        description="A program_fact is a result about the research subject. Use operation for "
        "a notice about work performed or a display change. It cannot support a judgment."
    )
    reading_title: str | None = Field(
        default=None, exclude_if=lambda title: title is None,
        description=(
            "Give a short title to keep this source interpretation in the study notes. Use for "
            "a consequential discrepancy, limitation or scoped expert correction. Cite the exact "
            "observation and any passages checked in evidence_refs. State the reading in text, "
            "its limits and open points in qualification. Omit for routine facts, existing "
            "notes and conclusions specific to a calculation. No adoption or sharing."
        ),
    )


def reply_findings(result):
    """Preserve claim:N addresses even when an intervening item is a presentation notice."""
    for index, claim in enumerate(result.get("claims") or ()):
        if claim["basis"] != "operation":
            yield index, claim
