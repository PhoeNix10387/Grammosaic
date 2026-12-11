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


def tool_specs(tools):
    return (
        (
            "research.review.request",
            (
                "Request independent review of a consequential scientific choice, study "
                "coherence or saved report."
            ),
            "Consult an independent reviewer about a consequential scientific choice or "
            "the coherence of the study. Supply report_id when reviewing a saved report: "
            "this selects that document and its evidence instead of the whole study. "
            "Use the coordinator or a bounded worker for "
            "detailed verification. The host also reviews changed scientific scope, findings "
            "and closure without requiring this request. State the question and author rationale; "
            "the reviewer reads facts first, reasoning second. Read status and opinions with "
            "research.worker.read. Continue unrelated work or wait_background.",
            ReviewRequest,
            lambda ctx, args: review(tools, ctx, args, "request"),
            "workspace_write",
        ),
        (
            "research.review.resolve",
            (
                "Record evidence-linked treatment of independent review concerns, including "
                "disagreement or limits."
            ),
            "Record actual treatment of each independent review concern by zero-based index. "
            "Link current shared records containing checks, corrections, evidence-based "
            "disagreement or acknowledged limits. A failed review is a failure, not approval. "
            "No reviewer veto or additional user approval is needed. This cannot replace "
            "the scientific work described in the response.",
            ReviewResolve,
            lambda ctx, args: review(tools, ctx, args, "resolve"),
            "workspace_write",
        ),
        (
            "research.worker.start",
            (
                "Assign an independent source reading or authorized calculation when a second "
                "interpretation matters or another research question can proceed in parallel. "
                "Also supports report comprehension checks."
            ),
            "Delegate a bounded, reading-heavy question or authorized computation to an "
            "independent worker. Specify the question, why it matters, useful output and "
            "actual source references, without prescribing the conclusion. The worker "
            "can search original sources and return contrary findings or a flawed premise. "
            "It has no parent conversation and cannot change expert guidance or adopt "
            "research conclusions. Continue unrelated work; use wait_background when "
            "waiting on it. Use purpose=readability with the actual report or displayed figures "
            "for an independent reader's comprehension check; author reasoning and hidden "
            "expert guidance are withheld. Use the feedback to revise the document, not as "
            "scientific validation. Read research/worker for task design and synthesis.",
            WorkerStart,
            lambda ctx, args: invoke(tools, ctx, args, "start"),
            "workspace_write",
        ),
        (
            "research.worker.read",
            (
                "Read a worker's status, candidate findings, contrary evidence, gaps and "
                "original references."
            ),
            "Read a child task's actual status, candidate findings, inspected scope, "
            "contrary evidence, gaps and original evidence or artifact references. "
            "Failed or stopped work may have partial outputs. Check consequential "
            "sources before adopting findings; this is not independent corroboration "
            "when it uses evidence already read by the main assistant.",
            WorkerRead,
            lambda ctx, args: invoke(tools, ctx, args, "read"),
            "read",
        ),
        (
            "research.worker.stop",
            "Stop a child task and unfinished computation while preserving its saved work.",
            "Stop a child task and its unfinished computation. Saved work remains "
            "readable; stopping does not adopt any candidate finding.",
            WorkerStop,
            lambda ctx, args: invoke(tools, ctx, args, "stop"),
            "workspace_write",
        ),
    )
