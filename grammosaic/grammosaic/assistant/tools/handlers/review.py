"""One question and its selected originals for a separate reader."""

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from grammosaic.assistant.tools.contracts import ObjectOutput
from grammosaic.assistant.tools.review_sources import ReviewSource
from grammosaic.assistant.tools.types import Tool, ToolFailure
from grammosaic.platform.contracts import Model


class ReviewRequest(Model):
    model_config = ConfigDict(strict=True)

    mode: Literal["independent", "challenge"]
    question: str = Field(min_length=1, description="One checkable point of uncertainty.")
    conditions: str = Field(default="", description="Shared method, units and assumptions.")
    argument: str | None = Field(
        default=None,
        description="For challenge supply the claim and its reasoning. For independent use null.",
    )
    sources: list[ReviewSource] = Field(min_length=1)
    allow_calculation: bool = Field(
        default=False,
        description="Only with authorization, allow a separate calculation on these selections.",
    )

    @model_validator(mode="after")
    def check_question(self):
        if not self.question.strip():
            raise ValueError("Supply a concrete review question.")
        if self.mode == "independent" and self.argument is not None:
            raise ValueError("Withhold the argument for an independent judgment.")
        if self.mode == "challenge" and not (self.argument or "").strip():
            raise ValueError("Supply the claim and its reasoning for a challenge.")
        return self


def _review(host, ctx, args):
    reader = getattr(host, "independent_review", None)
    if not callable(reader):
        raise ToolFailure("service_unavailable", "Independent review is unavailable in this task.")
    return {"value": reader(ctx, args)}


def register(host):
    host.tools["research.review"] = Tool(
        "research.review",
        "Ask a separate reader to check one consequential uncertainty against selected "
        "originals. This costs additional model calls and time. Skip routine questions, "
        "lookups and background tasks. For independent judgment keep your conclusion and "
        "reasoning out of the question, conditions and materials. To test an existing "
        "argument use challenge. Check the reply against the originals and report material "
        "disagreements. Agreement adds no independent evidence.",
        ReviewRequest, ObjectOutput, lambda ctx, args: _review(host, ctx, args),
        discovery_summary="Request an independent review of one disputed point at extra cost.",
    )
