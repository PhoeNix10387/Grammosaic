"""Shared research choices and receipts; only the user boundary issues authority."""

from typing import Literal

from pydantic import Field, model_validator

from grammosaic.app.research.contracts.views import ViewState
from grammosaic.app.research.discussion_contracts import (
    ResearchObjectReference,
    ResearchObjectSnapshot,
)
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation, ResearchTarget


class ActionContext(Model):
    task_id: str
    generation: int = Field(ge=1)


class ActionOrigin(ActionContext):
    research_version: int
    resources: dict[str, str]
    view: ViewState


class ActionTarget(Model):
    proposal_id: str | None = None


class ResearchChoiceOption(Model):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    consequence: str = Field(min_length=1)
    action: Literal["read", "adopt_proposal", "defer"]
    target: ActionTarget = Field(default_factory=ActionTarget)
    recommended_reason: str | None = None

    @model_validator(mode="after")
    def explicit_target(self):
        keys = {k for k, v in self.target.model_dump().items() if v is not None}
        expected = {
            "adopt_proposal": {"proposal_id"},
        }.get(self.action, set())
        if keys != expected:
            raise ValueError("Action requires an exact saved target")
        if (
            self.action != "defer"
            and not self.evidence_refs
            and not any(gap.strip() for gap in self.gaps)
        ):
            raise ValueError("Advice needs evidence or a concrete gap")
        return self


class VisualDiscussion(Model):
    """Original saved read locations carry their query, group and denominator."""

    evidence_refs: list[str] = Field(min_length=1)
    description: str = Field(min_length=1)
    changes_scope: Literal[False] = False


class AskInput(Operation):
    researcher_action: Literal["upload_file"] | None = Field(default=None, description="Use upload_file when the researcher needs to supply a file for this question.")
    rationale: str | None = Field(default=None, min_length=1)
    affected_work: list[str] = Field(default_factory=list)
    blocking: bool = True
    targets: list[ResearchTarget] = Field(default_factory=list)
    question: str = Field(min_length=1)
    options: list[ResearchChoiceOption] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    visual: VisualDiscussion | None = None

    @model_validator(mode="after")
    def distinct_options(self):
        ids = [v.id for v in self.options]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate option identity")
        if not (
            self.options
            or self.evidence_refs
            or (self.rationale or "").strip()
            or any(g.strip() for g in self.gaps)
        ):
            raise ValueError("Explain why the question matters in rationale, gaps or evidence_refs")
        return self


class PublishQuestion(AskInput):
    context: ActionContext


class QuestionOut(Model):
    researcher_action: Literal["upload_file"] | None = Field(default=None, description="Use upload_file when the researcher needs to supply a file for this question.")
    rationale: str | None = Field(default=None, min_length=1)
    affected_work: list[str] = Field(default_factory=list)
    blocking: bool = True
    targets: list[ResearchTarget] = Field(default_factory=list)
    version: Literal["research-question-v1"] = "research-question-v1"
    id: str
    research_id: str
    origin: ActionOrigin
    question: str
    options: list[ResearchChoiceOption]
    evidence_refs: list[str]
    gaps: list[str]
    visual: VisualDiscussion | None
    free_response: Literal[True] = True
    allow_refusal: Literal[True] = True
    allow_defer: Literal[True] = True
    created_at: str


class UserChoice(Operation):
    references: list[ResearchObjectReference] | None = None
    question_id: str
    outcome: Literal["select", "free_text", "refuse", "defer"]
    option_id: str | None = None
    text: str = Field(default="", max_length=20000)

    @model_validator(mode="after")
    def actual_reply(self):
        if (self.outcome == "select") != (self.option_id is not None):
            raise ValueError("Only a selected option carries option_id")
        if self.outcome == "free_text" and not self.text.strip():
            raise ValueError("Free reply must contain text")
        return self


class ChoiceOut(Model):
    version: Literal["research-choice-v1"] = "research-choice-v1"
    id: str
    research_id: str
    question_id: str
    origin: ActionOrigin
    outcome: Literal["select", "free_text", "refuse", "defer"]
    option_id: str | None
    text: str
    selected: ResearchChoiceOption | None
    references: list[ResearchObjectSnapshot] = Field(default_factory=list)
    created_at: str
    continuation_task_id: str | None = None


class ActionState(Model):
    questions: list[QuestionOut]
    choices: list[ChoiceOut]
    applicable: bool
