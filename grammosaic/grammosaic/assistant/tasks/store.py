"""Durable, owned preparation tasks. No fitting or implicit provider replay."""

import hashlib
import json
import logging
from time import monotonic
from typing import Literal

from pydantic import Field
from sqlalchemy import JSON, Text, func, select, text, true, type_coerce
from sqlalchemy.orm import defer

from grammosaic.app.research.action_contracts import ActionContext
from grammosaic.app.research.contracts import (
    Model,
    Operation,
    ProposalOut,
    ResearchOut,
)
from grammosaic.app.research.discussion_contracts import (
    ResearchObjectReference,
    ResearchObjectSnapshot,
)
from grammosaic.app.research.user_messages import UserMessage
from grammosaic.app.storage import ArtifactRow, EventRow, ReceiptRecord, TaskRow
from grammosaic.assistant.tasks.preparation_overview import PreparationOverview
from grammosaic.assistant.tasks.usage import ResearchUsage
from grammosaic.assistant.tools.contracts import (
    FactExplanation,
    LiteratureSynthesis,
    MeasurementAssessment,
    PlanReview,
    ResultInterpretation,
    ToolResult,
)
from grammosaic.assistant.workflows.contracts import (
    CandidateGroup,
    Delivery,
    NextStepRecommendation,
    SearchPlan,
)
from grammosaic.assistant.workflows.sample_coverage import CoverageFigure
from grammosaic.config import ResourceConfig
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.claims import Claim
from grammosaic.research.delivery import DeliveryArtifact
from grammosaic.research.memory_contracts import ResearchMemory
from grammosaic.research.workspace import now

ACTIVE = ("queued", "running", "waiting_for_input", "stopping")
logger = logging.getLogger(__name__)


class StartTask(Operation):
    viewing: ResearchObjectReference | None = None
    references: list[ResearchObjectReference] = Field(default_factory=list)
    expected_version: int = Field(ge=1)
    question: str = Field(min_length=1, max_length=20000)
    kind: Literal["assistant"] = "assistant"
    parent_id: str | None = None
    branch_id: str | None = Field(default=None, min_length=1)
    edit_of_task_id: str | None = Field(default=None, min_length=1)
    edit_of_event_id: int | None = Field(default=None, gt=0)
    activity_id: str | None = Field(default=None, min_length=1)
    recommendation_index: int | None = Field(
        default=None,
        ge=0,
        strict=True,
        description="Zero-based selected next step from the completed parent task",
    )
    origin: Literal["user", "initial_question"] = "user"


class TaskCommand(Operation):
    viewing: ResearchObjectReference | None = None
    references: list[ResearchObjectReference] | None = None
    expected_version: int = Field(ge=1)
    reply: str = Field(default="", max_length=20000)


class SourceReference(Model):
    result_ref: str
    release: str
    work_id: str
    document_id: str
    file_sha256: str
    title: str | None = None
    authors: list = Field(default_factory=list)
    year: str | int | None = None
    doi: str | None = None
    classification: dict = Field(default_factory=dict)
    identity: str | None = None
    page: int = 1


def located_source(value):
    if value.get("status") != "ok" or value["tool"] != "literature.read":
        return None
    data = value["data"]["value"]
    if data.get("source", {}).get("kind") == "web":
        return None
    hit = data["content"].get("hit", data["content"])
    return SourceReference.model_validate(
        {
            "result_ref": value["result_ref"],
            **{
                key: item
                for key, item in data["source"].items()
                if key in SourceReference.model_fields
            },
            "release": data["source"].get("release") or value["resource_versions"]["literature"],
            "identity": hit.get("id"),
            "page": hit.get("page", (hit.get("pages") or [1])[0]),
        }
    ).model_dump()


class ReportReviewWait(Model):
    report_id: str
    worker_ids: list[str]


class TaskResult(Model):
    report_review_wait: ReportReviewWait | None = None
    sample_coverage: CoverageFigure | None = None
    worker_output: dict | None = None
    disposition: (
        Literal["continue", "answer", "wait_background", "wait_researcher", "blocked", "deliver"]
        | None
    ) = None
    data_overview: PreparationOverview | None = None
    delivery: Delivery | None = None
    next_steps: list[NextStepRecommendation] = Field(default_factory=list)
    search_plan: SearchPlan | None = None
    candidate_groups: list[CandidateGroup] = Field(default_factory=list)
    analysis_gaps: list[FactExplanation] = Field(default_factory=list)
    result_interpretations: list[ResultInterpretation] = Field(default_factory=list)
    plan_reviews: list[PlanReview] = Field(default_factory=list)
    kind: Literal["preparation"] | None = None
    status: Literal["answered", "needs_clarification"] | None = None
    text: str | None = None
    question: str | None = None
    reason: str | None = None
    literature: list[LiteratureSynthesis] = Field(default_factory=list)
    measurements: list[MeasurementAssessment] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    sources: list[SourceReference] = Field(default_factory=list)
    proposals: list[ProposalOut] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    fit_executed: Literal[False] = False


class TaskPresentation(Model):
    activity_ids: list[str] = Field(default_factory=list)
    primary_activity_id: str | None = None
    products: list[DeliveryArtifact] = Field(default_factory=list)
    worker_continuation_task_id: str | None = None
    worker_completion_task_id: str | None = None
    worker_consumed_by: ActionContext | None = None
    reviewer_initial: dict | None = None
    review_resolution: dict | None = None
    worker: dict | None = None
    delegation_id: str | None = None
    background_delivery: bool = False
    partial_data_overview: PreparationOverview | None = None
    id: str
    research_id: str
    kind: Literal["assistant"]
    status: Literal[
        "queued",
        "running",
        "waiting_for_input",
        "stopping",
        "stopped",
        "interrupted",
        "succeeded",
        "failed",
        "stale",
    ]
    version: int
    generation: int
    question: str
    created_at: str
    updated_at: str
    committed_proposals: list[ProposalOut] = Field(default_factory=list)
    partial_delivery: Delivery | None = None
    partial_candidate_groups: list[CandidateGroup] = Field(default_factory=list)
    partial_search_plan: SearchPlan | None = None
    partial_sources: list[SourceReference] = Field(default_factory=list)
    result: TaskResult | None = None
    error: str | None = None
    parent_id: str | None = None
    branch_id: str | None = None
    edit_of_task_id: str | None = None
    edit_of_event_id: int | None = None
    edit_of_generation: int | None = None
    first_message_event_id: int | None = None
    origin: Literal["user", "initial_question", "host_continuation"] = "user"


class TaskReferenceSummary(Model):
    kind: str
    request: ResearchObjectReference
    label: str


class TaskSummary(TaskPresentation):
    references: list[TaskReferenceSummary]
    input_question: str = ""


class TaskOut(TaskPresentation):
    references: list[ResearchObjectSnapshot]
    memory: ResearchMemory | None = None
    input: ResearchOut
    resources: dict[str, str] = Field(default_factory=dict)
    delegated_request: UserMessage | None = None


class TaskEvent(Model):
    id: int
    generation: int
    kind: str
    at: str
    data: dict


def task_output(row):
    return {
        k: v
        for k, v in {
            **row.payload,
            "id": row.id,
            "research_id": row.research_id,
            "kind": row.kind,
            "status": row.status,
            "version": row.version,
            "generation": row.generation,
        }.items()
        if k in TaskOut.model_fields
    }


class TaskStore:
    def __init__(self, service, config=None):
        self.config = config or ResourceConfig()
        self.service = service
        self.database = service.database
        self.usage = ResearchUsage(self.database)

    def resources(self):
        from grammosaic.assistant.skills.registry import ROOT

        return {
            **{
                name: json.loads(path.read_text())[key]
                for name, path, key in (
                    ("literature", self.config.literature_root / "current.json", "sha256"),
                    (
                        "variables",
                        self.config.data_root / "databases/search/current.json",
                        "manifest_sha256",
                    ),
                )
                if path.exists()
            },
            "skills": hashlib.sha256((ROOT / "registry.json").read_bytes()).hexdigest(),
        }

    def owned(self, session, owner, research_id, task_id):
        self.service.owned(session, owner, research_id)
        row = session.get(TaskRow, task_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError
        return row

    def list(self, owner, research_id):
        from grammosaic.research.activities import task_memberships
        from grammosaic.research.delivery import task_products

        columns = ["id", "research_id", "kind", "status", "version", "generation"]
        generation_column = columns.index("generation")
        fields = [
            field
            for field in TaskPresentation.model_fields
            if field
            not in {*columns, "worker", "reviewer_initial", "primary_activity_id", "activity_ids", "products"}
        ]
        paths = [f"$.{field}" for field in fields]
        worker_fields = ("title", "parent_task_id", "parent_generation", "delegation_id", "role")
        review_fields = ("retry_of", "stage", "review_stage", "subject")
        paths.extend(
            [
                "$.input.question",
                "$.reviewer_initial.summary",
                *(f"$.worker.{field}" for field in worker_fields),
                *(f"$.worker.review.{field}" for field in review_fields),
                "$.visualization_delivery",
            ]
        )
        values = func.json_extract(TaskRow.payload, *paths, type_=JSON)
        entries = func.json_each(TaskRow.payload, "$.references").table_valued("value")
        reference = entries.c.value
        references = select(
            func.json_group_array(
                func.json_object(
                    "kind",
                    func.json_extract(reference, "$.kind"),
                    "request",
                    func.json_extract(reference, "$.request"),
                    "label",
                    func.coalesce(
                        func.json_extract(reference, "$.visual_selection.title"),
                        func.json_extract(reference, "$.value.title"),
                        func.json_extract(reference, "$.value.name"),
                        func.json_extract(reference, "$.value.node.title"),
                        func.json_extract(reference, "$.value.edge.label"),
                        func.json_extract(reference, "$.request.artifact_name"),
                        "",
                    ),
                ),
                type_=JSON,
            )
        ).scalar_subquery()
        with self.database.session() as s:
            research = self.service.owned(s, owner, research_id)
            memberships = task_memberships(s, research_id)
            rows = s.execute(
                select(
                    *(getattr(TaskRow, key) for key in columns),
                    values,
                    references,
                    func.json_type(TaskRow.payload, "$.worker"),
                    func.json_type(TaskRow.payload, "$.worker.review"),
                )
                .where(TaskRow.research_id == research_id)
                .order_by(TaskRow.id)
            ).all()
            deliveries = {
                row[0]: delivery["items"]
                for row in rows
                if (delivery := row[len(columns)][-1]) is not None
                and delivery.get("generation") == row[generation_column]
            }
            products = task_products(s, research, deliveries)
            from grammosaic.assistant.tasks.branches import first_message_events

            first_index = fields.index("first_message_event_id")
            missing = [row[0] for row in rows if row[len(columns)][first_index] is None]
            legacy_starts = first_message_events(s, research_id, missing) if missing else {}
            result = []
            for row in rows:
                projected = dict(zip(fields, row[len(columns)][: len(fields)], strict=True))
                if row[0] in legacy_starts:
                    projected["first_message_event_id"] = legacy_starts[row[0]]
                extras = row[len(columns)][len(fields) :]
                # Supply defaults for absent optional values through the schema,
                # preserving complete visible delivery and partial progress.
                projected = {key: value for key, value in projected.items() if value is not None}
                worker = None
                if row[-2] == "object":
                    worker = {
                        key: value
                        for key, value in zip(worker_fields, extras[2:7], strict=True)
                        if value is not None
                    }
                    if row[-1] == "object":
                        worker["review"] = {
                            key: value
                            for key, value in zip(review_fields, extras[7:-1], strict=True)
                            if value is not None
                        }
                result.append(
                    TaskSummary.model_validate(
                        {
                            **dict(zip(columns, row[: len(columns)], strict=True)),
                            **projected,
                            "input_question": extras[0] or "",
                            "reviewer_initial": {"summary": extras[1]}
                            if extras[1] is not None
                            else None,
                            "worker": worker,
                            "activity_ids": memberships.get(row[0], ([], None))[0],
                            "primary_activity_id": memberships.get(row[0], ([], None))[1],
                            "products": products.get(row[0], []),
                            "references": row[len(columns) + 1],
                        }
                    ).model_dump(mode="json")
                )
            return result

    def get(self, owner, research_id, task_id, *, include_products=False):
        from grammosaic.research.activities import task_memberships
        from grammosaic.research.delivery import task_products

        with self.database.session() as s:
            row = self.owned(s, owner, research_id, task_id)
            result = task_output(row)
            if result.get("first_message_event_id") is None:
                from grammosaic.assistant.tasks.branches import first_message_events

                starts = first_message_events(s, research_id, [task_id])
                result["first_message_event_id"] = starts.get(task_id)
            if not include_products:
                return result
            research = self.service.owned(s, owner, research_id)
            membership = task_memberships(s, research_id).get(task_id, ([], None))
            return {
                **result,
                "activity_ids": membership[0],
                "primary_activity_id": membership[1],
                "products": [
                    item.model_dump(mode="json")
                    for item in task_products(s, research).get(task_id, [])
                ],
            }

    def events(self, owner, research_id, task_id, after=0):
        with self.database.session() as s:
            self.owned(s, owner, research_id, task_id)
            events = [
                {"id": r.id, "generation": r.generation, **r.payload}
                for r in s.scalars(
                    select(EventRow)
                    .where(EventRow.task_id == task_id, EventRow.id > after)
                    .order_by(EventRow.id)
                    .limit(100)
                )
            ]
            execution_refs = {
                event["data"]["result_ref"]
                for event in events
                if event["kind"] == "tool_completed"
                and event["data"].get("tool") == "code.execute"
                and event["data"].get("result_ref")
            }
            if execution_refs:
                value = ArtifactRow.payload["data"]["value"]
                executions = {
                    ref: {"status": status, "title": title, "error": error}
                    for ref, status, title, error in s.execute(
                        select(
                            ArtifactRow.ref,
                            value["status"].as_string(),
                            value["title"].as_string(),
                            value["error"].as_string(),
                        ).where(ArtifactRow.task_id == task_id, ArtifactRow.ref.in_(execution_refs))
                    )
                    if status is not None
                }
                # Tool success means feedback was delivered; the original code execution
                # can still have failed. Read its saved outcome without loading scripts/data.
                for event in events:
                    execution = executions.get(event["data"].get("result_ref"))
                    if execution is not None and event["kind"] == "tool_completed":
                        event["data"] = {**event["data"], "execution": execution}
            web_events = [
                event for event in events
                if event["kind"] == "tool_completed"
                and event["data"].get("status") == "ok"
                and event["data"].get("tool") in {"web.search", "web.fetch"}
                and event["data"].get("result_ref")
            ]
            if web_events:
                sources = {}
                value = ArtifactRow.payload["data"]["value"]
                for ref, url, title, scope in s.execute(
                    select(
                        ArtifactRow.ref,
                        value["url"].as_string(),
                        value["title"].as_string(),
                        value["reading_scope"].as_string(),
                    ).where(
                        ArtifactRow.task_id == task_id,
                        ArtifactRow.ref.in_(
                            event["data"]["result_ref"] for event in web_events
                            if event["data"]["tool"] == "web.fetch"
                        ),
                    )
                ):
                    sources[ref] = [
                        {"url": url, "title": title, "scope": scope or "page_read"}
                    ] if url else []
                items = func.json_each(
                    ArtifactRow.payload, "$.data.items"
                ).table_valued("key", "value")
                for ref, url, title in s.execute(
                    select(
                        ArtifactRow.ref,
                        func.json_extract(items.c.value, "$.url"),
                        func.json_extract(items.c.value, "$.title"),
                    )
                    .select_from(ArtifactRow)
                    .outerjoin(items, true())
                    .where(
                        ArtifactRow.task_id == task_id,
                        ArtifactRow.ref.in_(
                            event["data"]["result_ref"] for event in web_events
                            if event["data"]["tool"] == "web.search"
                        ),
                    )
                    .order_by(ArtifactRow.ref, items.c.key)
                ):
                    selected = sources.setdefault(ref, [])
                    if url:
                        selected.append({"url": url, "title": title, "scope": "search_snippet"})
                for event in web_events:
                    data = event["data"]
                    if data["result_ref"] in sources:
                        event["data"] = {**data, "web_sources": sources[data["result_ref"]]}
            return events

    def artifacts(self, owner, research_id, task_id):
        with self.database.session() as s:
            self.owned(s, owner, research_id, task_id)
            return {
                r.ref: r.payload
                for r in s.scalars(select(ArtifactRow).where(ArtifactRow.task_id == task_id))
            }

    def artifact(self, owner, research_id, task_id, reference):
        with self.database.session() as session:
            self.owned(session, owner, research_id, task_id)
            row = session.get(ArtifactRow, (task_id, reference))
            if row is None:
                raise NotFoundError("Evidence result not found")
            return row.payload

    def event(self, session, row, kind, data):
        session.add(
            EventRow(
                task_id=row.id,
                generation=row.generation,
                payload={"kind": kind, "at": now(), "data": data},
            )
        )

    def command(self, owner, research_id, action, request, task_id=None):
        body = request.model_dump()
        if body.get("viewing") is None:
            body.pop("viewing", None)
        # Keep existing operation hashes stable when replaying a pre-branch request.
        for key in ("branch_id", "edit_of_task_id", "edit_of_event_id"):
            if body.get(key) is None:
                body.pop(key, None)
        digest = hashlib.sha256(
            json.dumps([research_id, task_id, action, body], sort_keys=True).encode()
        ).hexdigest()
        # A retry returns the original frozen request before re-reading attachments.
        with self.database.session() as previous_session:
            self.service.owned(previous_session, owner, research_id)
            previous = previous_session.get(ReceiptRecord, (owner, body["operation_id"]))
            if previous is not None:
                if previous.request_hash != digest:
                    raise ConflictError("Operation ID reused")
                return previous.result
            if action != "stop":
                self.usage.admit(research_id, previous_session)

        from grammosaic.app.research.discussions import freeze_reference

        references = (
            [
                freeze_reference(self.service, owner, research_id, reference)
                for reference in (request.references or [])
            ]
            if action == "start" or action == "reply" and request.references is not None
            else []
        )
        resources = self.resources() if action == "start" else None
        with self.database.session() as s:
            s.execute(text("BEGIN IMMEDIATE"))
            research = self.service.owned(s, owner, research_id)
            answered_question = None
            receipt = s.get(ReceiptRecord, (owner, body["operation_id"]))
            if receipt:
                if receipt.request_hash != digest:
                    raise ConflictError("Operation ID reused")
                return receipt.result
            if action != "stop":
                self.usage.admit(research_id, s)
            if action == "start":
                if research.version != body["expected_version"]:
                    raise ConflictError("研究已变化，请重新发送。")
                from grammosaic.assistant.tasks.branches import start_location

                parent, branch_id, edit_event = start_location(
                    s, research_id, body,
                    lambda identity: self.owned(s, owner, research_id, identity),
                )
                selected_recommendation = None
                recommendation_index = body["recommendation_index"]
                if recommendation_index is not None:
                    if parent is None or parent.status != "succeeded" or body["origin"] != "user":
                        raise ConflictError("下一步建议需要原讨论的已完成交付。")
                    steps = (parent.payload.get("result") or {}).get("next_steps", [])
                    if recommendation_index >= len(steps):
                        raise ConflictError("原讨论没有这条下一步建议。")
                    selected_recommendation = {
                        "task_id": parent.id,
                        "generation": parent.generation,
                        "index": recommendation_index,
                        "suggestion": NextStepRecommendation.model_validate(
                            steps[recommendation_index]
                        ).model_dump(mode="json"),
                        "source": "assistant",
                        "historical_context_only": True,
                    }
                from grammosaic.assistant.tasks.session import initialize_turn, new_turn

                activity_ids = {
                    ref["request"]["activity_id"]
                    for ref in references
                    if ref["kind"] == "activity" and ref["request"].get("activity_id")
                }
                row = new_turn(
                    s,
                    research,
                    owner=owner,
                    question=body["question"],
                    resources=resources,
                    parent_id=parent.id if parent else None,
                    branch_id=branch_id,
                    edit_of_task_id=body.get("edit_of_task_id"),
                    edit_of_event_id=edit_event.id if edit_event else None,
                    edit_of_generation=edit_event.generation if edit_event else None,
                    activity_id=body["activity_id"]
                    or (next(iter(activity_ids)) if len(activity_ids) == 1 else None),
                    kind=body["kind"],
                    origin=body["origin"],
                    request=body,
                    references=references,
                )
                if (parent is not None and body["origin"] == "user" and not edit_event
                        and row.payload.get("branch_id") == parent.payload.get("branch_id")):
                    from grammosaic.research.delegations import find, put

                    delegation_id = parent.payload.get("delegation_id")
                    delegation = find(research, delegation_id) if delegation_id else None
                    if (
                        delegation is not None
                        and delegation["deliverable"] == "research"
                        and delegation["status"]
                        in {"active", "delivering", "waiting", "needs_input"}
                        and delegation["task_id"] == parent.id
                        and parent.status not in {"stopped", "interrupted"}
                    ):
                        self.service.actions._finish_source(s, parent)
                        row.payload = {
                            **row.payload,
                            "delegation_id": delegation["id"],
                            "background_delivery": False,
                        }
                        put(research, {**delegation, "task_id": row.id, "status": "active"})
                initialize_turn(
                    s,
                    research,
                    row,
                    source="user_request" if body["origin"] == "user" else "initial_question",
                    message=body["question"],
                    operation_id=body["operation_id"] if body["origin"] == "user" else None,
                    continuation_from={"task_id": parent.id, "reason": "start"}
                    if parent
                    else None,
                    selected_recommendation=selected_recommendation,
                )
            else:
                row = self.owned(s, owner, research_id, task_id)
                if row.version != body["expected_version"]:
                    raise ConflictError("任务状态已变化。")
                if action == "stop":
                    if row.status not in ACTIVE:
                        raise ConflictError("任务已结束。")
                    from grammosaic.assistant.tasks.session import preserve_user_request
                    from grammosaic.research import background_work

                    preserve_user_request(s, row)

                    if row.payload.get("delegation_id"):
                        background_work.stop(
                            s, self.service, research, row.payload["delegation_id"]
                        )
                    else:
                        background_work.stop_for_task(
                            s, self.service, research, row.id, row.generation
                        )
                    row.status = "stopped"
                    row.generation += 1
                    self.event(s, row, "stopped", {})
                elif action in {"continue", "reply"}:
                    if row.status not in {"stopped", "interrupted", "failed", "waiting_for_input"}:
                        raise ConflictError("任务不能继续。")
                    if row.payload.get("delegation_id"):
                        from grammosaic.research.delegations import find

                        delegation = find(research, row.payload["delegation_id"])
                        ongoing_research = delegation["deliverable"] == "research"
                        if ongoing_research and (
                            delegation["status"] in {"stopped", "completed"}
                            or delegation["task_id"] != row.id
                        ):
                            raise ConflictError(
                                "研究委托已停止、完成或接续到新任务，不能重开旧任务。"
                            )
                    if row.status == "stopped" and row.payload.get("background_delivery"):
                        raise ConflictError("原交付已停止，请重新明确研究委托。")
                    if any(
                        event.payload["kind"] == "stopped"
                        and event.payload.get("data", {}).get("reason") == "research_action"
                        for event in s.scalars(select(EventRow).where(EventRow.task_id == row.id))
                    ):
                        raise ConflictError(
                            "原动作已接续到关联新任务；请打开该任务，不继续原代次。"
                        )
                    if row.payload["input"]["evidence"] != research.payload["evidence"]:
                        raise ConflictError("研究证据已变化，请发起新任务。")
                    if action == "reply" and not body["reply"].strip():
                        raise ConflictError("请填写补充内容。")
                    if action == "reply" and getattr(self.service, "actions", None) is not None:
                        questions = [
                            question
                            for question in self.service.actions._pending_questions(
                                s,
                                owner,
                                research_id,
                                task_id=row.id,
                            )
                            if question.blocking
                        ]
                        if len(questions) == 1:
                            answered_question = questions[0]
                    if action == "reply":
                        row.payload = {**row.payload, "request": {**row.payload.get("request", {}), "viewing": body.get("viewing")}}
                    if action == "reply" and request.references is not None:
                        row.payload = {**row.payload, "references": references}
                    from grammosaic.assistant.tasks.session import preserve_user_request

                    preserve_user_request(s, row)
                    row.status = "queued"
                    row.generation += 1
                    row.payload = {
                        **row.payload,
                        "error": None,
                        "result": None,
                        "question": row.payload["question"]
                        + ("\n研究者补充：" + body["reply"] if body["reply"] else ""),
                        "user_message_event_id": None,
                    }
                    if row.payload.get("worker"):
                        row.payload = {
                            **row.payload,
                            "worker_consumed_by": None,
                            "worker_completion_task_id": None,
                        }
                else:
                    raise ValueError("Unknown task command")
                row.version += 1
                row.payload = {**row.payload, "updated_at": now()}
                from grammosaic.research.delegations import update_from_task

                update_from_task(s, self.service, row, row.status)
            if row.status == "queued" and action != "start":
                from grammosaic.assistant.tasks.session import initialize_turn

                initialize_turn(
                    s,
                    research,
                    row,
                    source="user_request" if body["reply"].strip() else "host_continuation",
                    message=body["reply"] if body["reply"].strip() else "继续",
                    operation_id=body["operation_id"] if body["reply"].strip() else None,
                    refresh_input=action == "reply",
                    new_references=action == "reply" and request.references is not None,
                    continuation_from={"task_id": row.id, "reason": action},
                )
            if answered_question is not None:
                self.service.actions.record_conversation_reply(
                    s,
                    research,
                    row,
                    answered_question,
                    body["reply"],
                )
            result = task_output(row)
            s.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=body["operation_id"],
                    request_hash=digest,
                    result=result,
                )
            )
            s.commit()
            return result

    def live(self, task_id, generation):
        with self.database.session() as s:
            r = s.get(TaskRow, task_id)
            return (
                r is not None and r.generation == generation and r.status in {"queued", "running"}
            )

    def write(
        self, task_id, generation, kind, data, *, status=None, artifact=None, explained_fit=None
    ):
        if kind == "overview_evidence_reused":
            artifact = ToolResult.model_validate(data).model_dump(mode="json")
        from grammosaic.assistant.tasks.web_sources import web_artifacts, web_index
        from grammosaic.research.delivery import visualization_delivery

        web_results = []
        delivered_visualization = visualization_delivery(artifact)
        if kind == "model_completed":
            web_results = web_artifacts(data.get("response", {}), research_id=None)
        if web_results:
            with self.database.session() as snapshot:
                task = snapshot.execute(
                    select(
                        TaskRow.research_id,
                        TaskRow.payload["input"]["evidence"],
                    ).where(TaskRow.id == task_id)
                ).first()
            if task is None:
                web_results = []
            else:
                for item in web_results:
                    item.update(research_id=task[0], evidence=task[1])
            if web_results:
                data = {**data, "saved_web_sources": [web_index(item) for item in web_results]}
        web_encoded = [(item["result_ref"], json.dumps(item)) for item in web_results]
        # Events and artifacts may contain large scientific reads. Encode before taking
        # SQLite's writer lock; the live-generation check still gates persistence.
        event_json = json.dumps({"kind": kind, "at": now(), "data": data})
        artifact_json = json.dumps(artifact) if artifact and artifact.get("result_ref") else None
        with self.database.session() as s:
            waiting_at = monotonic()
            s.execute(text("BEGIN IMMEDIATE"))
            locked_at = monotonic()
            row, frozen_requirements = s.execute(
                select(TaskRow, TaskRow.payload["frozen_review_requirements"])
                .options(defer(TaskRow.payload))
                .where(TaskRow.id == task_id)
            ).one()
            if row.generation != generation or row.status not in {"queued", "running"}:
                return False
            s.execute(
                EventRow.__table__.insert().values(
                    task_id=task_id,
                    generation=generation,
                    payload=type_coerce(event_json, Text),
                )
            )
            for reference, payload in web_encoded:
                s.execute(
                    text(
                        "INSERT INTO workspace_task_artifacts (task_id, ref, payload) "
                        "VALUES (:task_id, :ref, :payload) "
                        "ON CONFLICT (task_id, ref) DO UPDATE SET payload = excluded.payload"
                    ),
                    {"task_id": task_id, "ref": reference, "payload": payload},
                )
            if kind == "reviewer_initial":
                row.version += 1
                row.payload = {**row.payload, "reviewer_initial": data, "updated_at": now()}
            if artifact and artifact.get("result_ref"):
                s.execute(
                    text(
                        "INSERT INTO workspace_task_artifacts (task_id, ref, payload) "
                        "VALUES (:task_id, :ref, :payload) "
                        "ON CONFLICT (task_id, ref) DO UPDATE SET payload = excluded.payload"
                    ),
                    {"task_id": task_id, "ref": artifact["result_ref"], "payload": artifact_json},
                )
                if delivered_visualization is not None and artifact.get("research_id") == row.research_id:
                    delivery = row.payload.get("visualization_delivery") or {}
                    items = delivery["items"] if delivery.get("generation") == generation else []
                    if delivered_visualization not in items:
                        row.payload = {
                            **row.payload,
                            "visualization_delivery": {
                                "generation": generation,
                                "items": [*items, delivered_visualization],
                            },
                            "updated_at": now(),
                        }
                if (
                    artifact.get("tool")
                    in {
                        "research.record.save",
                        "analysis.model_comparison",
                        "workspace.requirement.save",
                        "workspace.requirement.remove",
                    }
                    and artifact.get("status") == "ok"
                ):
                    # Existing task-list refreshes expose findings while the worker
                    # continues, rather than waiting for a terminal status change.
                    row.payload = {**row.payload, "updated_at": now()}
                # Only committed, typed reads become visible partial evidence. Context itself is
                # broader than the compiled task and is not published as partial sample facts.
                if artifact["tool"] != "research.context":
                    source = located_source(artifact)
                    if source:
                        sources = {
                            v["result_ref"]: v for v in row.payload.get("partial_sources", [])
                        }
                        if sources.get(source["result_ref"]) != source:
                            sources[source["result_ref"]] = source
                            row.payload = {
                                **row.payload,
                                "partial_sources": list(sources.values()),
                            }
            if kind == "data_overview":
                row.payload = {
                    **row.payload,
                    "partial_data_overview": PreparationOverview.model_validate(data).model_dump(),
                }
            if kind == "search_plan":
                row.payload = {
                    **row.payload,
                    "partial_search_plan": SearchPlan.model_validate(data).model_dump(),
                }
            if kind == "candidate_group":
                group = CandidateGroup.model_validate(data).model_dump()
                groups = {
                    g["branch"]["id"]: g for g in row.payload.get("partial_candidate_groups", [])
                }
                groups[group["branch"]["id"]] = group
                row.payload = {**row.payload, "partial_candidate_groups": list(groups.values())}
            if kind == "requirements":
                row.payload = {
                    **row.payload,
                    "frozen_review_requirements": {
                        key: data[key] for key in ("plan_ids",) if key in data
                    },
                }
            if kind == "tool_completed" and data.get("read_failure"):
                failure = data["read_failure"]
                failures = row.payload.get("frozen_review_failures", {})
                key = json.dumps([failure["tool"], failure["input"]], sort_keys=True)
                row.payload = {**row.payload, "frozen_review_failures": {**failures, key: failure}}
            if kind == "requirements":
                frozen_requirements = row.payload["frozen_review_requirements"]
            if frozen_requirements and (
                artifact or kind == "requirements" or data.get("read_failure")
            ):
                from grammosaic.assistant.workflows.frozen_reviews import progress_items

                saved = {
                    a.ref: a.payload
                    for a in s.scalars(select(ArtifactRow).where(ArtifactRow.task_id == task_id))
                }
                saved.update(row.payload.get("frozen_review_failures", {}))
                if artifact and artifact.get("result_ref"):
                    saved[artifact["result_ref"]] = artifact
                progress = progress_items(frozen_requirements, saved)
                prior = row.payload.get("partial_delivery") or {"items": []}
                rest = [
                    i
                    for i in prior["items"]
                    if not i["id"].startswith(("facts:", "support:", "diagnostic:"))
                ]
                row.payload = {
                    **row.payload,
                    "partial_delivery": {
                        "status": "partial",
                        "items": rest + [item.model_dump() for item in progress],
                    },
                }
            if status:
                row.status = status
                row.version += 1
                row.payload = {**row.payload, "updated_at": now()}
                if kind == "result":
                    row.payload = {**row.payload, "result": data}
                if kind == "error":
                    row.payload = {**row.payload, "error": data["message"]}
                from grammosaic.research.delegations import update_from_task

                update_from_task(s, self.service, row, status)
                if (
                    kind == "result"
                    and status == "succeeded"
                    and explained_fit
                    and data.get("disposition") in {"answer", "deliver"}
                    and (data.get("delivery") or {}).get("status") == "complete"
                ):
                    from grammosaic.research.delegations import complete_fit_in_discussion

                    complete_fit_in_discussion(s, self.service, row, explained_fit)
            s.commit()
            wait = locked_at - waiting_at
            hold = monotonic() - locked_at
            if max(wait, hold) >= 1:
                logger.warning(
                    "Slow assistant write task=%s generation=%d kind=%s "
                    "wait_seconds=%.3f hold_seconds=%.3f encoded_bytes=%d",
                    task_id,
                    generation,
                    kind,
                    wait,
                    hold,
                    len(event_json) + len(artifact_json or ""),
                )
            return True

    def late_audit(self, task_id, generation, kind, data):
        if kind not in {"model_completed", "model_failed"}:
            return
        with self.database.session() as s:
            row = s.get(TaskRow, task_id)
            if row is None:
                return
            s.add(
                EventRow(
                    task_id=task_id,
                    generation=generation,
                    payload={
                        "kind": "late_" + kind,
                        "at": now(),
                        "data": {**data, "discarded": True},
                    },
                )
            )
            s.commit()

    def recover(self):
        with self.database.session() as s:
            s.execute(text("BEGIN IMMEDIATE"))
            for row in s.scalars(
                select(TaskRow).where(TaskRow.status.in_(["queued", "running", "stopping"]))
            ):
                events = [
                    e.payload
                    for e in s.scalars(
                        select(EventRow)
                        .where(EventRow.task_id == row.id, EventRow.generation == row.generation)
                        .order_by(EventRow.id)
                    )
                ]
                starts = [e["data"] for e in events if e["kind"] == "model_started"]
                ends = [
                    e["data"] for e in events if e["kind"] in {"model_completed", "model_failed"}
                ]
                completed = {e.get("call_id") for e in ends if e.get("call_id")}
                for index, call in enumerate(starts):
                    if (call.get("call_id") and call["call_id"] not in completed) or (
                        not call.get("call_id") and index >= len(ends)
                    ):
                        self.event(
                            s,
                            row,
                            "external_call_unknown",
                            {
                                "call_id": call.get("call_id"),
                                "name": call["name"],
                                "outcome": "unknown",
                                "automatic_replay": False,
                            },
                        )
                row.status = "interrupted"
                row.version += 1
                row.generation += 1
                row.payload = {**row.payload, "updated_at": now()}
                from grammosaic.research.delegations import update_from_task

                update_from_task(s, self.service, row, row.status)
                self.event(
                    s, row, "interrupted", {"message": "服务中断；已完成证据保留，未自动重放请求。"}
                )
            s.commit()
