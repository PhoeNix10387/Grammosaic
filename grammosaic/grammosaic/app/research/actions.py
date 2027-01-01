"""Owned research actions composed with the existing task and numerical queue stores."""

import hashlib
import json
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import func, select, text

from grammosaic.app.research import action_contracts as c
from grammosaic.errors import ConflictError, NotFoundError, StaleVersionError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.choices import (
    ResolveProposal,
    proposal_applicable,
    resolve_proposal,
    validate_references,
)
from grammosaic.research.task_admission import ACTIVE_TASK_STATES
from grammosaic.research.user_messages import (
    UserMessage,
    read_user_message,
)
from grammosaic.storage.workspace import (
    EventRow,
    ProposalRecord,
    ReceiptRecord,
    ResearchActionRow,
    ResearchRecord,
    TaskRow,
)


class ResearchActionService:
    def __init__(self, research, runtime):
        self.research, self.database = research, research.database
        self.tasks = runtime.store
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
        from grammosaic.research.turn_changes import record_turn_changes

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
            value = function(session)
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=command.operation_id,
                    request_hash=digest,
                    result=value,
                )
            )
            session.commit()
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

    def user_request(self, owner, research_id, context: c.ActionContext) -> UserMessage:
        """Internal host read of actual user text; this does not recognize or authorize a run."""
        with self.database.session() as session:
            _, task, _ = self._origin(session, owner, research_id, context)
            return read_user_message(session, task)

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
            created_at=utc_now_iso(),
            continuation_task_id=task.id,
        )
        row.consumed_by = choice.id
        return self._record(session, "choice", choice)

    def state(self, owner, research_id, context):
        """Read original and linked records even when no longer actionable."""
        names = {
            "question": "questions",
            "choice": "choices",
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
            return c.ActionState(**values, applicable=applicable).model_dump(mode="json")

    def assistant_operations(self, owner, research_id, context):
        """Load the live operations and task links supplied in the assistant frame."""
        with self.database.session() as session:
            self.tasks.owned(session, owner, research_id, context.task_id)
            action = ResearchActionRow.payload
            linked_task = (
                (action["origin"]["task_id"].as_string() == context.task_id)
                & (action["origin"]["generation"].as_integer() == context.generation)
            ) | (action["continuation_task_id"].as_string() == context.task_id)
            return {
                "choices": list(
                    session.scalars(
                        select(ResearchActionRow.payload).where(
                            ResearchActionRow.research_id == research_id,
                            ResearchActionRow.kind == "choice",
                            linked_task,
                        )
                    )
                )
            }
    def publish(self, owner, research_id, command):
        def write(session):
            research, task, origin = self._origin(session, owner, research_id, command.context)
            available = {
                "material": {item["id"] for item in research.payload["materials"]},
                "analysis": {item["id"] for item in research.payload["analyses"]},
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
            validate_references(session, task.research_id, refs, service=self.research, owner=owner)
            result = c.QuestionOut(
                id=str(uuid4()),
                research_id=research_id,
                origin=origin,
                created_at=utc_now_iso(),
                **command.model_dump(exclude={"operation_id", "context"}),
            )
            return self._record(session, "question", result)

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
        from grammosaic.research.user_messages import preserve_user_request

        preserve_user_request(session, source)
        if source.status in ACTIVE_TASK_STATES:
            source.status = "stopped"
            source.generation += 1
            source.version += 1
            source.payload = {**source.payload, "updated_at": utc_now_iso()}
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
        delegation=None,
        continuation_reason=None,
    ):
        from grammosaic.assistant.tasks.surrogate_threads import (
            reserve_reply_thread,
            waiting_thread,
        )
        from grammosaic.research.delegations import find, put

        if delegation is None and source and source.payload.get("delegation_id"):
            delegation = find(research, source.payload["delegation_id"])
        if delegation is not None and delegation["status"] in {"completed", "stopped"}:
            raise ConflictError("原委托已结束，不能接续旧交付。")
        predecessor = (
            {"task_id": source.id, "generation": source.generation} if source else None
        )
        background_from = predecessor if continuation_reason == "background_work" else None
        resumed = source.payload.get("resumed_after") if source else None
        cursor = (
            waiting_thread(session, source, owner)
            if source and user_reply and user_message_operation_id is not None else None
        )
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
                if background_from
                and not (user_message_operation_id or user_reply)
                and (source.payload.get("request") or {}).get("requested_output") == "report"
                else None
            ),
            extra={
                **({"inquiry_id": inquiry_id} if inquiry_id else {}),
                **({"background_from": background_from} if background_from else {}),
                **({"resumed_from": resumed} if resumed and background_from else {}),
                **({"mandate_changes": source.payload["mandate_changes"]}
                   if source and source.payload.get("mandate_changes") else {}),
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
                    and source is not None
                ),
            },
        )
        identity = row.id
        if delegation is not None:
            put(
                research,
                {**delegation, "status": "delivering", "task_id": identity},
            )
        initialize_turn(
            session,
            research,
            row,
            source="user_request" if user_message_operation_id is not None else "host_continuation",
            message=message,
            operation_id=user_message_operation_id,
            new_references=discussion_references is not None,
            continuation_from={
                **(predecessor or {"task_id": None}),
                "reason": continuation_reason
                or ("background_delivery" if delegation else "research_action"),
            },
        )
        if cursor:
            reserve_reply_thread(session, cursor, row)
        return identity

    def reply_user(self, owner, research_id, command):
        """HTTP user input only. Do not register this method as a model tool."""
        from grammosaic.research.variable_references import save_definitions

        frozen_references = None
        definitions = {}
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
                    freeze_reference(
                        self.research, owner, research_id, reference, definitions=definitions
                    )
                    for reference in command.references
                ]
            resources = self.tasks.resources()

        def write(session):
            from grammosaic.research import background_work

            save_definitions(session, definitions)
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
            # Accepting a proposal may retire the question's turn before
            # _continue runs. Select its work while the original grant is live.
            runs = background_work.pending_handoff(session, task)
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
                        "\n所选建议已采用到当前研究；请读取当前材料继续，采用材料不等于授权拟合。"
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
            if continuation and runs:
                background_work.handoff(runs, session.get(TaskRow, continuation))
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
                created_at=utc_now_iso(),
                continuation_task_id=continuation,
                **command.model_dump(exclude={"operation_id", "references"}),
            )
            question.consumed_by = identity
            return self._record(session, "choice", value)

        return self._write(owner, research_id, "reply", command, write, prepare=prepare)
