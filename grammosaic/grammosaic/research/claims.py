"""Evidence-qualified research claims shared by views, reports and assistance."""

from typing import Literal

from pydantic import Field

from grammosaic.platform.contracts import Model


class Claim(Model):
    citation_status: Literal["resolved", "unresolved", "not_applicable"] = Field(
        default="not_applicable", json_schema_extra={"readOnly": True},
    )
    citation_issues: list[str] = Field(default_factory=list, json_schema_extra={"readOnly": True})
    analysis_fact_refs: list[str] = Field(default_factory=list)
    text: str = Field(min_length=1)
    basis: Literal["source", "program_fact", "researcher_decision", "inference", "unknown"]
    evidence_refs: list[str]
    qualification: str = Field(
        description="Substantive conditions on this claim that are not already explained "
        "in text. Use an empty string when no additional condition is needed. Do not "
        "repeat report-wide limitations or execution status here."
    )
