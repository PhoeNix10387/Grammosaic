"""Shared research choices and receipts; only the user boundary issues authority."""

from typing import Literal

from pydantic import Field, model_validator

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.app.relationships.contracts import (
    JobOut,
    PlanOut,
)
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


class HostStartContext(ActionContext):
    """Trusted host target bound to an actual user message, never a model tool argument."""

    user_message_event_id: int = Field(ge=1)
    workspace_plan_id: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )
    workspace_plan_version: int | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )
    input_job_id: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )
    input_id: str | None = Field(default=None, min_length=1, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def exact_target(self):
        plan = (self.workspace_plan_id is not None, self.workspace_plan_version is not None)
        frozen = (self.input_job_id is not None, self.input_id is not None)
        if (plan, frozen) not in {
            ((True, True), (False, False)),
            ((False, False), (True, True)),
        }:
            raise ValueError("Start requires either an exact attached input or a saved plan")
        return self


class StartRequestedAnalysis(Operation):
    context: HostStartContext


class ActionCommand(Operation):
    context: ActionContext


class ActionOrigin(ActionContext):
    research_version: int
    resources: dict[str, str]
    view: ViewState


class ActionTarget(Model):
    proposal_id: str | None = None
    workspace_plan_id: str | None = None
    workspace_plan_version: int | None = Field(default=None, ge=1)


class ResearchChoiceOption(Model):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    consequence: str = Field(min_length=1)
    # execute means starting this exact ready input, not discussing a possible run.
    action: Literal["read", "adopt_proposal", "execute", "defer"]
    target: ActionTarget = Field(default_factory=ActionTarget)
    recommended_reason: str | None = None

    @model_validator(mode="after")
    def explicit_target(self):
        keys = {k for k, v in self.target.model_dump().items() if v is not None}
        expected = {
            "adopt_proposal": {"proposal_id"},
            "execute": {"workspace_plan_id", "workspace_plan_version"},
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


class PublishQuestion(ActionCommand):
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
        if not self.options and not self.evidence_refs and not any(g.strip() for g in self.gaps):
            raise ValueError("An open question needs evidence or a concrete gap")
        return self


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


class ActionReceipt(Model):
    version: Literal["research-action-receipt-v1"] = "research-action-receipt-v1"
    id: str
    research_id: str
    action: Literal["start"]
    origin: ActionOrigin
    choice_id: str | None = None
    user_message_event_id: int | None = None
    plan: PlanOut | None = None
    preparation: PreparationOut | None = None
    job: JobOut | None = None
    continuation_task_id: str | None = None
    created_at: str


class ActionState(Model):
    questions: list[QuestionOut]
    choices: list[ChoiceOut]
    receipts: list[ActionReceipt]
    applicable: bool
    preparations: list[PreparationOut] = Field(default_factory=list)


class StopResearchJob(ActionCommand):
    job_id: str
    expected_generation: int = Field(ge=1)
