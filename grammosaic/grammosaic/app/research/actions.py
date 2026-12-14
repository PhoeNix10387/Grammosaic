"""Owned research actions composed with the existing task and numerical queue stores."""

import hashlib
import json
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import func, select, text

from grammosaic.app.relationships.contracts import (
    AuthorizeRun,
    PlanOut,
    StartRelationshipAnalysis,
    StopJob,
)
from grammosaic.app.research import action_contracts as c
from grammosaic.app.research.user_messages import (
    UserMessage,
    read_user_message,
)
from grammosaic.app.storage import (
    EventRow,
    PreparationRow,
    ProposalRecord,
    ReceiptRecord,
    RelationshipJobRow,
    ResearchActionRow,
    ResearchRecord,
    TaskRow,
)
from grammosaic.assistant.tasks.store import ACTIVE
from grammosaic.errors import ConflictError, NotFoundError, StaleVersionError
from grammosaic.research.choices import (
    ResolveProposal,
    proposal_applicable,
    resolve_proposal,
    validate_references,
)
from grammosaic.research.materials import same_plan_inputs
from grammosaic.research.objects import WorkspacePlan
from grammosaic.research.workspace import now


class ResearchActionService:
    def __init__(self, research, relationships, runtime):
        self.research, self.database = research, research.database
        self.relationships, self.tasks = relationships, runtime.store
        self.runtime = runtime

    def _load(self, session, owner, research_id, identity, kind):
        self.research.owned(session, owner, research_id)
        row = session.get(ResearchActionRow, identity)
        if row is None or row.research_id != research_id or row.kind != kind:
            raise NotFoundError
        return row

    def _origin(self, session, owner, research_id, context, *, recovering_question=False):
        research = self.research.owned(session, owner, research_id)
        task = self.tasks.owned(session, owner, research_id, context.task_id)
        if (
            task.kind != "assistant"
            or task.generation != context.generation
            or task.status
            not in (
                {"queued", "running", "waiting_for_input", "succeeded"}
                | ({"failed", "interrupted"} if recovering_question else set())
            )
        ):
            raise StaleVersionError("原助手任务已停止、失败或进入其他执行代次。")
        from grammosaic.assistant.tasks.turn_changes import record_turn_changes

        record_turn_changes(session, task)
        frozen = task.payload["input"]
        origin = c.ActionOrigin(
            **context.model_dump(),
            research_version=frozen["version"],
            resources=task.payload["resources"],
            view=frozen["view"],
        )
        return research, task, origin

    @staticmethod
    def _record(session, kind, value):
        data = value.model_dump(mode="json")
        if kind == "choice" and value.outcome == "free_text":
            # A task can answer several questions with identical text across attempts.
            task = session.get(TaskRow, value.continuation_task_id)
            event = session.get(EventRow, task.payload["user_message_event_id"])
            event.payload = {**event.payload, "answered_question_id": value.question_id}
        session.add(
            ResearchActionRow(
                id=value.id,
                research_id=value.research_id,
                kind=kind,
                payload=data,
                consumed_by=None,
            )
        )
        return data

    def _write(self, owner, research_id, action, command, function, *, prepare=None):
        digest = hashlib.sha256(
            json.dumps(
                ["research-actions-v1", research_id, action, command.model_dump(mode="json")],
                sort_keys=True,
                allow_nan=False,
            ).encode()
        ).hexdigest()
        if prepare is not None:
            # Freeze scientific references before the write transaction; retries keep
            # their original receipt even if the referenced object has since changed.
            with self.database.session() as session:
                self.research.owned(session, owner, research_id)
                previous = session.get(ReceiptRecord, (owner, command.operation_id))
                if previous:
                    if previous.request_hash != digest:
                        raise ConflictError("操作 ID 已用于不同请求。")
                    return previous.result
            prepare()
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            self.research.owned(session, owner, research_id)
            previous = session.get(ReceiptRecord, (owner, command.operation_id))
            if previous:
                if previous.request_hash != digest:
                    raise ConflictError("操作 ID 已用于不同请求。")
                return previous.result
            value, job = function(session)
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=command.operation_id,
                    request_hash=digest,
                    result=value,
                )
            )
            session.commit()
        if job is not None:
            if "plan_id" in job:
                self.relationships.dispatch(job)
            else:
                self.relationships.preparations.dispatch(job)
        if value.get("continuation_task_id"):
            self.runtime.cancel(value["origin"]["task_id"])
            self.runtime.submit(
                owner,
                research_id,
                self.tasks.get(owner, research_id, value["continuation_task_id"]),
            )
        return value

    def read(self, owner, research_id, identity, kind):
        with self.database.session() as session:
            return self._load(session, owner, research_id, identity, kind).payload

    def design_defaults(self, owner, research_id):
        from grammosaic.app.relationships.defaults import design_defaults

        with self.database.session() as session:
            self.research.owned(session, owner, research_id)
        return design_defaults().model_dump(mode="json")

    def user_request(self, owner, research_id, context: c.ActionContext) -> UserMessage:
        """Internal host read of actual user text; this does not recognize or authorize a run."""
        with self.database.session() as session:
            _, task, _ = self._origin(session, owner, research_id, context)
            return read_user_message(session, task)

    def _requested_start_target(self, session, owner, research_id, context):
        identity = f"requested-analysis-{context.user_message_event_id}"
        previous = session.get(ResearchActionRow, identity)
        if previous is not None:
            if previous.research_id != research_id:
                raise NotFoundError
            raise ConflictError(f"此用户消息已开始分析，请读取原动作回执：{identity}。")
        research, task, origin = self._origin(
            session,
            owner,
            research_id,
            c.ActionContext(task_id=context.task_id, generation=context.generation),
        )
        message = read_user_message(session, task, event_id=context.user_message_event_id)
        if context.input_job_id is not None:
            reference = next(
                (
                    ref
                    for ref in message.references
                    if ref.kind == "input"
                    and (ref.request.input_job_id, ref.request.input_id)
                    == (context.input_job_id, context.input_id)
                ),
                None,
            )
            if reference is None:
                raise ConflictError("原用户消息未附带此冻结输入。")
            job = self.relationships._job(session, owner, research_id, context.input_job_id, "input")
            if (
                job.generation != reference.value.job.generation
                or job.status != "ready"
                or job.payload["input_id"] != context.input_id
            ):
                raise StaleVersionError("所附冻结输入的代次、状态或内容身份已改变。")
            return research, task, origin, message, None, reference.value.plan
        key = (context.workspace_plan_id, context.workspace_plan_version)
        references = [
            ref
            for ref in message.references
            if ref.kind == "plan" and (ref.value.id, ref.value.version) == key
        ]
        saved = task.payload.get("saved_plans", {}).get(context.workspace_plan_id)
        if (
            saved
            and saved["generation"] == context.generation
            and (saved["value"]["id"], saved["value"]["version"]) == key
        ):
            original = saved["value"]
        elif references:
            original = references[0].value.model_dump(mode="json")
        else:
            original = next(
                (
                    p
                    for p in task.payload["input"]["plans"]
                    if (p["id"], p["version"]) == key
                ),
                None,
            )
        current = next(
            (p for p in research.payload["plans"] if p["id"] == context.workspace_plan_id),
            None,
        )
        if (
            original is None
            or current is None
            or not same_plan_inputs(current, original)
            or original["analysis_plan_id"] != current["analysis_plan_id"]
            or (
                original["preparation_job_id"] is not None
                and original["preparation_job_id"] != current["preparation_job_id"]
            )
        ):
            raise StaleVersionError("原消息方案的科学选择或执行绑定已改变。")
        frozen_analysis = None
        if current["analysis_plan_id"]:
            frozen_analysis = next(
                (ref.analysis_plan for ref in references if ref.analysis_plan), None
            )
            if frozen_analysis is None:
                binding = task.payload.get("plan_bindings", {}).get(current["id"])
                frozen_analysis = PlanOut.model_validate(binding) if binding else None
            if frozen_analysis is None or frozen_analysis.id != current["analysis_plan_id"]:
                raise ConflictError("原消息没有关联分析的实际保存修订。")
        return research, task, origin, message, current, frozen_analysis

    def start_requested(self, owner, research_id, command: c.StartRequestedAnalysis):
        """Trusted semantic host only; ordinary tools cannot issue this command."""
        from grammosaic.app.research.initial_analysis import begin as prepare_analysis
        from grammosaic.app.research.initial_analysis import read_prepared_start, start_prepared
        from grammosaic.research.delegations import begin
        from grammosaic.research.objects import to_execution_design

        prepared_start = prepared_input = frozen = None
        input_identity = None
        with self.database.session() as session:
            self.research.owned(session, owner, research_id)
            new_start = session.get(ReceiptRecord, (owner, command.operation_id)) is None
            if new_start:
                _, _, _, _, _, frozen = self._requested_start_target(
                    session, owner, research_id, command.context
                )
                if command.context.input_job_id is not None:
                    input_identity = (command.context.input_job_id, command.context.input_id)
                elif frozen is not None:
                    ready = self.relationships.ready_run_input(
                        session, research_id, frozen.id, frozen.revision
                    )
                    if ready:
                        input_identity = (ready.id, ready.payload["input_id"])
        if input_identity:
            prepared_input = self.relationships.read_run_input(owner, research_id, *input_identity)
        elif new_start and frozen is None:
            prepared_start = read_prepared_start(self, owner, research_id, command)

        def write(session):
            research, task, origin, message, current, frozen = self._requested_start_target(
                session, owner, research_id, command.context
            )
            if frozen is None:
                original = WorkspacePlan.model_validate(current)
                to_execution_design(original.definition, original.scope)
                if prepared_start is not None:
                    return start_prepared(
                        self, session, research, task, origin, message, command, original,
                        prepared_start,
                    )
                return prepare_analysis(
                    self, session, research, task, origin, message, command, original
                )

            self._finish_source(session, task)
            note = f"用户请求开始分析（原消息 {message.event_id}）"
            if prepared_input is not None:
                if any(
                    prepared_input.plan[key] != getattr(frozen, key).model_dump(mode="json")
                    for key in ("preparation", "specification")
                ):
                    raise ConflictError("所选冻结输入与原消息中的执行规格不同。")
                job, _ = self.relationships.enqueue_in_session(
                    session,
                    owner,
                    research_id,
                    frozen.id,
                    AuthorizeRun(
                        operation_id=self._domain_operation(command),
                        input_job_id=prepared_input.job_id,
                        input_id=prepared_input.input_id,
                        expected_revision=frozen.revision,
                        authorized=True,
                        authorization_note=note,
                    ),
                    kind="run",
                    prepared_input=prepared_input,
                )
                plan = prepared_input.plan
                row = session.get(RelationshipJobRow, job["id"])
                row.binding = {**row.binding, "user_message_event_id": message.event_id}
            else:
                _, current_compiled = self.relationships._plan(
                    session, owner, research_id, frozen.id
                )
                target = frozen.model_dump(mode="json")
                if any(
                    current_compiled.payload[key] != target[key]
                    for key in ("preparation", "specification")
                ):
                    raise ConflictError("原消息中的执行规格已变化。")
                started, _ = self.relationships.start_in_session(
                    session,
                    owner,
                    research_id,
                    StartRelationshipAnalysis(
                        operation_id=self._domain_operation(command),
                        plan_id=frozen.id,
                        preparation=frozen.preparation,
                        specification=frozen.specification,
                    ),
                    authorization_note=note,
                    user_message_event_id=message.event_id,
                )
                plan, job = started["plan"], started["job"]
                row = session.get(RelationshipJobRow, job["id"])
            begin(
                session,
                research,
                current,
                row,
                job["kind"],
                source=task,
                message=message,
                deliverable="analysis_result",
            )
            receipt = c.ActionReceipt(
                id=f"requested-analysis-{message.event_id}",
                research_id=research_id,
                action="start",
                origin=origin,
                user_message_event_id=message.event_id,
                plan=plan,
                job=job,
                continuation_task_id=None,
                created_at=now(),
            )
            return self._record(session, "receipt", receipt), job

        return self._write(owner, research_id, "start", command, write)

    def _question_origin(self, session, owner, research_id, question):
        """Keep the question's origin, but reply through its current live research turn."""
        origin_task = self.tasks.owned(session, owner, research_id, question.origin.task_id)
        delegation_id = origin_task.payload.get("delegation_id")
        if delegation_id:
            from grammosaic.research.delegations import find

            research = self.research.owned(session, owner, research_id)
            delegation = find(research, delegation_id)
            if delegation["status"] in {"stopped", "completed"}:
                raise StaleVersionError("原研究委托已停止或完成。")
            current = self.tasks.owned(session, owner, research_id, delegation["task_id"])
            if current.payload.get("delegation_id") != delegation_id:
                raise ConflictError("问题不属于当前研究委托。")
            return self._origin(
                session,
                owner,
                research_id,
                c.ActionContext(
                    task_id=current.id,
                    generation=current.generation,
                ),
                recovering_question=True,
            )
        # Explicit action/background continuations replace a turn even without a
        # persistent research mandate. Ordinary parent-linked discussions do not.
        current = origin_task
        seen = set()
        while True:
            if current.id in seen:
                raise ValueError("Research conversation continuation cycle")
            seen.add(current.id)
            successors = list(
                session.scalars(
                    select(TaskRow).where(
                        TaskRow.research_id == research_id,
                        TaskRow.payload["parent_id"].as_string() == current.id,
                        func.coalesce(TaskRow.payload["withdrawn"].as_boolean(), False).is_(False),
                        TaskRow.payload["session_context"]["continuation_from"]["reason"]
                        .as_string()
                        .in_({"research_action", "background_work", "background_delivery"}),
                    )
                )
            )
            if not successors:
                break
            if len(successors) != 1:
                raise ValueError("Research conversation has competing authoritative continuations")
            current = successors[0]
        return self._origin(
            session,
            owner,
            research_id,
            c.ActionContext(task_id=current.id, generation=current.generation),
            recovering_question=True,
        )

    def _pending_questions(self, session, owner, research_id, *, task_id=None):
        rows = list(
            session.scalars(
                select(ResearchActionRow).where(
                    ResearchActionRow.research_id == research_id,
                    ResearchActionRow.kind.in_(("question", "choice")),
                )
            )
        )
        answered = {row.payload["question_id"] for row in rows if row.kind == "choice"}
        questions = []
        for row in rows:
            if row.kind != "question" or row.consumed_by or row.id in answered:
                continue
            question = c.QuestionOut.model_validate(row.payload)
            try:
                _, current, _ = self._question_origin(session, owner, research_id, question)
            except (ConflictError, NotFoundError):
                continue
            if task_id is not None and current.id != task_id:
                continue
            questions.append(question)
        return sorted(questions, key=lambda question: (question.created_at, question.id))

    def pending_questions(self, owner, research_id, *, task_id=None):
        """Read actual unanswered questions, optionally for one current research turn."""
        with self.database.session() as session:
            self.research.owned(session, owner, research_id)
            return self._pending_questions(session, owner, research_id, task_id=task_id)

    def record_conversation_reply(self, session, research, task, question, text):
        """Bind an actual ordinary reply to its sole blocking question, not validate its answer."""
        message = read_user_message(session, task)
        if message.text != text:
            raise ConflictError("问题回复与当前真实用户消息不一致。")
        row = self._load(session, research.owner_id, research.id, question.id, "question")
        if row.consumed_by:
            raise ConflictError("该问题已经保存回复。")
        choice = c.ChoiceOut(
            id=str(uuid4()),
            research_id=research.id,
            question_id=question.id,
            origin=question.origin,
            outcome="free_text",
            option_id=None,
            text=text,
            selected=None,
            references=message.references,
            created_at=now(),
            continuation_task_id=task.id,
        )
        row.consumed_by = choice.id
        return self._record(session, "choice", choice)

    def state(self, owner, research_id, context):
        """Read original and linked records even when no longer actionable."""
        names = {
            "question": "questions",
            "choice": "choices",
            "receipt": "receipts",
        }
        with self.database.session() as session:
            self.tasks.owned(session, owner, research_id, context.task_id)
            values = {name: [] for name in names.values()}
            rows = {
                row.id: row
                for row in session.scalars(
                    select(ResearchActionRow).where(
                        ResearchActionRow.research_id == research_id,
                        ResearchActionRow.kind.in_(names),
                    )
                )
            }
            pending = []
            for row in rows.values():
                p = row.payload
                if row.kind == "question" and not row.consumed_by:
                    try:
                        _, current, _ = self._question_origin(
                            session, owner, research_id, c.QuestionOut.model_validate(p)
                        )
                    except (ConflictError, NotFoundError):
                        pass
                    else:
                        if current.id == context.task_id:
                            pending.append(row.id)
                if (
                    p["origin"]["task_id"] == context.task_id
                    and p["origin"]["generation"] == context.generation
                    or p.get("continuation_task_id") == context.task_id
                ):
                    pending.append(row.id)
            seen = set()
            while pending:
                identity = pending.pop(0)
                if identity in seen or identity not in rows:
                    continue
                seen.add(identity)
                row = rows[identity]
                p = row.payload
                values[names[row.kind]].append(p)
                pending.extend(p[key] for key in ("question_id", "choice_id") if p.get(key))
                options = p.get("options", []) + ([p["selected"]] if p.get("selected") else [])
                pending.extend(
                    option["target"]["proposal_id"]
                    for option in options
                    if option["target"].get("proposal_id")
                )
            try:
                self._origin(session, owner, research_id, context)
                applicable = True
            except ConflictError:
                applicable = False
            preparations = [
                row.payload
                for row in session.scalars(
                    select(PreparationRow)
                    .where(
                        PreparationRow.research_id == research_id,
                        PreparationRow.owner_id == owner,
                    )
                    .order_by(PreparationRow.payload["created_at"].as_string().desc())
                )
            ]
            # Status conversations can navigate from a preparation to the actual
            # start receipt even when they are not continuations of that task.
            preparation_ids = {preparation["id"] for preparation in preparations}
            values["receipts"].extend(
                row.payload
                for row in rows.values()
                if row.id not in seen
                and row.kind == "receipt"
                and row.payload.get("action") == "start"
                and (row.payload.get("preparation") or {}).get("id") in preparation_ids
            )
            return c.ActionState(
                **values, applicable=applicable, preparations=preparations
            ).model_dump(mode="json")

    def assistant_operations(self, owner, research_id, context, *, observed_jobs=()):
        """Load the live operations and task links supplied in the assistant frame."""
        with self.database.session() as session:
            task = self.tasks.owned(session, owner, research_id, context.task_id)
            preparation = PreparationRow.payload
            action = ResearchActionRow.payload
            linked_task = (
                (action["origin"]["task_id"].as_string() == context.task_id)
                & (action["origin"]["generation"].as_integer() == context.generation)
            ) | (action["continuation_task_id"].as_string() == context.task_id)
            preparation_link = action["preparation"]["id"].as_string()
            owned_preparations = select(PreparationRow.id).where(
                PreparationRow.research_id == research_id,
                PreparationRow.owner_id == owner,
            )
            live_preparations = owned_preparations.where(
                PreparationRow.status.in_(("queued", "running"))
                | (
                    (PreparationRow.status == "ready")
                    & preparation["analysis_requested"].as_boolean().is_(True)
                    & preparation["analysis_stopped"].as_boolean().is_not(True)
                    & preparation["analysis_input_job_id"].as_string().is_(None)
                    & preparation["analysis_error"].as_string().is_(None)
                ),
            )
            linked_preparation = preparation_link.in_(live_preparations)
            if observed_jobs:
                linked_preparation |= (
                    action["job"]["id"].as_string().in_(observed_jobs)
                    & preparation_link.in_(owned_preparations)
                )
            rows = list(session.scalars(
                select(ResearchActionRow).where(
                    ResearchActionRow.research_id == research_id,
                    ResearchActionRow.kind.in_(("choice", "receipt")),
                    linked_task
                    | (
                        (ResearchActionRow.kind == "receipt")
                        & (action["action"].as_string() == "start")
                        & linked_preparation
                    ),
                )
            ))
            receipts = [row.payload for row in rows if row.kind == "receipt"]
            linked_preparations = {
                receipt["preparation"]["id"] for receipt in receipts if receipt.get("preparation")
            }
            preparations = list(session.scalars(
                select(PreparationRow.payload)
                .where(
                    PreparationRow.research_id == research_id,
                    PreparationRow.owner_id == owner,
                    PreparationRow.id.in_(live_preparations)
                    | PreparationRow.id.in_(linked_preparations),
                )
                .order_by(preparation["created_at"].as_string().desc())
            ))
            return {
                "plans_saved_this_generation": [
                    {"id": saved["value"]["id"], "version": saved["value"]["version"]}
                    for saved in task.payload.get("saved_plans", {}).values()
                    if saved["generation"] == context.generation
                ],
                "choices": [row.payload for row in rows if row.kind == "choice"],
                "receipts": receipts,
                "preparations": preparations,
            }

    def _plan_target(self, session, owner, research_id, plan_id, revision):
        research, plan = self.relationships._plan(session, owner, research_id, plan_id)
        if plan.revision != revision:
            raise ConflictError("目标规格或选择版本已变化。")
        return research, plan

    def _workspace_target(self, session, owner, research_id, target):
        record = self.research.owned(session, owner, research_id)
        plan = self.research.plan_from_record(record, target.workspace_plan_id)
        if plan["version"] != target.workspace_plan_version:
            raise ConflictError("所选方案已修改，请读取当前内容。")
        return plan

    def publish(self, owner, research_id, command):
        def write(session):
            research, task, origin = self._origin(session, owner, research_id, command.context)
            available = {
                "material": {item["id"] for item in research.payload["materials"]},
                "plan": {item["id"] for item in research.payload["plans"]},
                "trial": {research.payload["trial"]["id"]}
                if research.payload.get("trial")
                else set(),
            }
            if any(target.id not in available[target.kind] for target in command.targets):
                raise ConflictError("问题所影响的对象不属于当前研究。")
            refs = [
                *command.evidence_refs,
                *(command.visual.evidence_refs if command.visual else []),
            ]
            for option in command.options:
                refs += option.evidence_refs
                if option.action == "adopt_proposal":
                    self._proposal_target(session, research_id, option.target.proposal_id)
                elif option.action == "execute":
                    self._workspace_target(session, owner, research_id, option.target)
            validate_references(session, task.research_id, refs, service=self.research, owner=owner)
            result = c.QuestionOut(
                id=str(uuid4()),
                research_id=research_id,
                origin=origin,
                created_at=now(),
                **command.model_dump(exclude={"operation_id", "context"}),
            )
            return self._record(session, "question", result), None

        return self._write(owner, research_id, "publish", command, write)

    def _proposal_target(self, session, research_id, identity):
        row = session.get(ProposalRecord, identity)
        if row is None or row.research_id != research_id:
            raise NotFoundError
        record = session.get(ResearchRecord, research_id)
        if row.payload["status"] != "pending" or not proposal_applicable(row.payload, record):
            raise ConflictError("建议已处理或依据的选择已改变，请读取当前研究。")
        return row

    def _finish_source(self, session, source):
        from grammosaic.assistant.tasks.session import preserve_user_request

        preserve_user_request(session, source)
        if source.status in ACTIVE:
            source.status = "stopped"
            source.generation += 1
            source.version += 1
            source.payload = {**source.payload, "updated_at": now()}
            self.tasks.event(session, source, "stopped", {"reason": "research_action"})
            session.flush()

    def _continue(
        self,
        session,
        research,
        source,
        owner,
        message,
        *,
        resources,
        user_message_operation_id=None,
        user_reply=False,
        discussion_references=None,
        workspace_plan=None,
        delegation=None,
        continuation_reason=None,
    ):
        from grammosaic.research.delegations import find, put

        self.tasks.usage.admit(research.id, session)
        if continuation_reason != "interpretation_review" and delegation is None and source and source.payload.get("delegation_id"):
            delegation = find(research, source.payload["delegation_id"])
        if delegation is not None and delegation["status"] in {"completed", "stopped"}:
            raise ConflictError("原委托已结束，不能接续旧交付。")
        predecessor = (
            {"task_id": source.id, "generation": source.generation} if source else None
        )
        background_from = predecessor if continuation_reason == "background_work" else None
        resumed = source.payload.get("resumed_after") if source else None
        if source is not None:
            # Supersede the old turn atomically, including within a persistent
            # delegation. Cancelling its provider after commit must not let the
            # old generation publish a failure or another tool result.
            self._finish_source(session, source)
        references = (
            discussion_references
            if discussion_references is not None
            else deepcopy(source.payload.get("references", []))
            if source
            else []
        )
        if workspace_plan is not None:
            from grammosaic.app.research.discussion_contracts import PlanSnapshot

            scientific = (
                self.relationships.plan(owner, research.id, workspace_plan["analysis_plan_id"])
                if workspace_plan.get("analysis_plan_id")
                else None
            )
            plan_reference = PlanSnapshot(
                request={"kind": "plan", "plan_id": workspace_plan["id"]},
                value=workspace_plan,
                analysis_plan=scientific,
            ).model_dump(mode="json")
            references = [
                plan_reference,
                *[
                    reference
                    for reference in references
                    if not (
                        reference.get("kind") == "plan"
                        and reference.get("value", {}).get("id") == workspace_plan["id"]
                    )
                ],
            ]
        from grammosaic.assistant.tasks.session import initialize_turn, new_turn
        from grammosaic.research.discussion import question_at_send

        inquiry_id = question_at_send(session, research.id, None, source)
        row = new_turn(
            session,
            research,
            owner=owner,
            question=message,
            resources=resources,
            parent_id=source.id if source else None,
            origin="user"
            if user_message_operation_id is not None or user_reply
            else "host_continuation",
            references=references,
            request=(
                {"requested_output": "report", "origin": "host_continuation", "kind": "assistant"}
                if background_from and not (user_message_operation_id or user_reply)
                and (source.payload.get("request") or {}).get("requested_output") == "report"
                else None
            ),
            extra={
                **({"inquiry_id": inquiry_id} if inquiry_id else {}),
                **({"background_from": background_from} if background_from else {}),
                **({"resumed_from": resumed} if resumed and background_from else {}),
                "delegated_request": source.payload.get("delegated_request")
                if source is not None
                else None,
                "delegation_id": delegation["id"] if delegation else None,
                "background_delivery": (
                    bool(source and source.payload.get("background_delivery"))
                    if continuation_reason == "background_work"
                    else delegation is not None
                    and user_message_operation_id is None
                    and not user_reply
                    and (delegation["deliverable"] != "research" or source is not None)
                ),
            },
        )
        identity = row.id
        if delegation is not None:
            if delegation["deliverable"] == "preparation_overview":
                prep = session.get(PreparationRow, delegation["preparation_job_id"])
                row.payload = {
                    **row.payload,
                    "preparation_overview": {
                        "preparation_job_id": prep.id,
                        "expected_generation": prep.generation,
                        "source_preparation_id": prep.payload["source_preparation_id"],
                        "preparation_id": prep.payload["preparation_id"],
                    },
                }
                prep.payload = {**prep.payload, "overview_task_id": row.id, "overview_error": None}
            put(
                research,
                {**delegation, "status": "delivering", "task_id": identity, "waiting": None},
            )
        initialize_turn(
            session,
            research,
            row,
            source="user_request" if user_message_operation_id is not None else "host_continuation",
            message=message,
            operation_id=user_message_operation_id,
            new_references=discussion_references is not None or workspace_plan is not None,
            continuation_from={
                **(predecessor or {"task_id": None}),
                "reason": continuation_reason
                or ("background_delivery" if delegation else "research_action"),
            },
        )
        return identity

    def reply_user(self, owner, research_id, command):
        """HTTP user input only. Do not register this method as a model tool."""
        frozen_references = None
        resources = None
        measurement_readings = {}

        def prepare():
            nonlocal frozen_references, resources, measurement_readings
            from grammosaic.app.research.discussions import freeze_reference

            measurements = []
            if command.outcome == "select":
                with self.database.session() as session:
                    question = self._load(
                        session, owner, research_id, command.question_id, "question"
                    )
                    q = c.QuestionOut.model_validate(question.payload)
                    self._question_origin(session, owner, research_id, q)
                    selected = next((o for o in q.options if o.id == command.option_id), None)
                    if selected and selected.action == "adopt_proposal":
                        proposal = self._proposal_target(
                            session, research_id, selected.target.proposal_id
                        )
                        measurements = proposal.payload.get("measurements", [])
            if measurements:
                from grammosaic.research.measurement_interpretations import prepare_readings

                measurement_readings = prepare_readings(
                    self.research, owner, research_id, measurements
                )
            if command.references is not None:
                frozen_references = [
                    freeze_reference(self.research, owner, research_id, reference)
                    for reference in command.references
                ]
            resources = self.tasks.resources()

        def write(session):
            question = self._load(session, owner, research_id, command.question_id, "question")
            if question.consumed_by:
                raise ConflictError("该问题已经保存回复，请读取原回执。")
            q = c.QuestionOut.model_validate(question.payload)
            research, task, origin = self._question_origin(session, owner, research_id, q)
            selected = None
            if command.outcome == "select":
                selected = next((o for o in q.options if o.id == command.option_id), None)
                if selected is None:
                    raise ConflictError("选项不属于原问题。")
            identity = str(uuid4())
            continuation = None
            if selected and selected.action == "adopt_proposal":
                proposal = self._proposal_target(session, research_id, selected.target.proposal_id)
                self._finish_source(session, task)
                resolve_proposal(
                    self.research,
                    session,
                    owner,
                    research,
                    proposal,
                    ResolveProposal(operation_id=command.operation_id, outcome="adopt"),
                    readings=measurement_readings,
                )
            if command.outcome == "free_text" or selected and selected.action != "defer":
                if selected and selected.action == "execute":
                    selected_plan = self._workspace_target(
                        session, owner, research_id, selected.target
                    )
                    continuation = self._continue(
                        session,
                        research,
                        task,
                        owner,
                        selected.label + ("\n" + command.text if command.text else ""),
                        resources=resources,
                        workspace_plan=selected_plan,
                        discussion_references=frozen_references,
                        user_reply=True,
                        user_message_operation_id=command.operation_id,
                    )
                else:
                    message = (
                        command.text
                        if command.outcome == "free_text"
                        else (
                            f"研究者选择：{selected.label}。{command.text}\n选择回执：{identity}。"
                            "请读取 research actions 的原回执和目标。"
                        )
                    )
                    if selected and selected.action == "adopt_proposal":
                        message += (
                            "\n所选建议已采用到当前研究；请读取实际方案和背包继续，"
                            "尚未准备资料或授权拟合。"
                        )
                    continuation = self._continue(
                        session,
                        research,
                        task,
                        owner,
                        message,
                        resources=resources,
                        user_reply=True,
                        user_message_operation_id=(
                            command.operation_id if command.outcome == "free_text" else None
                        ),
                        discussion_references=frozen_references,
                    )
            elif command.text.strip():
                continuation = self._continue(
                    session,
                    research,
                    task,
                    owner,
                    command.text,
                    resources=resources,
                    discussion_references=frozen_references,
                    user_reply=True,
                    user_message_operation_id=command.operation_id,
                )
            elif task.status == "waiting_for_input":
                continuation = self._continue(
                    session,
                    research,
                    task,
                    owner,
                    "The researcher "
                    + ("deferred" if command.outcome == "defer" or selected else "declined")
                    + " this question and supplied no answer. Continue only independent work "
                    "within the original research request. The dependent work remains unresolved; "
                    "do not infer or supply the missing expert judgment."
                    + ("\n" + command.text if command.text else ""),
                    resources=resources,
                    discussion_references=frozen_references,
                    user_reply=True,
                )
            value = c.ChoiceOut(
                id=identity,
                research_id=research_id,
                origin=origin,
                selected=selected,
                references=(
                    frozen_references
                    if frozen_references is not None
                    else task.payload.get("references", [])
                ),
                created_at=now(),
                continuation_task_id=continuation,
                **command.model_dump(exclude={"operation_id", "references"}),
            )
            question.consumed_by = identity
            return self._record(session, "choice", value), None

        return self._write(owner, research_id, "reply", command, write, prepare=prepare)

    @staticmethod
    def _domain_operation(command):
        return "action-domain-" + hashlib.sha256(command.operation_id.encode()).hexdigest()

    def job(self, owner, research_id, identity):
        with self.database.session() as session:
            self.research.owned(session, owner, research_id)
            preparation = session.get(PreparationRow, identity)
            if preparation is not None:
                return self.relationships.preparations._owned(
                    session, owner, research_id, identity
                ).payload
        return self.relationships.job(owner, research_id, identity)

    def stop(self, owner, research_id, command):
        def write(session):
            self._origin(session, owner, research_id, command.context)
            service = (
                self.relationships.preparations
                if session.get(PreparationRow, command.job_id) is not None
                else self.relationships
            )
            value = service.stop_in_session(
                session,
                owner,
                research_id,
                command.job_id,
                StopJob(
                    operation_id=self._domain_operation(command),
                    expected_generation=command.expected_generation,
                ),
            )
            return value, None

        return self._write(owner, research_id, "stop", command, write)
