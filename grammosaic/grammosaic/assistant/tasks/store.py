"""Durable research tasks and recovery of their audited operations."""

import hashlib
import json
import logging
import zlib
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import Field
from sqlalchemy import (
    JSON,
    Text,
    case,
    func,
    literal_column,
    select,
    text,
    type_coerce,
)
from sqlalchemy.orm import defer

from grammosaic.app.research.action_contracts import ActionContext
from grammosaic.assistant.tasks.interjections import InterruptionDisposition, WorkResolution
from grammosaic.assistant.tasks.surrogate_threads import (
    reserve_reply_thread,
    retire_unfinished_loan,
    waiting_thread,
)
from grammosaic.assistant.tools.contracts import (
    LiteratureSynthesis,
    MeasurementAssessment,
)
from grammosaic.assistant.workflows.contracts import (
    CandidateGroup,
    Delivery,
    NextStepRecommendation,
    SearchPlan,
)
from grammosaic.assistant.workflows.sample_coverage import CoverageFigure
from grammosaic.config import ResourceConfig, variable_search_root
from grammosaic.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    ResearchVersionChanged,
)
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.choices import ProposalOut
from grammosaic.research.claims import ReplyClaim, reply_findings
from grammosaic.research.delegations import DeliveryChange
from grammosaic.research.delivery import DeliveryArtifact
from grammosaic.research.discussion import QuestionLink
from grammosaic.research.discussion_contracts import (
    ResearchObjectReference,
    ResearchObjectSnapshot,
    evidence_references,
)
from grammosaic.research.evidence_readings import restore_saved_selection
from grammosaic.research.knowledge.models import KnowledgeConfirmation
from grammosaic.research.memory_contracts import ResearchMemory
from grammosaic.research.naming import accept_draft, draft_text, matches_input_version
from grammosaic.research.objects import Operation
from grammosaic.research.path import PathTarget
from grammosaic.research.source_locations import SourceReference, located_source
from grammosaic.research.task_admission import ACTIVE_TASK_STATES
from grammosaic.research.user_messages import UserMessage
from grammosaic.research.workbench.state import ResearchOut
from grammosaic.storage.workspace import (
    ArtifactRow,
    EventRow,
    ModelRequestRow,
    ModelResponseRow,
    ReceiptRecord,
    ResearchRecord,
    TaskRow,
    WorkbenchRevisionRow,
)

logger = logging.getLogger(__name__)
_journal_timings = ContextVar("journal_timings", default=None)


class _JournalMeter:
    def __init__(self, task_id, generation):
        self.key = task_id, generation
        self.lock = Lock()
        self.writes = 0
        self.wait = self.hold = self.commit = 0.0

    def add(self, wait, hold, commit):
        # All readers share only these counters. Never lock across a database operation.
        with self.lock:
            self.writes += 1
            self.wait += wait
            self.hold += hold
            self.commit += commit


def journal_reader(read):
    """Carry just this attempt's meter into an executor, restoring the worker on exit."""
    meter = _journal_timings.get()
    if meter is None:
        return read

    def measured(*args):
        token = _journal_timings.set(meter)
        try:
            return read(*args)
        finally:
            _journal_timings.reset(token)

    return measured


@contextmanager
def observe_journal(task_id, generation):
    """Accumulate journal costs without putting another event on the write path."""
    meter = _JournalMeter(task_id, generation)
    token = _journal_timings.set(meter)
    try:
        yield
    finally:
        _journal_timings.reset(token)
        with meter.lock:
            writes, wait, hold, commit = meter.writes, meter.wait, meter.hold, meter.commit
        if writes:
            logger.log(
                logging.WARNING if wait + hold >= 1 else logging.INFO,
                "Assistant journal task=%s generation=%d writes=%d "
                "wait_seconds=%.3f hold_seconds=%.3f commit_seconds=%.3f",
                task_id, generation, writes, wait, hold, commit,
            )


def _split_response_archive(kind, data):
    """Keep the provider's JSON bytes out of event projections and assistant context."""
    if kind != "model_failed" or "response_body" not in data:
        return data, None
    event_data = dict(data)
    body = event_data.pop("response_body")
    return event_data, zlib.compress(body, level=1)


class StartTask(Operation):
    inquiry_id: str | None = Field(
        default=None, min_length=1,
        description=(
            "Research question selected at send time, independent of the assistant's pending "
            "questions."
        ),
    )
    requested_output: Literal["report"] | None = None
    viewing: ResearchObjectReference | None = None
    reading_cleared: bool = Field(
        default=False, description="The user removed the reading subject from this message."
    )
    references: list[ResearchObjectReference] = Field(default_factory=list)
    expected_version: int = Field(ge=1)
    question: str = Field(min_length=1, max_length=20000)
    kind: Literal["assistant"] = "assistant"
    parent_id: str | None = None
    new_discussion: bool = Field(
        default_factory=bool, strict=True, exclude_if=lambda value: not value,
        description=(
            "Start an independent discussion in this study. Keep selected evidence and shared "
            "research facts without continuing a conversation or interrupting active work."
        ),
    )
    parent_message_event_id: int | None = Field(
        default=None, gt=0, le=2**63 - 1, strict=True, exclude_if=lambda value: value is None,
        description="Visible message selecting a specific turn of the parent discussion.",
    )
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


class TaskResult(Model):
    knowledge_confirmations: list[KnowledgeConfirmation] = Field(
        default_factory=list, exclude_if=lambda entries: not entries,
    )
    delivery_change: DeliveryChange | None = Field(
        default=None, exclude_if=lambda change: change is None,
    )
    inline_links: dict[str, PathTarget] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    direction: QuestionLink | None = Field(default=None, exclude_if=lambda link: link is None)
    direction_notice: str | None = Field(default=None, exclude_if=lambda value: value is None)
    interrupted_work_disposition: InterruptionDisposition | None = None
    discussion_only: bool | None = None  # Set by the host on completed deliveries.
    sample_coverage: CoverageFigure | None = None
    disposition: (
        Literal["continue", "answer", "wait_background", "wait_researcher", "blocked", "deliver"]
        | None
    ) = None
    delivery: Delivery | None = None
    next_steps: list[NextStepRecommendation] = Field(default_factory=list)
    search_plan: SearchPlan | None = None
    candidate_groups: list[CandidateGroup] = Field(default_factory=list)
    status: Literal["answered", "needs_clarification"] | None = None
    text: str | None = None
    question: str | None = None
    reason: str | None = None
    literature: list[LiteratureSynthesis] = Field(default_factory=list)
    measurements: list[MeasurementAssessment] = Field(default_factory=list)
    claims: list[ReplyClaim] = Field(default_factory=list)
    sources: list[SourceReference] = Field(default_factory=list)
    proposals: list[ProposalOut] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class TaskPresentation(Model):
    recommendation_index: int | None = None
    inquiry_id: str | None = None
    viewing: ResearchObjectReference | None = None
    has_citations: bool | None = None
    requested_output: Literal["report"] | None = None
    activity_ids: list[str] = Field(default_factory=list)
    primary_activity_id: str | None = None
    products: list[DeliveryArtifact] = Field(default_factory=list)
    reply_links: dict[str, PathTarget] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    delegation_id: str | None = None
    interrupted_work: ActionContext | None = None
    background_from: ActionContext | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    work_resolution: WorkResolution | None = None
    background_delivery: bool = False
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
    user_message_event_id: int | None = Field(default=None, exclude_if=lambda value: value is None)
    assistant_message_event_id: int | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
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


def _reply_view(directory, result):
    """Expose the resolved destinations once, alongside the visible answer."""
    if not result:
        return {}
    visible = dict(result)
    links = directory.reply_links(visible.get("text"))
    links.update(visible.pop("inline_links", {}))
    return {"result": visible, "reply_links": links}


def _pin_viewing(view, research):
    """Keep a passive reading location at send time without creating an attachment."""
    if view["kind"] not in {"material", "exploration"}:
        return view
    saved = {item["id"]: item for item in research.payload["materials"]}
    if view["kind"] == "material":
        if view.get("adoption_digest"):
            return view
        adoption = saved.get(view["material_id"], {}).get("adoption")
        return {**view, "adoption_digest": adoption["digest"]} if adoption else None
    query = view["query"]
    if query.get("input_materials"):
        return view
    ids = dict.fromkeys([*query["variables"], *(query.get("sample_variables") or [])])
    if not all(saved.get(key, {}).get("adoption") for key in ids):
        return None
    return {**view, "query": {**query, "input_materials": [saved[key] for key in ids]}}


def task_output(row):
    return {
        k: v
        for k, v in {
            **row.payload,
            "has_citations": any((row.payload.get("citation_locations") or {}).values()),
            "requested_output": (row.payload.get("request") or {}).get("requested_output"),
            "viewing": (row.payload.get("request") or {}).get("viewing"),
            "recommendation_index": (row.payload.get("request") or {}).get("recommendation_index"),
            "id": row.id,
            "research_id": row.research_id,
            "kind": row.kind,
            "status": row.status,
            "version": row.version,
            "generation": row.generation,
        }.items()
        if k in TaskOut.model_fields
    }


def transferable_delegation(research, parent):
    identity = parent.payload.get("delegation_id")
    return next((
        value for value in research.payload.get("delegations", ())
        if value["id"] == identity and value["task_id"] == parent.id
        and value["status"] in {"active", "delivering", "waiting", "needs_input", "blocked"}
    ), None)


def take_over_delegation(research, parent, row, delegation, *, before_event=None):
    """Carry amendments with the work. Each new message gets its own interpretation."""
    from grammosaic.research.delegations import put

    changes = [
        change for change in parent.payload.get("mandate_changes", ())
        if before_event is None or change["message_event_id"] < before_event
    ]
    row.payload = {
        **row.payload,
        "delegation_id": delegation["id"],
        "background_delivery": False,
        **({"mandate_changes": changes} if changes else {}),
    }
    put(research, {**delegation, "task_id": row.id, "status": "active"})


def _task_directory(session, research, visualizations=None):
    from grammosaic.research.activities import task_memberships
    from grammosaic.research.delivery import delivery_origins, research_deliveries

    origins = delivery_origins(session, research.id)
    memberships = task_memberships(
        session, research.id, parents={key: entry.parent_id for key, entry in origins.items()}
    )
    return memberships, research_deliveries(session, research, visualizations, origins=origins)


class TaskStore:
    def __init__(self, service, config=None):
        self.config = config or ResourceConfig()
        self.service = service
        self.database = service.database
        self.on_stopped = None

        self._poll_epoch = uuid4().hex

    def _poll_tag(self, session, owner, research_id, view):
        # Authorize even a conditional hit. Neither the study nor any
        # task/event payload is loaded to determine whether it changed.
        state = session.execute(
            select(ResearchRecord.version, WorkbenchRevisionRow.revision)
            .outerjoin(WorkbenchRevisionRow)
            .where(ResearchRecord.id == research_id, ResearchRecord.owner_id == owner)
        ).one_or_none()
        if state is None:
            raise NotFoundError
        key = json.dumps([self._poll_epoch, owner, research_id, view, *state]).encode()
        return '"' + hashlib.sha256(key).hexdigest() + '"'

    def poll(self, owner, research_id, view, previous):
        with self.database.session() as session:
            if previous and previous == self._poll_tag(session, owner, research_id, view):
                return previous, None
            # SQLite's legacy driver does not start a snapshot on SELECT.
            # Re-read the identifier and all parts of the changed view together.
            session.execute(text("BEGIN"))
            tag = self._poll_tag(session, owner, research_id, view)
            return tag, self.summaries(owner, research_id, session=session)

    @staticmethod
    def _require_task_owner(session, owner, research_id, task_id):
        query = (
            select(TaskRow.id)
            .join(ResearchRecord, ResearchRecord.id == TaskRow.research_id)
            .where(
                TaskRow.id == task_id,
                TaskRow.research_id == research_id,
                ResearchRecord.owner_id == owner,
            )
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

    def summaries(self, owner, research_id, *, session=None) -> list[TaskSummary]:
        from grammosaic.research.history_reading import visible_generation
        from grammosaic.research.user_messages import (
            USER_INPUT_SOURCES,
            latest_editable_input,
            reference_selector,
            request_event_id,
        )

        def message_event(*filters):
            return select(func.max(EventRow.id)).where(
                EventRow.task_id == TaskRow.id,
                EventRow.generation <= TaskRow.generation,
                *visible_generation(EventRow.generation),
                *filters,
            ).correlate(TaskRow).scalar_subquery()

        kind = EventRow.payload["kind"].as_string()
        data = EventRow.payload["data"]
        user_event = message_event(
            # A stop retires the attempt while the displayed question keeps its event.
            EventRow.id == request_event_id(),
            kind == "message", data["role"].as_string() == "user",
            data["source"].as_string().in_(USER_INPUT_SOURCES),
        )
        assistant_event = message_event(
            EventRow.generation == func.coalesce(
                TaskRow.payload["withdrawn_from_generation"].as_integer() - 1, TaskRow.generation
            ),
            kind.in_(("result", "reply")),
            func.coalesce(data["role"].as_string(), "assistant") == "assistant",
            func.coalesce(data["text"].as_string(), data["question"].as_string(), "") != "",
        )

        columns = ["id", "research_id", "kind", "status", "version", "generation"]
        generation_column = columns.index("generation")
        fields = [
            field
            for field in TaskPresentation.model_fields
            if field
            not in {
                *columns,
                "has_citations",
                "primary_activity_id",
                "activity_ids",
                "products",
            }
        ]
        paths = [
            f"$.request.{field}"
            if field in {"requested_output", "viewing", "recommendation_index"}
            else f"$.{field}"
            for field in fields
        ]
        paths.extend(["$.input.question", "$.visualization_delivery"])
        values = func.json_extract(TaskRow.payload, *paths, type_=JSON)
        entries = func.json_each(TaskRow.payload, "$.references").table_valued("value")
        reference = entries.c.value
        chart_title = func.json_extract(reference, "$.visual_selection.title", type_=Text)
        mark = func.json_extract(reference, "$.visual_selection.items[0].label", type_=Text)
        # A link names the frozen mark, never the current revision of its plot.
        chart_label = case(
            ((func.json_array_length(reference, "$.visual_selection.items") == 1)
             & (mark != chart_title) & (mark != ""), chart_title + "，" + mark),
            else_=chart_title,
        )
        references = select(
            func.json_group_array(
                func.json_object(
                    "kind",
                    func.json_extract(reference, "$.kind"),
                    "request",
                    reference_selector(reference),
                    "label",
                    func.coalesce(
                        chart_label,
                        func.json_extract(reference, "$.value.title"),
                        func.json_extract(reference, "$.value.filename"),
                        func.json_extract(reference, "$.value.name"),
                        func.json_extract(reference, "$.value.source_title"),
                        func.json_extract(reference, "$.value.activity.title"),
                        func.json_extract(reference, "$.value.node.title"),
                        func.json_extract(reference, "$.value.edge.label"),
                        func.json_extract(reference, "$.request.artifact_name"),
                        "",
                    ),
                ),
                type_=JSON,
            )
        ).scalar_subquery()
        with (nullcontext(session) if session is not None else self.database.session()) as s:
            research = self.service.delivery_index(s, owner, research_id)
            latest = latest_editable_input(s, research_id)
            rows = s.execute(
                select(
                    *(getattr(TaskRow, key) for key in columns),
                    values,
                    references,
                    user_event,
                    assistant_event,
                    func.json_extract(TaskRow.payload, "$.citation_locations").is_not(None)
                    & (func.json_extract(TaskRow.payload, "$.citation_locations") != "{}"),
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
            memberships, directory = _task_directory(s, research, deliveries)
            result = []
            for row in rows:
                projected = dict(zip(fields, row[len(columns)][: len(fields)], strict=True))
                input_question = row[len(columns)][len(fields)]
                # Supply defaults for absent optional values through the schema,
                # preserving complete visible delivery and partial progress.
                projected = {key: value for key, value in projected.items() if value is not None}
                result.append(
                    TaskSummary.model_validate(
                        {
                            **dict(zip(columns, row[: len(columns)], strict=True)),
                            **projected,
                            "has_citations": bool(row[-1]),
                            "input_question": input_question or "",
                            "activity_ids": memberships.get(row[0], ([], None))[0],
                            "primary_activity_id": memberships.get(row[0], ([], None))[1],
                            "products": directory.by_task.get(row[0], []),
                            **_reply_view(directory, projected.get("result")),
                            "references": row[len(columns) + 1],
                            "user_message_event_id": row[len(columns) + 2],
                            "assistant_message_event_id": row[len(columns) + 3],
                            "editable_message": (
                                EditableUserMessage(
                                    event_id=latest.event_id,
                                    text=latest.text,
                                    references=latest.references,
                                )
                                if latest and latest.task_id == row[0]
                                else None
                            ),
                        }
                    )
                )
            return result

    def list(self, owner, research_id):
        return [summary.model_dump(mode="json") for summary in self.summaries(owner, research_id)]

    def get(self, owner, research_id, task_id, *, include_products=False):
        with self.database.session() as s:
            row = self.owned(s, owner, research_id, task_id)
            output = task_output(row)
            if not include_products:
                return output
            research = self.service.delivery_index(s, owner, research_id)
            memberships, directory = _task_directory(s, research)
            membership = memberships.get(task_id, ([], None))
            return {
                **output,
                **_reply_view(directory, output.get("result")),
                "activity_ids": membership[0],
                "primary_activity_id": membership[1],
                "products": [
                    item.model_dump(mode="json") for item in directory.by_task.get(task_id, [])
                ],
            }

    def evidence_delivery(self, owner, research_id, task_id):
        """Offline audit of this task's requests, independent of the current thread."""
        from grammosaic.assistant.tasks.evidence_delivery import audit

        with self.database.session() as session:
            self._require_task_owner(session, owner, research_id, task_id)
            return audit(session, research_id, task_id)

    def model_request(self, owner, research_id, task_id, event_id):
        """Read one original request for offline replay, including older inline events."""
        with self.database.session() as s:
            self._require_task_owner(s, owner, research_id, task_id)
            event = s.get(EventRow, event_id)
            if (event is None or event.task_id != task_id
                    or event.payload["kind"] not in {
                        "model_started", "native_request", "native_feedback"
                    }):
                raise NotFoundError
            data = dict(event.payload["data"])
            if data.pop("request_archive", None) == "zlib-json-v1":
                archived = s.scalars(
                    select(ModelRequestRow).where(ModelRequestRow.event_id == event.id)
                ).one()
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
                and event["data"].get("tool") == "web.fetch"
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
                        ),
                    )
                ):
                    sources[ref] = [
                        {"url": url, "title": title, "scope": scope or "page_read"}
                    ] if url else []
                for event in web_events:
                    data = event["data"]
                    if data["result_ref"] in sources:
                        event["data"] = {**data, "web_sources": sources[data["result_ref"]]}
            return events

    def inheritable_parent(self, owner, research_id, row):
        """A task's shared artifacts cannot isolate one of its older generations."""
        from sqlalchemy.orm import aliased

        child = aliased(TaskRow)
        generation = child.payload["parent_turn"]["generation"].as_integer()
        with self.database.session() as session:
            return session.execute(
                select(TaskRow.id)
                .join(child, child.payload["parent_id"].as_string() == TaskRow.id)
                .where(
                    child.id == row["id"], child.research_id == research_id,
                    TaskRow.id == row["parent_id"], TaskRow.research_id == research_id,
                    TaskRow.payload["owner"].as_string() == owner,
                    TaskRow.payload["withdrawn"].as_boolean().is_not(True),
                    generation.is_(None) | (generation == TaskRow.generation),
                )
            ).mappings().one_or_none()

    def artifacts(self, owner, research_id, task_id, *, reusable_tools=None):
        with self.database.session() as s:
            self._require_task_owner(s, owner, research_id, task_id)
            query = select(ArtifactRow).where(ArtifactRow.task_id == task_id)
            if reusable_tools is not None:
                query = query.where(
                    literal_column("json_extract(payload, '$.tool')").in_(reusable_tools),
                    literal_column("json_extract(payload, '$.status')") == "ok",
                )
            saved = {r.ref: r.payload for r in s.scalars(query)}
        if reusable_tools is not None:
            return saved
        return {ref: restore_saved_selection(self.service, owner, research_id, artifact)
                for ref, artifact in saved.items()}

    def artifact(self, owner, research_id, task_id, reference):
        with self.database.session() as session:
            self._require_task_owner(session, owner, research_id, task_id)
            row = session.get(ArtifactRow, (task_id, reference))
            if row is None:
                raise NotFoundError("Evidence result not found")
            artifact = row.payload
        return restore_saved_selection(self.service, owner, research_id, artifact)

    def event(self, session, row, kind, data):
        session.add(
            EventRow(
                task_id=row.id,
                generation=row.generation,
                payload={"kind": kind, "at": utc_now_iso(), "data": data},
            )
        )

    def command(self, owner, research_id, action, request, task_id=None):
        body = request.model_dump()
        if not body.get("reading_cleared"):
            body.pop("reading_cleared", None)
        # Only a passive reading accompanies an unqualified question. A user
        # selection wins over the canvas, even when it is deliberately empty.
        if evidence_references(body.get("references") or []) or body.get("reading_cleared"):
            body.pop("viewing", None)
        for optional in ("viewing", "requested_output", "inquiry_id"):
            if body.get(optional) is None:
                body.pop(optional, None)
        digest = hashlib.sha256(
            json.dumps([research_id, task_id, action, body], sort_keys=True).encode()
        ).hexdigest()
        def saved_response(session, receipt):
            if receipt.request_hash != digest:
                raise ConflictError("Operation ID reused")
            task = session.get(TaskRow, receipt.result["id"])
            if (
                not task or task.research_id != research_id or task.payload.get("withdrawn")
                or (task.payload.get("withdrawn_from_generation")
                    and receipt.result["generation"] >= task.payload["withdrawn_from_generation"])
            ):
                raise ConflictError("这条消息已被改写，请查看当前讨论。")
            return receipt.result

        # A retry returns the original frozen request before re-reading attachments.
        with self.database.session() as previous_session:
            self.service.require_owner(previous_session, owner, research_id)
            previous = previous_session.get(ReceiptRecord, (owner, body["operation_id"]))
            if previous is not None:
                return saved_response(previous_session, previous)

        from grammosaic.app.research.discussions import freeze_reference
        from grammosaic.research.variable_references import save_definitions

        definitions = {}
        references = (
            [
                freeze_reference(
                    self.service, owner, research_id, reference, definitions=definitions
                )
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
                return saved_response(s, receipt)
            save_definitions(s, definitions)
            if view := body.get("viewing"):
                body["viewing"] = _pin_viewing(view, research)
                if body["viewing"] is None:
                    # A missing location cannot silently redirect a follow-up to an older page.
                    body["reading_cleared"] = True
            if action == "start":
                if not matches_input_version(s, research, body["expected_version"]):
                    raise ResearchVersionChanged(ResearchVersionChanged.user_message)
                independent = body.get("new_discussion")
                if independent:
                    if body["origin"] != "user" or any(
                        body.get(key) is not None
                        for key in ("parent_id", "parent_message_event_id", "recommendation_index")
                    ):
                        raise InvalidInputError("另起讨论不能同时接续原消息或原建议。")
                    # A task can start while an independent draft is open. Never reinterpret
                    # an explicit choice as an interruption, even on a retry.
                    if s.scalar(select(TaskRow.id).where(
                        TaskRow.research_id == research_id,
                        TaskRow.status.in_(("queued", "running", "stopping")),
                        func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False),
                    ).limit(1)):
                        raise ConflictError("请等当前任务结束后再另起讨论，或接回当前讨论。")
                parent = (
                    self.owned(s, owner, research_id, body["parent_id"])
                    if body["parent_id"]
                    else None
                )
                from grammosaic.assistant.tasks.session import (
                    initialize_turn,
                    new_turn,
                    selected_parent_turn,
                )

                selected_turn = None
                if event_id := body.get("parent_message_event_id"):
                    if parent is None or body["origin"] != "user":
                        raise ConflictError("请指定原消息所属的讨论。")
                    selected_turn = selected_parent_turn(s, parent, event_id)
                historical = (
                    selected_turn is not None and selected_turn["generation"] != parent.generation
                )
                selected_recommendation = None
                recommendation_index = body["recommendation_index"]
                if recommendation_index is not None:
                    if (
                        historical or parent is None or parent.status != "succeeded"
                        or body["origin"] != "user"
                    ):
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

                activity_ids = {
                    ref["request"]["activity_id"]
                    for ref in references
                    if ref["kind"] == "activity" and ref["request"].get("activity_id")
                }
                interrupted = (
                    foreground_target(s, research_id, parent)
                    if not independent and not historical
                    and body["origin"] == "user" and recommendation_index is None
                    else None
                )
                predecessor = parent or interrupted
                parent_id = predecessor.id if predecessor else None
                continuation = (
                    {
                        "task_id": predecessor.id,
                        "generation": predecessor.generation,
                        "reason": "start",
                    }
                    if predecessor
                    else None
                )
                from grammosaic.research.discussion import question_at_send

                inquiry = body.get("inquiry_id")
                if historical:
                    # A follow-up on an earlier delivery cannot adopt the later direction.
                    inquiry = (
                        inquiry or selected_turn.get("inquiry_id")
                        or parent.payload.get("inquiry_id")
                    )
                question_id = question_at_send(
                    s, research_id, inquiry, None if historical else predecessor
                )
                row = new_turn(
                    s,
                    research,
                    owner=owner,
                    question=body["question"],
                    resources=resources,
                    parent_id=parent_id,
                    extra={
                        **({"inquiry_id": question_id} if question_id else {}),
                        **({"parent_turn": selected_turn} if selected_turn else {}),
                        **(
                            {
                                "interrupted_work": {
                                    "task_id": interrupted.id,
                                    "generation": interrupted.generation,
                                }
                            }
                            if interrupted
                            else {}
                        ),
                    },
                    activity_id=body["activity_id"]
                    or (next(iter(activity_ids)) if len(activity_ids) == 1 else None),
                    kind=body["kind"],
                    origin=body["origin"],
                    request=body,
                    references=references,
                )
                if (
                    not historical and parent is not None and interrupted is None
                    and body["origin"] == "user" and recommendation_index is None
                    and body.get("requested_output") != "report"
                    and parent.status not in {"stopped", "interrupted"}
                    and (delegation := transferable_delegation(research, parent))
                ):
                    cursor = waiting_thread(s, parent, owner)
                    self.service.actions._finish_source(s, parent)
                    if cursor:
                        reserve_reply_thread(s, cursor, row)
                    take_over_delegation(research, parent, row, delegation)
                initialize_turn(
                    s,
                    research,
                    row,
                    source="user_request" if body["origin"] == "user" else "initial_question",
                    message=body["question"],
                    operation_id=body["operation_id"],
                    continuation_from=continuation,
                    selected_recommendation=selected_recommendation,
                )
            else:
                row = self.owned(s, owner, research_id, task_id)
                if row.payload.get("withdrawn_from_generation"):
                    raise ConflictError("这项工作已由修改后的消息接替。")
                if row.version != body["expected_version"]:
                    raise ConflictError("任务状态已变化。")
                if action == "stop":
                    if row.status not in ACTIVE_TASK_STATES:
                        raise ConflictError("任务已结束。")
                    from grammosaic.research import background_work
                    from grammosaic.research.user_messages import preserve_user_request

                    preserve_user_request(s, row)

                    if row.payload.get("delegation_id"):
                        background_work.stop(
                            s, self.service, research, row.payload["delegation_id"]
                        )
                    else:
                        background_work.stop_for_task(
                            s, self.service, research, row.id, row.generation
                        )
                    retire_unfinished_loan(s, row)
                    row.status = "stopped"
                    row.generation += 1
                    self.event(s, row, "stopped", {})
                elif action in {"continue", "reply"}:
                    if row.status not in {"stopped", "interrupted", "failed", "waiting_for_input"}:
                        raise ConflictError("任务不能继续。")
                    if (row.payload.get("work_resolution") or {}).get("disposition") in {
                        "stopped", "superseded",
                    }:
                        raise ConflictError("这项工作已在追问中撤回或替换，请从新的请求继续。")
                    if row.payload.get("delegation_id"):
                        from grammosaic.research.delegations import find

                        delegation = find(research, row.payload["delegation_id"])
                        if (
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
                        row.payload = {
                            **row.payload,
                            "request": {
                                **row.payload.get("request", {}),
                                "viewing": body.get("viewing"),
                            },
                        }
                    if action == "reply" and request.references is not None:
                        row.payload = {**row.payload, "references": references}
                    from grammosaic.research import background_work
                    from grammosaic.research.user_messages import preserve_user_request

                    # A stop ends the notification chain. A retry after an outage
                    # must still see the original runs, including saved completions.
                    resume = (
                        background_work.inherited_background_link(row)
                        if action == "continue"
                        and row.status != "stopped"
                        and not body["reply"].strip()
                        else None
                    )
                    runs = (
                        background_work.interrupted_handoff(s, row)
                        if row.status == "interrupted"
                        else background_work.pending_handoff(s, row, same_task=True)
                    )
                    cursor = waiting_thread(s, row, owner) if action == "reply" else None
                    preserve_user_request(s, row)
                    row.status = "queued"
                    row.generation += 1
                    if cursor:
                        reserve_reply_thread(s, cursor, row)
                    background_work.handoff(runs, row)
                    row.payload = {
                        **row.payload,
                        "error": None,
                        "result": None,
                        "question": row.payload["question"]
                        + ("\n研究者补充：" + body["reply"] if body["reply"] else ""),
                        "user_message_event_id": None,
                        "work_resolution": None,
                    }
                else:
                    raise ValueError("Unknown task command")
                row.version += 1
                row.payload = {**row.payload, "updated_at": utc_now_iso()}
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
                    continuation_from=resume or {"task_id": row.id, "reason": action},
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
        if action == "stop" and self.on_stopped:
            self.on_stopped(owner, research_id, task_id, result["generation"] - 1)
        return result

    def resolve_interrupted_work(self, question_id, generation, disposition):
        from grammosaic.assistant.tasks.interjections import resolve

        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            question = session.get(TaskRow, question_id)
            if (
                question
                and question.generation == generation
                and question.status == "succeeded"
                and (question.payload.get("result") or {}).get("interrupted_work_disposition")
                == disposition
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
            known = {
                ref
                for record in session.scalars(
                    select(EventRow.payload).where(
                        EventRow.task_id == task_id, EventRow.generation == generation,
                        EventRow.payload["kind"].as_string() == "evidence_inherited",
                    )
                )
                if record["data"]["from_task"] == parent_id
                for ref in record["data"]["result_refs"]
            }
            pending = [ref for ref in dict.fromkeys(references) if ref not in known]
            if not pending:
                return True
            self.event(
                session, row, "evidence_inherited", {"from_task": parent_id, "result_refs": pending}
            )
            session.commit()
        return True

    def write(
        self,
        task_id,
        generation,
        kind,
        data,
        *,
        status=None,
        artifact=None,
        issued=None,
        reply_direction=None,
        offer_repair=False,
        yield_to_question=False,
        thread_checkpoint=None,
        stage_revision=None,
    ):
        from grammosaic.assistant.tasks.web_sources import (
            WEB_SOURCE_EVENTS,
            web_artifacts,
            web_index,
        )
        from grammosaic.research.delivery import visualization_delivery, visualization_delivery_key

        # Independent requests share the journal and metering, never the parent's
        # thread cursor, proposed title, visible dialogue or web observations.
        review = kind.startswith("model_") and data.get("review_id") is not None
        if review:
            thread_checkpoint = None
            if kind == "model_completed":
                data = {**data, "tool_narration_public": False}
        web_results = []
        if kind == "progress" and "stage_revision" in data:
            data = dict(data)
            stage_revision = data.pop("stage_revision")
        delivered_visualization = visualization_delivery(artifact)
        if kind == "tool_completed" and artifact and artifact.get("status") == "ok":
            from grammosaic.assistant.workflows.object_facts import (
                common_sample_locator,
                pairing_locator,
            )

            value = (artifact.get("data") or {}).get("value") or {}
            if artifact["tool"] == "research.review" and value.get("calculation"):
                data = {**data, "calculation_status": value["calculation"]["status"]}
            if scenario := pairing_locator(artifact["tool"], value):
                data = {**data, "pairing_scenario": scenario}
            if sample := common_sample_locator(artifact["tool"], value):
                data = {**data, "common_sample": sample}
        if kind in WEB_SOURCE_EVENTS and not review:
            web_results = web_artifacts(data.get("response", {}), research_id=None)
        if web_results:
            with self.database.session() as snapshot:
                task = snapshot.execute(
                    select(TaskRow.research_id).where(TaskRow.id == task_id)
                ).scalar_one_or_none()
            if task is None:
                web_results = []
            else:
                for item in web_results:
                    item["research_id"] = task
            if web_results:
                data = {**data, "saved_web_sources": [web_index(item) for item in web_results]}
        web_encoded = [(item["result_ref"], json.dumps(item)) for item in web_results]
        # Events and artifacts may contain large scientific reads. Encode before taking
        # SQLite's writer lock; the live-generation check still gates persistence.
        data, response_archive = _split_response_archive(kind, data)
        compressed = None
        if kind in {"model_started", "native_request", "native_feedback"}:
            fields = {
                key: data[key]
                for key in ("input", "tools", "schema", "receipt_refs") if key in data
            }
            if fields:
                raw = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()
                compressed = zlib.compress(raw, level=1)
                data = {key: value for key, value in data.items() if key not in fields}
                data["request_archive"] = "zlib-json-v1"
        citation_index = {"citation_locations": {}, "citation_quantities": {}}
        source_notes, missed_note = {}, False
        if kind == "result" and data.get("claims"):
            from grammosaic.research.records import task_citation_index

            with self.database.session() as snapshot:
                identity = snapshot.execute(
                    select(TaskRow.research_id, TaskRow.payload["owner"].as_string())
                    .where(TaskRow.id == task_id)
                ).first()
                if identity:
                    study, owner = identity
                    citation_index = task_citation_index(snapshot, study, task_id, data, issued)
            if (identity and owner and status == "succeeded"
                    and any(c.get("reading_title") for c in data["claims"])):
                from grammosaic.research.knowledge.answer import prepare

                source_notes, missed_note = prepare(
                    (self.service, owner, study), data, citation_index["citation_locations"]
                )
        at = utc_now_iso()
        event_json = json.dumps({"kind": kind, "at": at, "data": data})
        artifact_json = json.dumps(artifact) if artifact and artifact.get("result_ref") else None
        with self.database.session() as s:
            waiting_at = monotonic()
            s.execute(text("BEGIN IMMEDIATE"))
            locked_at = monotonic()
            row = s.scalars(
                select(TaskRow).options(defer(TaskRow.payload)).where(TaskRow.id == task_id)
            ).one()
            if row.generation != generation or row.status not in {"queued", "running"}:
                return False
            if review and kind == "model_started":
                if row.status != "running":
                    return False
                yield_to_question = True
            if kind == "request_scope":
                from grammosaic.research.mandates import interpret

                interpret(s, row, data)
            if (kind == "error" and status == "failed"
                    and self._confirm_report(s, row, "disconnect")):
                s.commit()
                return True
            if yield_to_question:
                from grammosaic.research.task_admission import yield_if_queued

                # Linearize admission and final delivery with the user's own
                # message transaction. A previously finished read stays historical.
                yield_if_queued(s, row)
            # Collapse only adjacent identical signals. An intervening retry, a new
            # call or an intervening tool operation starts a fresh progress state.
            if (kind in {"model_progress", "progress"} and not stage_revision
                    and status is None and artifact is None):
                previous = s.execute(
                    text("""
                        SELECT CASE WHEN json_extract(payload, '$.kind')=:kind
                                    THEN json_extract(payload, '$.data') END,
                               json_extract(payload, '$.at')
                        FROM workspace_task_events
                        WHERE task_id=:task AND generation=:generation ORDER BY id DESC LIMIT 1
                    """),
                    {"task": task_id, "generation": generation, "kind": kind},
                ).first()
                # A long response produces a fresh signal every 30 seconds. Keep
                # those timestamps while collapsing duplicate adjacent signals.
                repeated = previous and previous[0] and json.loads(previous[0]) == data
                if repeated and (
                    data.get("state") != "responding"
                    or datetime.fromisoformat(at) - datetime.fromisoformat(previous[1])
                    < timedelta(seconds=25)
                ):
                    return True
            if kind == "result" and (
                "knowledge_confirmations" in data or row.payload.get("knowledge_pending")
            ):
                from grammosaic.research.knowledge.confirmations import present

                data = present(row, data)
                event_json = json.dumps({"kind": kind, "at": at, "data": data})
            if kind == "result" and status == "succeeded":
                if reply_direction or source_notes:
                    from grammosaic.research.mandates import check_operation

                    check_operation(s, row, {"edit"})
                    if reply_direction and getattr(reply_direction[0], "judgments", None):
                        check_operation(s, row, {"adopt"})
                direction_changed = False
                skipped_revision = False
                if source_notes:
                    from grammosaic.research.knowledge.answer import attach
                    from grammosaic.research.turn_changes import record_turn_changes

                    record_turn_changes(s, row)
                    skipped_revision = attach(
                        s, self.service, row, source_notes, citation_index["citation_locations"]
                    )
                if reply_direction or row.payload.get("inquiry_id"):
                    from grammosaic.research.discussion import DirectionReceipt, deliver
                    from grammosaic.research.turn_changes import record_turn_changes

                    record_turn_changes(s, row)
                    update, seen = reply_direction or (None, {})
                    try:
                        with s.begin_nested():
                            # A judgment may cite a claim in this very reply. Expose its canonical
                            # record in this transaction before resolving a question-specific use.
                            if update and update.judgments:
                                row.payload = {**row.payload, "result": data, **citation_index}
                                s.flush()
                            receipt = DirectionReceipt()
                            link = deliver(s, self.service, row, update, seen, receipt)
                            if receipt.notices:
                                data = {**data, "direction_notice": " ".join(receipt.notices)}
                            if link:
                                data = {**data, "direction": link.model_dump()}
                        if offer_repair and receipt.repairable:
                            # No partial answer is visible, and no writer lock is held while
                            # the assistant corrects links. Recheck the same versions at commit.
                            s.rollback()
                            return receipt
                        direction_changed = receipt.changed
                    except (ConflictError, InvalidInputError, NotFoundError) as error:
                        # Keep the reply and the researcher's existing position. A rejected
                        # attachment must never silently change a different question.
                        data = {**data, "direction_notice": "未更新研究问题或判断。" + str(error)}
                if missed_note or skipped_revision:
                    notices = [data.get("direction_notice", "")]
                    if skipped_revision:
                        notices.append("笔记已有修订，本次答复没有重新引用旧版。")
                    if missed_note:
                        notices.append("部分判断缺少可核对的原始依据，已保留在答复中，未另存笔记。")
                    data = {**data, "direction_notice": "".join(filter(None, notices))}
                if (
                    reply_direction
                    or row.payload.get("inquiry_id")
                    or missed_note
                    or skipped_revision
                ):
                    event_json = json.dumps({"kind": kind, "at": utc_now_iso(), "data": data})
                # Derive the presentation from committed work in this generation. Membership
                # of an older activity or reading a frozen result is not a research change.
                payload = row.payload
                discussion_only = (
                    not payload.get("background_delivery")
                    and not direction_changed
                    and not any(reply_findings(data))
                    and payload.get("history_change_generation") != generation
                    and data.get("disposition") in {"answer", "deliver"}
                    and not any(
                        data.get(key)
                        for key in (
                            "sample_coverage",
                            "candidate_groups",
                            "proposals",
                        )
                    )
                )
                data = {**data, "discussion_only": discussion_only}
                event_payload = func.json_set(
                    type_coerce(event_json, Text),
                    "$.data.discussion_only",
                    func.json("true" if discussion_only else "false"),
                )
            else:
                event_payload = type_coerce(event_json, Text)
            if stage_revision and kind in {"progress", "result"}:
                # Link a correction, never edit the old answer. Ambiguous quotations
                # still leave the prose correction intact without guessing its target.
                quote = stage_revision["quote"].strip()
                reason = stage_revision["reason"].strip()
                content = EventRow.payload["data"]
                targets = s.scalars(select(EventRow.id).where(
                    EventRow.task_id == task_id, EventRow.generation == generation,
                    EventRow.payload["kind"].as_string() == "progress",
                    content["disposition"].as_string() == "continue",
                    func.instr(content["text"].as_string(), quote) > 0,
                ).limit(2)).all() if quote and reason else []
                if len(targets) == 1:
                    event_payload = func.json_set(
                        event_payload, "$.data.stage_revision",
                        func.json_object("event_id", targets[0], "reason", reason),
                    )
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
                s.add(
                    ModelResponseRow(
                        event_id=inserted.inserted_primary_key[0], compressed=response_archive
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
            if artifact and artifact.get("result_ref"):
                s.execute(
                    text(
                        "INSERT INTO workspace_task_artifacts (task_id, ref, payload) "
                        "VALUES (:task_id, :ref, :payload) "
                        "ON CONFLICT (task_id, ref) DO UPDATE SET payload = excluded.payload"
                    ),
                    {"task_id": task_id, "ref": artifact["result_ref"], "payload": artifact_json},
                )
                if (
                    (data.get("workspace_changed") and data.get("status") == "ok")
                    or delivered_visualization is not None
                ) and row.payload.get("history_change_generation") != generation:
                    row.payload = {**row.payload, "history_change_generation": generation}
                if (
                    delivered_visualization is not None
                    and artifact.get("research_id") == row.research_id
                ):
                    delivery = row.payload.get("visualization_delivery") or {}
                    items = delivery["items"] if delivery.get("generation") == generation else []
                    location = visualization_delivery_key(delivered_visualization)
                    if all(visualization_delivery_key(item) != location for item in items):
                        row.payload = {
                            **row.payload,
                            "visualization_delivery": {
                                "generation": generation,
                                "items": [*items, delivered_visualization],
                            },
                            "updated_at": utc_now_iso(),
                        }
                if (
                    artifact.get("tool")
                    in {
                        "research.record.save",
                        "workspace.requirement.save",
                        "workspace.requirement.remove",
                    }
                    and artifact.get("status") == "ok"
                ):
                    # Existing task-list refreshes expose findings while the worker
                    # continues, rather than waiting for a terminal status change.
                    row.payload = {**row.payload, "updated_at": utc_now_iso()}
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
            # Carry just the proposed label across tool calls, never reread model transcripts.
            if kind == "model_completed" and not review and (
                title := draft_text((data.get("response") or {}).get("research_title"))
            ):
                row.payload = {
                    **row.payload, "draft_title": {"generation": generation, "text": title},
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
            if status:
                from grammosaic.research.turn_changes import record_turn_changes

                if (
                    row.status == "queued" and status == "running"
                    and row.payload.get("background_from")
                ):
                    from grammosaic.assistant.tasks.code_continuation import collect_ready_siblings

                    collect_ready_siblings(s, row)
                record_turn_changes(s, row)
                if status in {"failed", "interrupted", "stopped"}:
                    retire_unfinished_loan(s, row)
                row.status = status
                row.version += 1
                row.payload = {**row.payload, "updated_at": utc_now_iso()}
                if kind == "result":
                    row.payload = {**row.payload, "result": data, **citation_index}
                    if row.payload.get("interrupted_work") and status == "succeeded":
                        from grammosaic.assistant.tasks.interjections import resolve

                        resolve(self, s, row, data.get("interrupted_work_disposition"))
                if kind == "error":
                    row.payload = {**row.payload, "error": data["message"]}
                from grammosaic.research.delegations import update_from_task

                update_from_task(s, self.service, row, status)
                if draft := row.payload.get("draft_title"):
                    if (
                        kind == "result" and status in {"succeeded", "waiting_for_input"}
                        and draft["generation"] == generation
                    ):
                        accept_draft(s, self.service, row, draft["text"])
                    row.payload = {k: v for k, v in row.payload.items() if k != "draft_title"}
            cursor_error = thread_checkpoint(s, task_id, generation) if thread_checkpoint else None
            committing_at = monotonic()
            s.commit()
            ended_at = monotonic()
            wait = locked_at - waiting_at
            hold = ended_at - locked_at
            meter = _journal_timings.get()
            if meter and meter.key == (task_id, generation):
                meter.add(wait, hold, ended_at - committing_at)
            if cursor_error is not None:
                raise RuntimeError(
                    "已记录助手回执，但未能保存继续研究所需的线程状态。"
                ) from cursor_error
            if max(wait, hold) >= 1:
                logger.warning(
                    "Slow assistant write task=%s generation=%d kind=%s "
                    "wait_seconds=%.3f hold_seconds=%.3f encoded_bytes=%d",
                    task_id,
                    generation,
                    kind,
                    wait,
                    hold,
                    len(event_json)
                    + len(artifact_json or "")
                    + len(compressed or b"")
                    + len(response_archive or b""),
                )
            return True

    def late_audit(self, task_id, generation, kind, data):
        from grammosaic.research.knowledge import access

        if kind not in {"model_completed", "model_failed"}:
            return
        data, response_archive = _split_response_archive(kind, data)
        with self.database.session() as s:
            s.execute(text("BEGIN IMMEDIATE"))
            row = s.get(TaskRow, task_id)
            if row is None:
                return
            if (
                row.payload.get("withdrawn")
                or generation >= row.payload.get("withdrawn_from_generation", generation + 1)
                or access.withdrawn(s, row.research_id, task_id, generation)
            ):
                data = access.late_usage(data)
                if data is None:
                    return
                response_archive = None
            event = EventRow(
                task_id=task_id,
                generation=generation,
                payload={
                    "kind": "late_" + kind,
                    "at": utc_now_iso(),
                    "data": {**data, "discarded": True},
                },
            )
            s.add(event)
            if response_archive is not None:
                s.flush()
                s.add(ModelResponseRow(event_id=event.id, compressed=response_archive))
            s.commit()

    def _confirm_report(self, session, row, cause):
        """A host receipt, never a replay of a tool, model answer or a scientific claim."""
        from grammosaic.assistant.tasks.code_continuation import recovery_reads
        from grammosaic.research.report_delivery import confirmed_handover
        from grammosaic.storage.workspace import TaskThreadRow

        try:
            report_id = confirmed_handover(session, row)
        except (ConflictError, NotFoundError):
            # A withdrawn request cannot confer completion on a replacement.
            return False
        if report_id is None:
            return False
        # Worker recovery precedes turn recovery. A saved report cannot certify
        # either a missing result or a calculation that is still running.
        if any(item.get("requires_confirmation") for item in recovery_reads(session, row)):
            return False
        if delegation := row.payload.get("delegation_id"):
            from grammosaic.research.background_work import pending

            if pending(session, session.get(ResearchRecord, row.research_id), delegation):
                return False
        else:
            from grammosaic.research.background_work import bounded_work, pending_status

            if pending_status(bounded_work(session, row)) or any(
                q.blocking for q in self.service.actions._pending_questions(
                    session, row.payload["owner"], row.research_id, task_id=row.id,
                )
            ):
                return False
        result = TaskResult.model_validate({
            "status": "answered",
            "disposition": "deliver",
            "discussion_only": False,
            "text": "正式报告已发布。助手的回复中断了，可以直接[打开这份报告](published-report)。",
            "inline_links": {"published-report": {"kind": "report", "id": report_id}},
            "delivery": {"status": "complete", "items": [{
                "id": "report:" + report_id,
                "description": "Published research report",
                "state": "fulfilled",
            }]},
        }).model_dump()
        # Do not transfer a cursor with a possibly unanswered tool call to the next turn.
        cursor = session.get(TaskThreadRow, row.id)
        if cursor and cursor.generation == row.generation:
            cursor.consumed = True
        row.status = "succeeded"
        row.version += 1
        row.payload = {**row.payload, "result": result, "error": None, "updated_at": utc_now_iso()}
        self.event(session, row, "publication_confirmed", {"report_id": report_id, "cause": cause})
        self.event(session, row, "result", result)
        return True

    def recover(self, *, task_ids=None):
        from grammosaic.assistant.tasks.code_continuation import can_resume_delivery, recovery_reads
        from grammosaic.assistant.tasks.session import recover_unsent
        from grammosaic.research import background_work
        from grammosaic.research.user_messages import preserve_user_request
        from grammosaic.storage.workspace import TaskThreadRow

        ready = []
        resources = self.resources()
        with self.database.session() as s:
            s.execute(text("BEGIN IMMEDIATE"))
            tasks = select(TaskRow).where(TaskRow.status.in_(["queued", "running", "stopping"]))
            if task_ids is not None:
                tasks = tasks.where(TaskRow.id.in_(task_ids))
            for row in s.scalars(tasks):
                calls = s.execute(
                    select(
                        EventRow.payload["kind"].as_string(),
                        EventRow.payload["data"]["call_id"].as_string(),
                        EventRow.payload["data"]["name"].as_string(),
                        EventRow.payload["data"]["source"].as_string(),
                        EventRow.payload["data"]["codex_thread_id"].as_string(),
                        EventRow.payload["data"]["outcome"].as_string(),
                        EventRow.payload["data"]["review_id"].as_string(),
                        EventRow.payload["data"]["review_step"].as_string(),
                    ).where(
                        EventRow.task_id == row.id, EventRow.generation == row.generation,
                        EventRow.payload["kind"].as_string().in_(
                            ("model_started", "model_completed", "model_failed",
                             "late_model_completed", "late_model_failed")
                        ),
                    ).order_by(EventRow.id)
                )
                starts, ends, unknown = [], [], False
                for kind, call_id, name, source, thread, outcome, review_id, review_step in calls:
                    if kind == "model_started":
                        review = (
                            {"review_id": review_id, "review_step": review_step}
                            if review_id is not None else {}
                        )
                        starts.append((call_id, name, source, thread, review))
                    else:
                        ends.append(call_id)
                        unknown |= outcome == "unknown"
                if not starts and not ends and recover_unsent(s, row, resources):
                    self.event(s, row, "queued", {"message": "原请求尚未发出，服务恢复后已接续。"})
                    ready.append((row.payload["owner"], row.research_id, row.id))
                    continue
                if not starts and not ends and can_resume_delivery(s, row):
                    # A crash may separate claiming the CLI cursor from sending
                    # the first request. Return its lease, retaining the same thread.
                    cursor = s.get(TaskThreadRow, row.id)
                    if cursor and cursor.generation == row.generation:
                        cursor.token = ""
                    if row.status != "queued":
                        row.status = "queued"
                        row.version += 1
                        self.event(s, row, "queued", {"message": "已找回计算结果，等待解读。"})
                    ready.append((row.payload["owner"], row.research_id, row.id))
                    continue
                completed = set(ends)
                for index, (call_id, name, source, thread, review) in enumerate(starts):
                    if (call_id and call_id not in completed) or (
                        not call_id and index >= len(ends)
                    ):
                        unknown = True
                        metrics = {}
                        if source == "surrogate":
                            metrics["codex_usage_incomplete"] = True
                            if thread:
                                metrics["codex_thread_id"] = thread
                        self.event(
                            s,
                            row,
                            "external_call_unknown",
                            {
                                "call_id": call_id,
                                "name": name,
                                "outcome": "unknown",
                                "automatic_replay": False,
                                **review,
                                **({"metrics": metrics} if metrics else {}),
                            },
                        )
                if self._confirm_report(s, row, "restart"):
                    continue
                unresolved = any(r.get("requires_confirmation") for r in recovery_reads(s, row))
                carried = background_work.interrupted_handoff(s, row)
                preserve_user_request(s, row)
                retire_unfinished_loan(s, row)
                row.status = "interrupted"
                row.version += 1
                row.generation += 1
                background_work.handoff(carried, row)
                row.payload = {
                    **row.payload, "user_message_event_id": None, "updated_at": utc_now_iso(),
                }
                notice = "服务中断。已保留完成的工作，未自动重发请求。"
                if unresolved:
                    notice = "服务中断，有计算未能确认完成。点“继续”可核对已有结果，不会自动重算。"
                elif unknown:
                    notice = (
                        "服务中断，请求可能已经送达，但没有收到可确认的答复。"
                        "已有结果已保留。点“继续”会再次请求助手，可能产生重复用量。"
                    )
                live = any(r.payload["status"] in background_work.ACTIVE for r in carried)
                if live:
                    notice = (
                        "已接回后台计算。点“继续”可让助手查看进度，不会重启计算。"
                        + ("另有计算未能确认完成，需要核对已有结果。" if unresolved else "")
                        + ("上次助手请求可能已送达，继续时可能产生重复用量。" if unknown else "")
                    )
                if unresolved or unknown or live:
                    row.payload = {**row.payload, "error": notice}
                from grammosaic.research.delegations import update_from_task

                update_from_task(s, self.service, row, row.status)
                self.event(s, row, "interrupted", {"message": notice})
            s.commit()
        return ready
