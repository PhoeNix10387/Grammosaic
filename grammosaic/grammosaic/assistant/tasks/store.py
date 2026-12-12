"""Durable, owned preparation tasks. No fitting or implicit provider replay."""

import hashlib
import json
import logging
import sqlite3
import threading
import zlib
from pathlib import Path
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import (
    JSON,
    Boolean,
    Text,
    func,
    literal_column,
    null,
    select,
    text,
    true,
    tuple_,
    type_coerce,
)
from sqlalchemy.orm import defer

from grammosaic.app.evidence.references import restore_predictive_selection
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
from grammosaic.app.storage import (
    ArtifactRow, EventRow, ModelRequestRow, ModelResponseRow, ReceiptRecord, ResearchRecord, TaskRow,
)
from grammosaic.assistant.tasks.interjections import InterruptionDisposition, WorkResolution
from grammosaic.assistant.tasks.preparation_overview import PreparationOverview
from grammosaic.assistant.tasks.usage import ResearchUsage, is_codex_receipt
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
from grammosaic.config import ResourceConfig, variable_search_root
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.claims import Claim
from grammosaic.research.path import PathTarget
from grammosaic.research.delivery import DeliveryArtifact
from grammosaic.research.memory_contracts import ResearchMemory
from grammosaic.research.workspace import now

ACTIVE = ("queued", "running", "waiting_for_input", "stopping")
logger = logging.getLogger(__name__)


def _split_response_archive(kind, data):
    """Keep the provider's JSON bytes out of event projections and assistant context."""
    if kind != "model_failed" or "response_body" not in data:
        return data, None
    event_data = dict(data)
    body = event_data.pop("response_body")
    return event_data, zlib.compress(body, level=1)


class StartTask(Operation):
    requested_output: Literal["report"] | None = None
    viewing: ResearchObjectReference | None = None
    references: list[ResearchObjectReference] = Field(default_factory=list)
    expected_version: int = Field(ge=1)
    question: str = Field(min_length=1, max_length=20000)
    kind: Literal["assistant"] = "assistant"
    parent_id: str | None = None
    activity_id: str | None = Field(default=None, min_length=1)
    recommendation_index: int | None = Field(
        default=None,
        ge=0,
        strict=True,
        description="Zero-based selected next step from the completed parent task",
    )
    origin: Literal["user", "initial_question"] = "user"


class ReplaceUserMessage(Operation):
    event_id: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=20000)
    references: list[ResearchObjectReference] = Field(default_factory=list)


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
    interrupted_work_disposition: InterruptionDisposition | None = None
    discussion_only: bool | None = None  # Set by the host on completed deliveries.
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


class PreparationMember(Model):
    preparation_job_id: str | None = None
    generation: int | None = None
    status: str


def preparation_members(branches):
    return [
        PreparationMember(
            preparation_job_id=item.get("preparation_job_id"), generation=item.get("generation"),
            status="failed" if item.get("error") and item.get("status") == "ready" else item["status"],
        ).model_dump()
        for item in branches or []
    ]


class TaskPresentation(Model):
    requested_output: Literal["report"] | None = None
    preparation_members: list[PreparationMember] = Field(default_factory=list)
    activity_ids: list[str] = Field(default_factory=list)
    primary_activity_id: str | None = None
    products: list[DeliveryArtifact] = Field(default_factory=list)
    reply_links: dict[str, PathTarget] = Field(default_factory=dict, exclude_if=lambda value: not value)
    worker_continuation_task_id: str | None = None
    worker_completion_task_id: str | None = None
    worker_consumed_by: ActionContext | None = None
    reviewer_initial: dict | None = None
    review_resolution: dict | None = None
    worker: dict | None = None
    delegation_id: str | None = None
    interrupted_work: ActionContext | None = None
    work_resolution: WorkResolution | None = None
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
    origin: Literal["user", "initial_question", "host_continuation"] = "user"


class TaskReferenceSummary(Model):
    kind: str
    request: ResearchObjectReference
    label: str


class EditableUserMessage(Model):
    event_id: int
    text: str
    references: list[ResearchObjectReference]


class TaskSummary(TaskPresentation):
    references: list[TaskReferenceSummary]
    input_question: str = ""
    editable_message: EditableUserMessage | None = None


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
            "requested_output": (row.payload.get("request") or {}).get("requested_output"),
            "preparation_members": preparation_members((row.payload.get("preparation_delivery_group") or {}).get("branches")),
            "id": row.id,
            "research_id": row.research_id,
            "kind": row.kind,
            "status": row.status,
            "version": row.version,
            "generation": row.generation,
        }.items()
        if k in TaskOut.model_fields
    }



def legacy_comparison_candidate(result):
    if not result or result.get("disposition") != "deliver":
        return False
    if not (result.get("text") or "").strip():
        return False
    delivery = result.get("delivery") or {}
    items = delivery.get("items", [])
    if delivery.get("status") != "partial" or len(items) != 1:
        return False
    marker = items[0]
    return (
        marker.get("id") == "artifact:0"
        and marker.get("state") == "missing"
        and marker.get("description") == "result_interpretations"
    )


def project_comparison_result(session, task_id, generation, group, result):
    """Read legacy completion from its final citations and same-attempt tool receipts."""
    if (
        not group
        or not group.get("branches")
        or any(branch.get("status") != "ready" for branch in group["branches"])
        or not legacy_comparison_candidate(result)
    ):
        return result

    from grammosaic.assistant.workflows.comparison_delivery import (
        cited_comparison_refs,
        comparison_items,
    )

    refs = cited_comparison_refs(result)
    if not refs:
        return result
    artifact = ArtifactRow.payload
    event_ref = func.json_extract(EventRow.payload, "$.data.result_ref")
    event_tool = func.json_extract(EventRow.payload, "$.data.tool")
    comparison_tools = ("analysis.result", "analysis.model_comparison")
    # Build the same-attempt receipt set once. Re-scanning the event stream for each
    # cited artifact repeatedly decodes unrelated model and tool event payloads.
    committed = select(event_ref, event_tool).where(
        EventRow.task_id == task_id,
        EventRow.generation == generation,
        func.json_extract(EventRow.payload, "$.kind") == "tool_completed",
        func.json_extract(EventRow.payload, "$.data.status") == "ok",
        event_tool.in_(comparison_tools),
        event_ref.in_(refs),
    )
    artifact_tool = func.json_extract(artifact, "$.tool")
    rows = session.execute(select(
        ArtifactRow.ref,
        artifact_tool,
        func.json_quote(func.json_extract(artifact, "$.data.binding"), type_=JSON),
        func.json_type(artifact, "$.data.value"),
        func.json_quote(func.json_extract(artifact, "$.data.value.left"), type_=JSON),
        func.json_quote(func.json_extract(artifact, "$.data.value.right"), type_=JSON),
        func.json_extract(artifact, "$.data.value.value.comparable", type_=Boolean),
    ).where(
        ArtifactRow.task_id == task_id,
        ArtifactRow.ref.in_(refs),
        func.json_extract(artifact, "$.status") == "ok",
        tuple_(ArtifactRow.ref, artifact_tool).in_(committed),
    ).order_by(ArtifactRow.ref))
    observations = {
        ref: {
            "tool": tool,
            "status": "ok",
            "data": {
                "binding": binding,
                "value": (
                    {"left": left, "right": right, "value": {"comparable": comparable}}
                    if tool == "analysis.model_comparison" else result_type == "object"
                ),
            },
        }
        for ref, tool, binding, result_type, left, right, comparable in rows
    }
    checked = comparison_items(group, refs, observations)
    if checked and all(item.state == "fulfilled" for item in checked):
        return {**result, "delivery": {
            "status": "complete", "items": [item.model_dump(mode="json") for item in checked],
        }}
    return result


class TaskStore:
    def __init__(self, service, config=None):
        self.config = config or ResourceConfig()
        self.service = service
        self.database = service.database
        self.usage = ResearchUsage(self.database)

        self._poll_lock = threading.Lock()
        self._poll_reader = None

    def poll_tag(self, owner, research_id, *, view=None):
        # data_version is comparable only on the same connection. This read-only
        # observer never holds a transaction between requests.
        path = self.database.engine.url.database
        if not path or path == ":memory:" or self.database.engine.dialect.name != "sqlite":
            return None
        with self._poll_lock:
            if self._poll_reader is None:
                self._poll_reader = sqlite3.connect(
                    Path(path).resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False
                )
                self._poll_epoch = uuid4().hex
            version = self._poll_reader.execute("PRAGMA data_version").fetchone()[0]
        key = json.dumps([self._poll_epoch, owner, research_id, version, view]).encode()
        return '"' + hashlib.sha256(key).hexdigest() + '"'

    def close_poll_reader(self):
        with self._poll_lock:
            if self._poll_reader is not None:
                self._poll_reader.close()
                self._poll_reader = None

    def check_poll_owner(self, owner, research_id, task_id=None):
        with self.database.session() as session:
            if task_id is None:
                self.service.require_owner(session, owner, research_id)
            else:
                self._require_task_owner(session, owner, research_id, task_id)

    @staticmethod
    def _require_task_owner(session, owner, research_id, task_id):
        query = select(TaskRow.id).join(ResearchRecord, ResearchRecord.id == TaskRow.research_id).where(
            TaskRow.id == task_id, TaskRow.research_id == research_id, ResearchRecord.owner_id == owner,
        )
        if session.scalar(query.where(
            func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False)
        )) is None:
            raise NotFoundError

    def resources(self):
        from grammosaic.assistant.skills.registry import ROOT

        return {
            **{
                name: json.loads(path.read_text())[key]
                for name, path, key in (
                    ("literature", self.config.literature_root / "current.json", "sha256"),
                    (
                        "variables",
                        variable_search_root(self.config) / "current.json",
                        "manifest_sha256",
                    ),
                )
                if path.exists()
            },
            "skills": hashlib.sha256((ROOT / "registry.json").read_bytes()).hexdigest(),
        }

    def owned(self, session, owner, research_id, task_id):
        self.service.require_owner(session, owner, research_id)
        row = session.get(TaskRow, task_id)
        if row is None or row.research_id != research_id or row.payload.get("withdrawn"):
            raise NotFoundError
        return row

    def summaries(self, owner, research_id, *, workbench=False) -> list[TaskSummary]:
        from grammosaic.app.research.user_messages import _user_message, latest_research_user_event
        from grammosaic.research.activities import task_memberships
        from grammosaic.research.delivery import research_deliveries

        columns = ["id", "research_id", "kind", "status", "version", "generation"]
        generation_column = columns.index("generation")
        fields = [
            field
            for field in TaskPresentation.model_fields
            if field
            not in {*columns, "worker", "reviewer_initial", "primary_activity_id", "activity_ids", "products", "preparation_members"}
        ]
        if workbench:
            fields.remove("partial_data_overview")
        paths = [
            "$.request.requested_output" if field == "requested_output" else f"$.{field}"
            for field in fields
        ]
        worker_fields = ("title", "parent_task_id", "parent_generation", "delegation_id", "role")
        review_fields = ("retry_of", "stage", "review_stage", "subject")
        paths.extend(
            [
                "$.input.question",
                "$.reviewer_initial.summary",
                *(f"$.worker.{field}" for field in worker_fields),
                *(f"$.worker.review.{field}" for field in review_fields),
                "$.preparation_delivery_group.branches",
                "$.comparison_delivery",
                "$.visualization_delivery",
            ]
        )
        values = func.json_extract(TaskRow.payload, *paths, type_=JSON)
        if workbench:
            # Keep the overview identity while leaving scientific receipts in the original task.
            overview_path = f"$[{fields.index('result')}].data_overview"
            values = func.json_remove(
                values, *(f"{overview_path}.{field}" for field in ("wide_schema", "wide_summary", "availability")),
                type_=JSON,
            )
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
            event = s.get(EventRow, latest_research_user_event(s, research_id))
            latest = _user_message(event) if event and event.payload.get("replacement_tracking") else None
            memberships = task_memberships(s, research_id)
            rows = s.execute(
                select(
                    *(getattr(TaskRow, key) for key in columns),
                    values,
                    references,
                    func.json_type(TaskRow.payload, "$.worker"),
                    func.json_type(TaskRow.payload, "$.worker.review"),
                )
                .where(TaskRow.research_id == research_id,
                       func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False))
                .order_by(TaskRow.id)
            ).all()
            deliveries = {
                row[0]: delivery["items"]
                for row in rows
                if (delivery := row[len(columns)][-1]) is not None
                and delivery.get("generation") == row[generation_column]
            }
            directory = research_deliveries(s, research, deliveries)
            result = []
            for row in rows:
                projected = dict(zip(fields, row[len(columns)][: len(fields)], strict=True))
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
                            for key, value in zip(review_fields, extras[7:-3], strict=True)
                            if value is not None
                        }
                if extras[-2] and row[3] == "succeeded":
                    projected["result"] = project_comparison_result(
                        s, row[0], row[generation_column], extras[-2], projected.get("result"),
                    )
                result.append(
                    TaskSummary.model_validate(
                        {
                            **dict(zip(columns, row[: len(columns)], strict=True)),
                            **projected,
                            "preparation_members": preparation_members(extras[-3]),
                            "input_question": extras[0] or "",
                            "reviewer_initial": {"summary": extras[1]}
                            if extras[1] is not None
                            else None,
                            "worker": worker,
                            "activity_ids": memberships.get(row[0], ([], None))[0],
                            "primary_activity_id": memberships.get(row[0], ([], None))[1],
                            "products": directory.by_task.get(row[0], []),
                            "reply_links": directory.reply_links((projected.get("result") or {}).get("text")),
                            "references": row[len(columns) + 1],
                            "editable_message": (
                                EditableUserMessage(
                                    event_id=latest.event_id,
                                    text=latest.text,
                                    references=[ref.request for ref in latest.references],
                                )
                                if latest and latest.task_id == row[0] else None
                            ),
                        }
                    )
                )
            return result

    def list(self, owner, research_id):
        return [summary.model_dump(mode="json") for summary in self.summaries(owner, research_id)]

    def get(self, owner, research_id, task_id, *, include_products=False):
        from grammosaic.research.activities import task_memberships
        from grammosaic.research.delivery import research_deliveries

        with self.database.session() as s:
            row = self.owned(s, owner, research_id, task_id)
            output = task_output(row)
            if row.status == "succeeded" and row.payload.get("comparison_delivery"):
                output["result"] = project_comparison_result(
                    s, row.id, row.generation,
                    row.payload["comparison_delivery"], output.get("result"),
                )
            if not include_products:
                return output
            research = self.service.owned(s, owner, research_id)
            membership = task_memberships(s, research_id).get(task_id, ([], None))
            directory = research_deliveries(s, research)
            return {
                **output,
                "reply_links": directory.reply_links((output.get("result") or {}).get("text")),
                "activity_ids": membership[0],
                "primary_activity_id": membership[1],
                "products": [
                    item.model_dump(mode="json")
                    for item in directory.by_task.get(task_id, [])
                ],
            }

    def model_request(self, owner, research_id, task_id, event_id):
        """Read one original request for offline replay, including older inline events."""
        with self.database.session() as s:
            self._require_task_owner(s, owner, research_id, task_id)
            event = s.get(EventRow, event_id)
            if event is None or event.task_id != task_id or event.payload["kind"] != "model_started":
                raise NotFoundError
            data = dict(event.payload["data"])
            if data.pop("request_archive", None) == "zlib-json-v1":
                archived = s.scalars(select(ModelRequestRow).where(ModelRequestRow.event_id == event.id)).one()
                data.update(json.loads(zlib.decompress(archived.compressed)))
            return data

    def events(self, owner, research_id, task_id, after=0):
        with self.database.session() as s:
            self._require_task_owner(s, owner, research_id, task_id)
            events = [
                {
                    "id": r.id,
                    "generation": r.generation,
                    **{key: r.payload[key] for key in ("kind", "at", "data")},
                }
                for r in s.scalars(
                    select(EventRow)
                    .where(EventRow.task_id == task_id, EventRow.id > after,
                           EventRow.payload["kind"].as_string() != "withdrawn")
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
            legacy_results = [
                event for event in events
                if event["kind"] == "result" and legacy_comparison_candidate(event["data"])
            ]
            if legacy_results:
                generation, status, group = s.execute(select(
                    TaskRow.generation,
                    TaskRow.status,
                    TaskRow.payload["comparison_delivery"],
                ).where(TaskRow.id == task_id)).one()
                if status == "succeeded" and group:
                    for event in legacy_results:
                        if event["generation"] == generation:
                            event["data"] = project_comparison_result(
                                s, task_id, generation, group, event["data"],
                            )
            return events

    def artifacts(self, owner, research_id, task_id, *, reusable_tools=None):
        with self.database.session() as s:
            self._require_task_owner(s, owner, research_id, task_id)
            query = select(ArtifactRow).where(ArtifactRow.task_id == task_id)
            if reusable_tools is not None:
                query = query.where(literal_column("json_extract(payload, '$.tool')").in_(reusable_tools),
                                    literal_column("json_extract(payload, '$.status')") == "ok",
                                    text("""CASE WHEN json_extract(payload, '$.tool') = 'evidence.result' THEN json_type(payload, '$.data.predictive_selection') IS NULL ELSE 1 END"""))
            saved = {r.ref: r.payload for r in s.scalars(query)}
        if reusable_tools is not None:
            return saved
        return {ref: restore_predictive_selection(self.service, owner, research_id, artifact)
                for ref, artifact in saved.items()}

    def artifact(self, owner, research_id, task_id, reference):
        with self.database.session() as session:
            self._require_task_owner(session, owner, research_id, task_id)
            row = session.get(ArtifactRow, (task_id, reference))
            if row is None:
                raise NotFoundError("Evidence result not found")
            artifact = row.payload
        return restore_predictive_selection(self.service, owner, research_id, artifact)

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
        for optional in ("viewing", "requested_output"):
            if body.get(optional) is None:
                body.pop(optional, None)
        digest = hashlib.sha256(
            json.dumps([research_id, task_id, action, body], sort_keys=True).encode()
        ).hexdigest()
        # A retry returns the original frozen request before re-reading attachments.
        with self.database.session() as previous_session:
            self.service.require_owner(previous_session, owner, research_id)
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
                parent = (
                    self.owned(s, owner, research_id, body["parent_id"])
                    if body["parent_id"]
                    else None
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
                from grammosaic.assistant.tasks.interjections import foreground_target
                from grammosaic.assistant.tasks.session import initialize_turn, new_turn

                activity_ids = {
                    ref["request"]["activity_id"]
                    for ref in references
                    if ref["kind"] == "activity" and ref["request"].get("activity_id")
                }
                interrupted = (
                    foreground_target(s, research_id, parent)
                    if body["origin"] == "user" and recommendation_index is None
                    else None
                )
                parent_id = body["parent_id"] or (interrupted.id if interrupted else None)
                row = new_turn(
                    s,
                    research,
                    owner=owner,
                    question=body["question"],
                    resources=resources,
                    parent_id=parent_id,
                    extra={
                        "interrupted_work": {"task_id": interrupted.id, "generation": interrupted.generation}
                    } if interrupted else None,
                    activity_id=body["activity_id"]
                    or (next(iter(activity_ids)) if len(activity_ids) == 1 else None),
                    kind=body["kind"],
                    origin=body["origin"],
                    request=body,
                    references=references,
                )
                if parent is not None and interrupted is None and body["origin"] == "user":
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
                    operation_id=body["operation_id"],
                    continuation_from={"task_id": parent_id, "reason": "start"}
                    if parent_id
                    else None,
                    selected_recommendation=selected_recommendation,
                )
            else:
                row = self.owned(s, owner, research_id, task_id)
                if row.payload.get("withdrawn_from_generation"):
                    raise ConflictError("这项工作已由修改后的消息接替。")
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
                            "这项工作已在后续讨论中继续。请查看最新进展。"
                        )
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
                        "work_resolution": None,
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

    def resolve_interrupted_work(self, question_id, generation, disposition):
        from grammosaic.assistant.tasks.interjections import resolve

        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            question = session.get(TaskRow, question_id)
            if (
                question and question.generation == generation and question.status == "succeeded"
                and (question.payload.get("result") or {}).get("interrupted_work_disposition") == disposition
            ):
                resolve(self, session, question, disposition)
                session.commit()

    @staticmethod
    def _live_attempt(session, task_id, generation):
        return session.execute(
            select(TaskRow.id, TaskRow.generation).where(
                TaskRow.id == task_id,
                TaskRow.generation == generation,
                TaskRow.status.in_(("queued", "running")),
            )
        ).first()

    def live(self, task_id, generation):
        with self.database.session() as session:
            return self._live_attempt(session, task_id, generation) is not None

    def record_inherited_reads(self, task_id, generation, parent_id, references):
        """Record one restoration in order, without copying the parent's artifacts."""
        if not references:
            return True
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = self._live_attempt(session, task_id, generation)
            if row is None:
                return False
            for ref in references:
                self.event(
                    session, row, "evidence_reused", {"from_task": parent_id, "result_ref": ref}
                )
            session.commit()
        return True

    def write(
        self, task_id, generation, kind, data, *, status=None, artifact=None, explained_fit=None, issued=None
    ):
        if kind == "overview_evidence_reused":
            artifact = ToolResult.model_validate(data).model_dump(mode="json")
        from grammosaic.assistant.tasks.web_sources import web_artifacts, web_index
        from grammosaic.research.delivery import visualization_delivery

        web_results = []
        delivered_visualization = visualization_delivery(artifact)
        if kind == "tool_completed" and artifact and artifact.get("status") == "ok":
            from grammosaic.assistant.workflows.object_facts import common_sample_locator, pairing_locator

            value = (artifact.get("data") or {}).get("value") or {}
            if scenario := pairing_locator(artifact["tool"], value):
                data = {**data, "pairing_scenario": scenario}
            if sample := common_sample_locator(artifact["tool"], value):
                data = {**data, "common_sample": sample}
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
        data, response_archive = _split_response_archive(kind, data)
        compressed = None
        if kind == "model_started":
            fields = {key: data[key] for key in ("input", "tools", "schema") if key in data}
            if fields:
                raw = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()
                compressed = zlib.compress(raw, level=1)
                data = {key: value for key, value in data.items() if key not in fields}
                data["request_archive"] = "zlib-json-v1"
        citation_index = {"citation_locations": {}, "citation_quantities": {}}
        if kind == "result" and any(data.get(key) for key in ("claims", "result_interpretations", "plan_reviews")):
            from grammosaic.research.records import task_citation_index

            with self.database.session() as snapshot:
                study = snapshot.scalar(select(TaskRow.research_id).where(TaskRow.id == task_id))
                if study is not None:
                    citation_index = task_citation_index(snapshot, study, task_id, data, issued)
        event_json = json.dumps({"kind": kind, "at": now(), "data": data})
        artifact_json = json.dumps(artifact) if artifact and artifact.get("result_ref") else None
        with self.database.session() as s:
            waiting_at = monotonic()
            s.execute(text("BEGIN IMMEDIATE"))
            locked_at = monotonic()
            reads_review_progress = bool(
                data.get("read_failure")
                or artifact and artifact.get("tool") in ("analysis.predictive", "analysis.plan", "analysis.support")
            )
            requirement_field = TaskRow.payload["frozen_review_requirements"] if reads_review_progress else null()
            row, frozen_requirements = s.execute(
                select(TaskRow, requirement_field)
                .options(defer(TaskRow.payload))
                .where(TaskRow.id == task_id)
            ).one()
            if row.generation != generation or row.status not in {"queued", "running"}:
                return False
            if kind == "result" and status == "succeeded":
                # Derive the presentation from committed work in this generation. Membership
                # of an older activity or reading a frozen result is not a research change.
                payload = row.payload
                discussion_only = (
                    payload.get("origin", "user") == "user"
                    and not payload.get("background_delivery")
                    and payload.get("history_change_generation") != generation
                    and data.get("disposition") in {"answer", "deliver"}
                    and not any(data.get(key) for key in (
                        "sample_coverage", "candidate_groups", "data_overview", "proposals",
                    ))
                    and not explained_fit
                )
                data = {**data, "discussion_only": discussion_only}
                event_payload = func.json_set(type_coerce(event_json, Text), "$.data.discussion_only",
                                              func.json("true" if discussion_only else "false"))
            else:
                event_payload = type_coerce(event_json, Text)
            inserted = s.execute(
                EventRow.__table__.insert().values(
                    task_id=task_id,
                    generation=generation,
                    payload=event_payload,
                )
            )
            if compressed is not None:
                s.execute(ModelRequestRow.__table__.insert().values(
                    event_id=inserted.inserted_primary_key[0], compressed=compressed
                ))
            if response_archive is not None:
                s.add(ModelResponseRow(event_id=inserted.inserted_primary_key[0], compressed=response_archive))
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
                if (data.get("workspace_changed") and data.get("status") == "ok") or delivered_visualization is not None:
                    if row.payload.get("history_change_generation") != generation:
                        row.payload = {**row.payload, "history_change_generation": generation}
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
            if frozen_requirements:
                from grammosaic.assistant.workflows.frozen_reviews import progress_items

                prior = row.payload.get("partial_delivery") or {"items": []}
                if artifact and artifact.get("result_ref") and artifact["tool"] == "analysis.predictive":
                    progress = progress_items(frozen_requirements, {artifact["result_ref"]: artifact})
                    updated = {item.id for item in progress}
                    rest = [item for item in prior["items"] if item["id"] not in updated]
                else:
                    # Plan/support changes do not change the original predictive reading.
                    saved = {
                        a.ref: a.payload for a in s.scalars(select(ArtifactRow).where(
                            ArtifactRow.task_id == task_id,
                            literal_column("json_extract(payload, '$.tool')").in_(("analysis.plan", "analysis.support")),
                        ))
                    }
                    saved.update(row.payload.get("frozen_review_failures", {}))
                    rest = [item for item in prior["items"] if not item["id"].startswith(("facts:", "support:"))]
                    if kind == "requirements":
                        # Only bindings/status drive diagnostic progress, including inline legacy receipts.
                        for ref, status_, kind_, state, scope, check_status, error in s.execute(text("""
                            SELECT ref,json_extract(payload,'$.status'),json_extract(payload,'$.data.value.kind'),
                                json_extract(payload,'$.data.value.status'),json_extract(payload,'$.data.value.value.model_scope'),
                                json_extract(payload,'$.data.value.value.status'),json_extract(payload,'$.error')
                            FROM workspace_task_artifacts WHERE task_id=:task AND json_extract(payload,'$.tool')='analysis.predictive'
                        """), {"task": task_id}):
                            saved[ref] = {"tool":"analysis.predictive", "result_ref":ref, "status":status_,
                                "error":json.loads(error) if error else None,
                                "data":{"value":{"kind":kind_, "status":state,
                                    "value":{"status":check_status,"model_scope":scope}}}}
                        rest = [item for item in rest if not item["id"].startswith("diagnostic:")]
                    progress = progress_items(frozen_requirements, saved)
                    updated = {item.id for item in progress}
                    rest = [item for item in rest if item["id"] not in updated]
                row.payload = {
                    **row.payload,
                    "partial_delivery": {
                        "status": "partial",
                        "items": rest + [item.model_dump() for item in progress],
                    },
                }
            if status:
                from grammosaic.assistant.tasks.turn_changes import record_turn_changes

                record_turn_changes(s, row)
                row.status = status
                row.version += 1
                row.payload = {**row.payload, "updated_at": now()}
                if kind == "result":
                    row.payload = {**row.payload, "result": data, **citation_index}
                    if data.get("interrupted_work_disposition") and status == "succeeded":
                        from grammosaic.assistant.tasks.interjections import resolve

                        resolve(self, s, row, data["interrupted_work_disposition"])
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
                    len(event_json) + len(artifact_json or "") + len(compressed or b"") + len(response_archive or b""),
                )
            return True

    def late_audit(self, task_id, generation, kind, data):
        if kind not in {"model_completed", "model_failed"}:
            return
        data, response_archive = _split_response_archive(kind, data)
        with self.database.session() as s:
            s.execute(text("BEGIN IMMEDIATE"))
            row = s.get(TaskRow, task_id)
            if row is None:
                return
            if row.payload.get("withdrawn") or generation >= row.payload.get(
                "withdrawn_from_generation", generation + 1
            ):
                metrics = data.get("metrics") or {}
                if not is_codex_receipt(metrics):
                    return
                # The withdrawn attempt owns no deliverable, but its usage belongs
                # to the study. Retain only its provider accounting fields.
                data = {
                    "call_id": data.get("call_id"),
                    "metrics": {key: value for key, value in metrics.items() if key.startswith("codex_")},
                }
                response_archive = None
            event = EventRow(
                task_id=task_id,
                generation=generation,
                payload={"kind": "late_" + kind, "at": now(), "data": {**data, "discarded": True}},
            )
            s.add(event)
            if response_archive is not None:
                s.flush()
                s.add(ModelResponseRow(event_id=event.id, compressed=response_archive))
            s.commit()

    def recover(self):
        from grammosaic.assistant.tasks.session import preserve_user_request

        with self.database.session() as s:
            s.execute(text("BEGIN IMMEDIATE"))
            for row in s.scalars(
                select(TaskRow).where(TaskRow.status.in_(["queued", "running", "stopping"]))
            ):
                calls = s.execute(
                    select(
                        EventRow.payload["kind"].as_string(),
                        EventRow.payload["data"]["call_id"].as_string(),
                        EventRow.payload["data"]["name"].as_string(),
                        EventRow.payload["data"]["source"].as_string(),
                    ).where(
                        EventRow.task_id == row.id, EventRow.generation == row.generation,
                        EventRow.payload["kind"].as_string().in_(
                            ("model_started", "model_completed", "model_failed",
                             "late_model_completed", "late_model_failed")
                        ),
                    ).order_by(EventRow.id)
                )
                starts, ends = [], []
                for kind, call_id, name, source in calls:
                    if kind == "model_started":
                        starts.append((call_id, name, source))
                    else:
                        ends.append(call_id)
                completed = set(ends)
                for index, (call_id, name, source) in enumerate(starts):
                    if (call_id and call_id not in completed) or (
                        not call_id and index >= len(ends)
                    ):
                        self.event(
                            s,
                            row,
                            "external_call_unknown",
                            {
                                "call_id": call_id,
                                "name": name,
                                "outcome": "unknown",
                                "automatic_replay": False,
                                **({"metrics": {"codex_usage_incomplete": True}}
                                   if source == "surrogate" else {}),
                            },
                        )
                preserve_user_request(s, row)
                row.status = "interrupted"
                row.version += 1
                row.generation += 1
                row.payload = {**row.payload, "user_message_event_id": None, "updated_at": now()}
                from grammosaic.research.delegations import update_from_task

                update_from_task(s, self.service, row, row.status)
                self.event(
                    s, row, "interrupted", {"message": "服务中断；已完成证据保留，未自动重放请求。"}
                )
            s.commit()
