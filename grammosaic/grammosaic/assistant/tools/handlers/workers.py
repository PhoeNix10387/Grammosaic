"""Bounded child research tasks, with the same durable runtime and source readers."""

from typing import Literal

from pydantic import Field, model_validator

from grammosaic.app.research.discussion_contracts import ResearchObjectReference
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation


class WorkerStart(Operation):
    purpose: Literal["research", "readability"] = Field(
        default="research",
        description="readability: independently read the supplied report or figures as a "
        "typologist without statistical training; no author background or computation",
    )
    title: str = Field(min_length=1, description="Short, readable name of the bounded work")
    question: str = Field(
        min_length=1, description="Question to investigate, without a desired answer"
    )
    rationale: str = Field(min_length=1, description="Why this work could inform the research")
    expected_output: str = Field(min_length=1, description="Useful deliverable and task boundary")
    references: list[ResearchObjectReference] = Field(default_factory=list)
    allow_computation: bool = Field(
        default=False,
        description="Permit code computation within the original user's authorization; "
        "otherwise the worker reads existing materials and results only",
    )

    @model_validator(mode="after")
    def reader_materials(self):
        if self.purpose == "readability":
            if self.allow_computation:
                raise ValueError("A readability task reads delivered material without computation")
            if not self.references or any(
                ref.kind not in {"report", "code", "visualization"} for ref in self.references
            ):
                raise ValueError("Supply the actual report or displayed code/domain figure to read")
        return self


class WorkerRead(Model):
    worker_id: str = Field(min_length=1)


class WorkerStop(Operation):
    worker_id: str = Field(min_length=1)


class ReviewRequest(Operation):
    report_id: str | None = Field(
        default=None,
        description="Exact saved report to review, including its cited evidence and relevant "
        "guidance. Omit for a study-level scientific consultation.",
    )
    question: str = Field(min_length=1)
    rationale: str = Field(
        min_length=1, description="Author's reasoning, withheld until second reading"
    )
    retry_worker_id: str | None = Field(
        default=None,
        description="Explicitly retry a failed/stopped review; never an automatic retry",
    )


class ReviewResponse(Model):
    concern_index: int = Field(ge=0)
    disposition: Literal["checked", "revised", "not_applicable", "disagreed", "unavailable"]
    reason: str = Field(min_length=1)


class ReviewResolve(Operation):
    worker_id: str = Field(min_length=1)
    responses: list[ReviewResponse] = Field(default_factory=list)
    record_ids: list[str] = Field(default_factory=list)
    summary: str = Field(
        min_length=1, description="Actual treatment, including limits or failed review"
    )


def invoke(tools, ctx, args, action):
    from grammosaic.assistant.tasks import workers

    runtime = getattr(tools, "runtime", None)
    if runtime is None or ctx.task_id is None or ctx.task_generation is None:
        raise ToolFailure("invalid_authorization", "Worker operations require a live research task")
    return {"value": getattr(workers, action)(runtime, ctx, args)}


def review(tools, ctx, args, action):
    from grammosaic.assistant.tasks import reviewers

    runtime = getattr(tools, "runtime", None)
    if runtime is None or ctx.task_id is None or ctx.task_generation is None:
        raise ToolFailure("invalid_authorization", "Review requires a live research task")
    if action == "request":
        return {"value": {"reviews": reviewers.refresh(runtime, ctx, request=args)}}
    return {"value": reviewers.resolve(runtime, ctx, args)}
