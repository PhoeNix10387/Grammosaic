"""Owned current-model handles and the numerical execution queue."""

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import select, text

from grammosaic.app.relationships.contracts import (
    AuthorizeRun,
    JobOut,
    OwnedInput,
    OwnedPredictiveReview,
    OwnedResult,
    PlanOut,
    PrepareInput,
    ReviseSpecification,
    RunPredictiveProgress,
    SaveSpecification,
    can_start_predictive,
)
from grammosaic.app.relationships.published import published_result_binding, published_result_matches
from grammosaic.app.storage import (
    PreparationRow,
    ReceiptRecord,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    RelationshipRevisionRow,
)
from grammosaic.errors import AssetChangedError, ConflictError, InvalidInputError, NotFoundError
from grammosaic.modeling.methods import additive_service, loo, predictive_service
from grammosaic.modeling.methods.additive_contracts import frozen_specification
from grammosaic.modeling.methods.relationship_sources import SupportFailure
from grammosaic.research.operation_receipts import read_receipt
from grammosaic.research.workspace import now

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")


@dataclass(frozen=True)
class PreparedRunInput:
    job_id: str
    generation: int
    input_id: str
    directory: str
    plan: dict
    value: dict


def guard_jobs(session, research_id, *, plan_id, revision, kind, input_id=None, request=None):
    """Only reject a duplicate active task; the numerical executor provides serialization."""
    jobs = session.scalars(
        select(RelationshipJobRow).where(
            RelationshipJobRow.research_id == research_id,
            RelationshipJobRow.plan_id == plan_id,
            RelationshipJobRow.kind == kind,
            RelationshipJobRow.status.in_(ACTIVE),
            RelationshipJobRow.payload["revision"].as_integer() == revision,
            RelationshipJobRow.payload["input_id"].as_string() == input_id,
        )
    )
    for job in jobs:
        previous = {k: v for k, v in job.binding.get("request", {}).items() if k != "operation_id"}
        if request is None or previous == request:
            raise ConflictError("同一输入的此项数值任务已在队列或执行中。")


class RelationshipService:
    def __init__(self, research, config, preparations, executor):
        self.research, self.database = research, research.database
        self.config, self.preparations, self.executor = config, preparations, executor
        self.futures = {}
        self.lock = threading.RLock()

    def _plan(self, session, owner, research_id, plan_id):
        research = self.research.owned(session, owner, research_id)
        plan = session.get(RelationshipPlanRow, plan_id)
        if plan is None or plan.research_id != research_id:
            raise NotFoundError
        return research, plan

    def _job(self, session, owner, research_id, job_id, kind=None):
        self.research.require_owner(session, owner, research_id)
        job = session.get(RelationshipJobRow, job_id)
        if job is None or job.research_id != research_id or kind and job.kind != kind:
            raise NotFoundError
        return job

    def _path(self, relative):
        path = (self.config.runtime_root / relative).resolve()
        if not path.is_relative_to(self.config.runtime_root.resolve()):
            raise AssetChangedError("关系模型保存位置无效。")
        return path

    @staticmethod
    def _digest(action, research_id, identity, command):
        return hashlib.sha256(
            json.dumps(
                [
                    "wide-relationship",
                    action,
                    research_id,
                    identity,
                    command.model_dump(
                        mode="json",
                        exclude={"expected_revision"} if action == "start" else set(),
                    ),
                ],
                sort_keys=True,
                allow_nan=False,
            ).encode()
        ).hexdigest()

    @staticmethod
    def _save_receipt(session, owner, command, digest, result):
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=result,
            )
        )

    def _preparation(self, session, owner, research_id, binding, specification):
        row = self.preparations._owned(session, owner, research_id, binding.preparation_job_id)
        p = row.payload
        if row.status != "ready" or any(
            p.get(k) != getattr(binding, k)
            for k in ("preparation_id", "source_preparation_id", "catalog_context_id")
        ):
            raise ConflictError("普通准备、可读准备或补充目录绑定不匹配。")
        frozen = p.get("frozen_binding")
        if frozen is not None:
            if (
                frozen["state"] != "verified"
                or frozen["source_preparation_id"] != binding.source_preparation_id
                or frozen["catalog_context_id"] != binding.catalog_context_id
                or frozen["source_preparation_id"] != binding.preparation_id
                or (
                    frozen["actual_society_collection_id"] != specification.society_collection_id
                    and not (
                        row.binding.get("common_sample")
                        and all(term.source_role == "language" for term in specification.terms)
                        and specification.parameters.spatial is None
                        and specification.society_collection_id is None
                    )
                )
            ):
                raise ConflictError("规格社会集合与已核验的原冻结准备不匹配。")
        else:
            raise ConflictError("当前准备缺少已核验的冻结绑定。")
        if (
            (
                p["input"]["response_variable_id"] != specification.y_id
                and not row.binding.get("common_sample", {}).get("fixed_observations")
            )
            or not {
                specification.y_id,
                *[term.variable_id for term in specification.terms],
            }
            <= set(p["input"]["variables"])
            or specification.source_preparation_id != binding.source_preparation_id
            or (
                p["input"]["society_collection_id"] is not None
                and p["input"]["society_collection_id"] != specification.society_collection_id
                and not (
                    row.binding.get("common_sample")
                    and all(term.source_role == "language" for term in specification.terms)
                    and specification.parameters.spatial is None
                    and specification.society_collection_id is None
                )
            )
        ):
            raise ConflictError("规格的 Y、X 或社会集合不属于这份冻结准备。")
        if not row.binding.get("catalog"):
            raise ConflictError("此历史准备没有补充目录，不能据此生成当前模型输入。")
        return row

    def plans(self, owner, research_id, *, include_jobs=False):
        with self.database.session() as session:
            self.research.require_owner(session, owner, research_id)
            plans = [
                PlanOut.model_validate(r.payload).model_dump(mode="json")
                for r in session.scalars(
                    select(RelationshipPlanRow).where(
                        RelationshipPlanRow.research_id == research_id
                    )
                )
            ]
            if include_jobs:
                jobs = {plan["id"]: [] for plan in plans}
                if jobs:
                    rows = session.execute(
                        select(RelationshipJobRow.plan_id, RelationshipJobRow.payload).where(
                            RelationshipJobRow.research_id == research_id
                        )
                    )
                    for plan_id, payload in rows:
                        if plan_id in jobs:
                            jobs[plan_id].append(payload)
                for plan in plans:
                    plan["jobs"] = jobs[plan["id"]]
            return plans

    def plan(self, owner, research_id, identity, revision=None):
        with self.database.session() as session:
            _, row = self._plan(session, owner, research_id, identity)
            if revision is None:
                return PlanOut.model_validate(row.payload).model_dump(mode="json")
            saved = session.get(RelationshipRevisionRow, (identity, revision))
            if saved is None:
                raise NotFoundError
            return PlanOut.model_validate(saved.payload).model_dump(mode="json")

    def save(self, owner, research_id, command, plan_id=None):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            value = self.save_in_session(session, owner, research_id, command, plan_id)
            session.commit()
            return value

    def start_compiled(self, owner, research_id, plan_id, command):
        """The user starts saved execution settings; request bodies cannot replace them."""
        from grammosaic.app.relationships.contracts import StartRelationshipAnalysis

        digest = self._digest("start_compiled", research_id, plan_id, command)
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            research = self.research.owned(session, owner, research_id)
            previous = read_receipt(session, owner, command.operation_id, digest)
            if previous is not None:
                return previous
            _, row = self._plan(session, owner, research_id, plan_id)
            if row.revision != command.expected_revision:
                raise ConflictError("执行规格已改变，请重新读取后开始。")
            saved = row.payload
            result, created = self.start_in_session(
                session,
                owner,
                research_id,
                StartRelationshipAnalysis(
                    operation_id=command.operation_id,
                    plan_id=plan_id,
                    expected_revision=command.expected_revision,
                    preparation=saved["preparation"],
                    specification=saved["specification"],
                ),
                request_digest=digest,
            )
            plans = [p for p in research.payload["plans"] if p["analysis_plan_id"] == plan_id]
            if len(plans) == 1:
                from grammosaic.research.delegations import begin

                begin(
                    session,
                    research,
                    plans[0],
                    session.get(RelationshipJobRow, result["job"]["id"]),
                    "input",
                    deliverable="analysis_result",
                )
            session.commit()
        if created:
            self.dispatch(result["job"])
        return result

    def start_in_session(
        self,
        session,
        owner,
        research_id,
        command,
        *,
        authorization_note="用户点击开始分析",
        user_message_event_id=None,
        request_digest=None,
        workspace_plan=None,
    ):
        """Use the same saved specification and autorun queue within a host transaction."""
        digest = request_digest or self._digest("start", research_id, command.plan_id, command)
        self.research.require_owner(session, owner, research_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous, False
        plan = None
        if command.plan_id is not None:
            plan = self._plan(session, owner, research_id, command.plan_id)[1]
        specification = command.specification.model_dump(mode="json")
        preparation = command.preparation.model_dump(mode="json")
        if (
            plan is not None
            and plan.payload["specification"] == specification
            and plan.payload["preparation"] == preparation
        ):
            saved = plan.payload
        else:
            values = command.model_dump(exclude={"plan_id", "expected_revision"})
            values.update(operation_id=str(uuid4()))
            save_command = (
                ReviseSpecification(
                    **values,
                    expected_revision=plan.revision,
                    reason="用户修改方案并开始分析",
                )
                if plan is not None
                else SaveSpecification(**values)
            )
            saved = self.save_in_session(
                session,
                owner,
                research_id,
                save_command,
                command.plan_id,
                workspace_plan=workspace_plan,
            )
        prepare_command = PrepareInput(
            operation_id=str(uuid4()),
            expected_revision=saved["revision"],
        )
        job, _ = self.enqueue_in_session(
            session, owner, research_id, saved["id"], prepare_command, kind="input"
        )
        session.flush()
        row = session.get(RelationshipJobRow, job["id"])
        row.binding = {
            **row.binding,
            "run_request": {
                "operation_id": str(uuid4()),
                "start_operation_id": command.operation_id,
                "expected_revision": saved["revision"],
                "authorization_note": authorization_note,
                "authorized": True,
            },
        }
        if user_message_event_id is not None:
            row.binding = {**row.binding, "user_message_event_id": user_message_event_id}
        row.payload = {**job, "run_requested": True}
        result = {"plan": saved, "job": row.payload}
        self._save_receipt(session, owner, command, digest, result)
        return result, True

    def save_in_session(
        self,
        session,
        owner,
        research_id,
        command,
        plan_id=None,
        *,
        request_digest=None,
        workspace_plan=None,
    ):
        """Compose an adopted specification and its host receipt in one transaction."""
        digest = request_digest or self._digest(
            "revise" if plan_id else "create", research_id, plan_id, command
        )
        if plan_id:
            research, plan = self._plan(session, owner, research_id, plan_id)
        else:
            research, plan = self.research.owned(session, owner, research_id), None
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        if plan and plan.revision != command.expected_revision:
            raise ConflictError("关系规格已有新修订。")
        self._preparation(session, owner, research_id, command.preparation, command.specification)
        identity = plan.id if plan else str(uuid4())
        revision = plan.revision + 1 if plan else 1
        value = PlanOut(
            id=identity,
            research_id=research_id,
            revision=revision,
            research_version=research.version,
            preparation=command.preparation,
            specification=command.specification,
            created_at=plan.payload["created_at"] if plan else now(),
            updated_at=now(),
            reason=(command.reason.strip() or "用户修改方案")
            if plan
            else "Researcher-saved specification",
            workspace_plan=workspace_plan
            if workspace_plan is not None
            else (plan.payload.get("workspace_plan") if plan else None),
        ).model_dump(mode="json")
        if plan:
            plan.revision, plan.payload = revision, value
        else:
            session.add(
                RelationshipPlanRow(
                    id=identity, research_id=research_id, revision=revision, payload=value
                )
            )
            session.flush()
        if value["workspace_plan"] is not None:
            from grammosaic.research.analyses import owner_of, register

            analysis_id = owner_of(research, "workspace_plan_ids", value["workspace_plan"]["id"])
            if analysis_id is not None:
                register(research, "relationship_plan_ids", identity, analysis_id)
        session.add(RelationshipRevisionRow(plan_id=identity, revision=revision, payload=value))
        self._save_receipt(session, owner, command, digest, value)
        return value

    def jobs(self, owner, research_id, plan_id):
        with self.database.session() as session:
            self._plan(session, owner, research_id, plan_id)
            return self._job_readings(session, RelationshipJobRow.plan_id == plan_id)

    @staticmethod
    def _job_readings(session, condition):
        return [
            payload if not payload.get("result_handle") or handle else {
                **payload, "result_handle": None, "content_result_id": None,
            }
            for payload, handle in session.execute(
                select(RelationshipJobRow.payload, RelationshipResultRow.id)
                .select_from(RelationshipJobRow)
                .outerjoin(RelationshipResultRow, published_result_binding())
                .where(condition)
            )
        ]

    def job(self, owner, research_id, identity):
        with self.database.session() as session:
            self.research.require_owner(session, owner, research_id)
            rows = self._job_readings(session, (RelationshipJobRow.id == identity)
                                      & (RelationshipJobRow.research_id == research_id))
            if not rows:
                raise NotFoundError
            return rows[0]

    def enqueue(self, owner, research_id, plan_id, command, *, kind):
        prepared_input = None
        if kind == "run":
            with self.database.session() as session:
                self._plan(session, owner, research_id, plan_id)
                previous = read_receipt(
                    session,
                    owner,
                    command.operation_id,
                    self._digest(kind, research_id, plan_id, command),
                )
                if previous is not None:
                    return previous
            prepared_input = self.read_run_input(
                owner, research_id, command.input_job_id, command.input_id
            )
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            value, created = self.enqueue_in_session(
                session,
                owner,
                research_id,
                plan_id,
                command,
                kind=kind,
                prepared_input=prepared_input,
            )
            session.commit()
        if created:
            self.dispatch(value)
        return value

    def dispatch(self, job):
        with self.lock:
            self.futures[job["id"]] = self.executor.submit(self.work, job["id"], job["generation"])

    def retry_predictive(
        self,
        owner,
        research_id,
        identity,
        kind,
        command,
        *,
        task_context=None,
        authorization_excerpt=None,
    ):
        from grammosaic.app.relationships.predictive import retry_for_run

        if kind not in {"prior", "posterior"}:
            raise ConflictError("未知预测检查类型。")
        digest = self._digest("retry_predictive:" + kind, research_id, identity, command)
        with self.lock:
            with self.database.session() as session:
                session.execute(text("BEGIN IMMEDIATE"))
                row = self._job(session, owner, research_id, identity, "run")
                source_task = self.research.check_task(session, research_id, task_context)
                previous = read_receipt(session, owner, command.operation_id, digest)
                if previous is not None:
                    return previous
                if row.status != "succeeded" or row.generation != command.expected_generation:
                    raise ConflictError("仅可对原成功拟合运行预测检查，请读取原运行状态。")
                prediction = row.payload.get("predictive")
                if not prediction:
                    raise ConflictError("原运行没有预测检查请求。")
                if task_context is not None:
                    self._authorize_predictive_retry(
                        session,
                        owner,
                        research_id,
                        task_context,
                        prediction[kind],
                        authorization_excerpt,
                    )
                available = prediction[kind] == "available"
                if not available:
                    future = self.futures.get(identity)
                    if future is not None and not future.done():
                        raise ConflictError("原运行仍有未结束的计算，请等待其结束后再补跑检查。")
                    if not can_start_predictive(kind, prediction[kind]) or "running" in (
                        prediction["prior"],
                        prediction["posterior"],
                    ):
                        raise ConflictError("当前检查状态不允许启动，或另一个检查仍在执行。")
                    contexts = dict(row.binding.get("predictive_retry_contexts", {}))
                    contexts[kind] = {
                        "task_context": task_context,
                        "delegation_id": source_task.payload.get("delegation_id")
                        if source_task
                        else None,
                    }
                    row.binding = {**row.binding, "predictive_retry_contexts": contexts}
                    self._update(row, "succeeded", predictive={**prediction, kind: "running"})
                self._save_receipt(session, owner, command, digest, row.payload)
                value = row.payload
                session.commit()
            if not available:
                self.futures[identity] = self.executor.submit(
                    retry_for_run, self, identity, command.expected_generation, kind
                )
            return value

    def _authorize_predictive_retry(
        self, session, owner, research_id, task_context, status, excerpt
    ):
        return self._authorize_diagnostic_request(
            session, owner, research_id, task_context, excerpt, allow_delegation=status == "failed"
        )

    def _authorize_diagnostic_request(
        self, session, owner, research_id, task_context, excerpt, *, allow_delegation
    ):
        from grammosaic.app.research.user_messages import read_user_message
        from grammosaic.errors import InvalidAuthorizationError
        from grammosaic.research.autoresearch import active_for_task

        record = self.research.owned(session, owner, research_id)
        task = self.research.check_task(session, research_id, task_context)
        message = (
            read_user_message(session, task)
            if task is not None and task.payload.get("user_message_event_id") is not None
            else None
        )
        explicit = bool(message and excerpt and excerpt in message.text)
        if explicit or (allow_delegation and active_for_task(record, task) is not None):
            return task
        raise InvalidAuthorizationError(
            "This diagnostic requires a current explicit user request"
            + (" or an active research delegation." if allow_delegation else ".")
        )

    def start_ess(
        self,
        owner,
        research_id,
        identity,
        command,
        *,
        task_context=None,
        authorization_excerpt=None,
    ):
        """Queue contrast information for an owned, already-published fit."""
        digest = self._digest("start_ess", research_id, identity, command)
        with self.lock:
            with self.database.session() as session:
                session.execute(text("BEGIN IMMEDIATE"))
                row = self._job(session, owner, research_id, identity, "run")
                previous = read_receipt(session, owner, command.operation_id, digest)
                if previous is not None:
                    return previous
                handle = row.payload.get("result_handle")
                result = session.get(RelationshipResultRow, handle) if handle else None
                if (
                    row.status in ACTIVE
                    or row.generation != command.expected_generation
                    or result is None
                    or not published_result_matches(session, row, result)
                ):
                    raise ConflictError("原拟合尚未结束或结果绑定已改变，无法计算近似 ESS。")
                specification = frozen_specification(row.binding["plan"]["specification"])
                if specification.family_heterogeneity or specification.family_decomposition:
                    raise ConflictError("当前近似 ESS 不适用于语系变效应或组间—组内分解。")
                status = row.payload.get("ess_status", "not_computed")
                source_task = None
                if task_context is not None:
                    source_task = self._authorize_diagnostic_request(
                        session,
                        owner,
                        research_id,
                        task_context,
                        authorization_excerpt,
                        allow_delegation=status != "stopped",
                    )
                enqueue = status not in {"available", "running"}
                if enqueue:
                    future = self.futures.get(identity)
                    if future is not None and not future.done():
                        raise ConflictError("原运行仍有计算，请等待后再提交近似 ESS。")
                    row.binding = {
                        **row.binding,
                        "ess_context": {
                            "task_context": task_context,
                            "delegation_id": source_task.payload.get("delegation_id")
                            if source_task is not None
                            else None,
                        },
                    }
                    self._update(row, row.status, ess_status="running", ess_error=None)
                self._save_receipt(session, owner, command, digest, row.payload)
                value = row.payload
                session.commit()
            if enqueue:
                self.futures[identity] = self.executor.submit(
                    self.calculate_ess, identity, command.expected_generation
                )
            return value

    @staticmethod
    def ready_run_input(session, research_id, plan_id, revision):
        """Find the saved ready input for this specific compiled execution."""
        return session.scalar(
            select(RelationshipJobRow)
            .where(
                RelationshipJobRow.research_id == research_id,
                RelationshipJobRow.plan_id == plan_id,
                RelationshipJobRow.kind == "input",
                RelationshipJobRow.status == "ready",
                RelationshipJobRow.payload["revision"].as_integer() == revision,
            )
            .order_by(
                RelationshipJobRow.payload["created_at"].as_string().desc(), RelationshipJobRow.id
            )
        )

    def read_run_input(self, owner, research_id, input_job_id, input_id):
        """Verify frozen bytes before acquiring the queue's write transaction."""
        job, binding, _ = self._input_binding(owner, research_id, input_job_id, input_id)
        value = self._read(
            additive_service.read_input_view,
            self._path(binding["directory"]),
            expected_input_id=input_id,
        )
        self.check_input_binding(value, binding["plan"])
        return PreparedRunInput(
            input_job_id,
            job["generation"],
            input_id,
            binding["directory"],
            binding["plan"],
            value,
        )

    @staticmethod
    def verify_run_input(input_job, plan_id, input_id, prepared_input, expected_revision=None):
        """Recheck the persisted job binding after reading its frozen content."""
        frozen = input_job.binding["plan"]
        revision = input_job.payload["revision"]
        if (
            input_job.status != "ready"
            or input_job.plan_id != plan_id
            or frozen["id"] != plan_id
            or frozen["research_id"] != input_job.research_id
            or frozen["revision"] != revision
            or (expected_revision is not None and revision != expected_revision)
            or input_job.payload["input_id"] != input_id
        ):
            raise ConflictError("所选冻结输入与其原规格或输入身份不一致。")
        if (
            prepared_input is None
            or prepared_input.job_id != input_job.id
            or prepared_input.generation != input_job.generation
            or prepared_input.input_id != input_id
            or prepared_input.directory != input_job.binding["directory"]
            or any(
                prepared_input.plan[key] != frozen[key]
                for key in ("id", "research_id", "revision", "preparation", "specification")
            )
        ):
            raise ConflictError("冻结模型输入在读取期间已改变，请读取当前输入后继续。")
        return frozen, revision

    def enqueue_in_session(
        self, session, owner, research_id, plan_id, command, *, kind, prepared_input=None
    ):
        """Caller commits before dispatch; authority and queue identity are atomic."""
        digest = self._digest(kind, research_id, plan_id, command)
        research, plan = self._plan(session, owner, research_id, plan_id)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous, False
        input_job = None
        if kind == "run":
            input_job = self._job(session, owner, research_id, command.input_job_id, "input")
            frozen, revision = self.verify_run_input(
                input_job, plan_id, command.input_id, prepared_input, command.expected_revision
            )
            binding = {
                "plan": frozen,
                "owner": owner,
                "input_directory": prepared_input.directory,
                "authorization": {
                    "owner": owner,
                    "operation_id": command.operation_id,
                    "note": command.authorization_note.strip() or "用户请求运行当前输入",
                    "at": now(),
                    "input_id": command.input_id,
                    "authorized": True,
                },
            }
        else:
            if plan.revision != command.expected_revision:
                raise ConflictError("规格版本已改变，请检查当前输入后再继续。")
            from grammosaic.app.relationships.contracts import PreparationBinding

            revision = plan.revision
            specification = frozen_specification(plan.payload["specification"])
            preparation = self._preparation(
                session,
                owner,
                research_id,
                PreparationBinding.model_validate(plan.payload["preparation"]),
                specification,
            )
            binding = {
                "plan": plan.payload,
                "owner": owner,
                "ordinary": preparation.binding["ordinary"],
                "catalog": preparation.binding["catalog"],
            }
            fixed = preparation.binding.get("common_sample", {})
            if fixed.get("fixed_observations"):
                member = preparation.binding.get("fixed_input_plans", {}).get(plan_id)
                if member is None or member["revision"] != revision:
                    raise ConflictError("此规格不属于冻结方案版本，请重新冻结共同观察。")
                binding["common_sample"] = {
                    "member_index": member["index"],
                    "preparation_job_id": preparation.id,
                    "sample_id": fixed["sample"]["id"],
                }
        guard_jobs(
            session,
            research_id,
            plan_id=plan_id,
            revision=revision,
            kind=kind,
            input_id=command.input_id if kind == "run" else None,
        )
        identity = str(uuid4())
        value = JobOut(
            id=identity,
            research_id=research_id,
            plan_id=plan_id,
            revision=revision,
            kind=kind,
            status="queued",
            generation=1,
            created_at=now(),
            updated_at=now(),
            input_job_id=input_job.id if input_job else None,
            input_id=command.input_id if kind == "run" else None,
            predictive=RunPredictiveProgress() if kind == "run" else None,
        ).model_dump(mode="json")
        session.add(
            RelationshipJobRow(
                id=identity,
                research_id=research_id,
                plan_id=plan_id,
                kind=kind,
                status="queued",
                generation=1,
                payload=value,
                binding=binding,
            )
        )
        self._save_receipt(session, owner, command, digest, value)
        return value, True

    @staticmethod
    def _update(row, status, **patch):
        if status in {"stopped", "interrupted"} and row.payload.get("predictive"):
            prediction = dict(patch.get("predictive", row.payload["predictive"]))
            for kind in ("prior", "posterior"):
                if prediction[kind] == "running":
                    prediction[kind] = "stopped"
            patch["predictive"] = prediction
        row.status = status
        row.payload = {
            **row.payload,
            **patch,
            "status": status,
            "generation": row.generation,
            "updated_at": now(),
        }

    def cancelled(self, identity, generation, directory=None):
        with self.database.session() as session:
            row = session.get(RelationshipJobRow, identity)
            if row is None or row.generation != generation or row.status != "running":
                return True
            if directory is not None and not row.binding.get("process"):
                from research_methods.execution import process_identity

                state_path = directory / "state.json"
                if state_path.exists():
                    state = json.loads(state_path.read_text())
                    if state.get("pid"):
                        process = process_identity(state["pid"])
                        if process:
                            row.binding = {**row.binding, "process": process}
                            session.commit()
            from grammosaic.app.storage import ResearchRecord

            research = session.get(ResearchRecord, row.research_id)
            return research is None or research.owner_id != row.binding["owner"]

    def record_process(self, identity, generation, pid, *, predictive_kind=None, ess=False):
        """Durably bind a started domain child before it performs numerical work.

        The domain must clean up its child if this callback raises. PID alone is
        insufficient for recovery: retain boot and process-start identities.
        """
        from grammosaic.app.storage import ResearchRecord
        from research_methods.execution import process_identity

        if type(pid) is not int or pid <= 0:
            raise ValueError("Invalid relationship child PID")
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(RelationshipJobRow, identity)
            from grammosaic.app.relationships.predictive import retry_active

            if predictive_kind:
                active = retry_active(row, generation, predictive_kind)
            elif ess:
                active = self._ess_active(row, generation)
            else:
                active = (
                    row is not None and row.generation == generation and row.status == "running"
                )
            if not active:
                raise InterruptedError(
                    "Relationship generation stopped before process registration"
                )
            research = session.get(ResearchRecord, row.research_id)
            if research is None or research.owner_id != row.binding["owner"]:
                raise InterruptedError("Relationship input changed before process registration")
            process = process_identity(pid)
            if process is None:
                raise InterruptedError("Relationship child is unavailable for process registration")
            row.binding = {**row.binding, "process": process}
            session.commit()

    def work(self, identity, generation):
        with self.database.session() as session:
            row = session.get(RelationshipJobRow, identity)
            inclusion = row is not None and row.kind == "inclusion"
        if inclusion:
            return self.inclusions.work(identity, generation)
        next_run = None
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(RelationshipJobRow, identity)
            if row is None or row.status != "queued" or row.generation != generation:
                return
            self._update(row, "running")
            binding, payload, kind = dict(row.binding), dict(row.payload), row.kind
            common = binding.get("common_sample") if kind == "input" else None
            sample = None
            if common and "sample_id" in common:
                prepared = session.get(PreparationRow, common["preparation_job_id"])
                if prepared is not None and prepared.research_id == row.research_id:
                    sample = prepared.binding.get("common_sample", {}).get("sample")
            session.commit()
        directory = self.config.runtime_root / "relationships" / identity / str(generation)
        try:
            if self.cancelled(identity, generation):
                raise InterruptedError("Relationship input version changed before work")
            frozen = binding["plan"]
            if kind == "input":
                source_path = self._path(binding["ordinary"])
                catalog_path = self._path(binding["catalog"])
                # Verify ordinary content identity independently of its readable identity.
                from grammosaic.data.samples.frozen_review import FrozenPreparationReader

                reader = FrozenPreparationReader.open(
                    source_path,
                    catalog_path,
                    expected_preparation_id=frozen["preparation"]["source_preparation_id"],
                )
                if (
                    reader.binding().catalog_context_id
                    != frozen["preparation"]["catalog_context_id"]
                ):
                    raise ValueError("Source preparation binding changed")
                prepare = additive_service.prepare_saved
                arguments = [frozen["specification"], directory]
                options = {}
                if common and "sample_id" in common:
                    if sample is None or sample["id"] != common["sample_id"]:
                        raise ValueError("Frozen comparison sample binding changed")
                    if "members" in sample:
                        options["fixed_observations"] = (sample, common["member_index"])
                    else:
                        options["common_sample"] = sample
                elif common:
                    from grammosaic.modeling.methods.model_comparison import (
                        prepare_common_member_saved,
                    )

                    prepare = prepare_common_member_saved
                    arguments = [common["specifications"], common["member_index"], directory]
                prepare(
                    source_path,
                    catalog_path,
                    *arguments,
                    resources=self.config,
                    stop_requested=lambda: self.cancelled(identity, generation, directory),
                    on_process_started=lambda pid: self.record_process(identity, generation, pid),
                    **options,
                )
                manifest = json.loads((directory / "manifest.json").read_text())
                view = self._read(
                    additive_service.read_input_view, directory, expected_input_id=manifest["id"]
                )
                self.check_input_binding(view, frozen)
                content_id = view["input_id"]
            else:
                additive_service.fit_saved(
                    self._path(binding["input_directory"]),
                    directory,
                    expected_input_id=payload["input_id"],
                    authorization_note=binding["authorization"]["note"],
                    stop_requested=lambda: self.cancelled(identity, generation, directory),
                    on_process_started=lambda pid: self.record_process(identity, generation, pid),
                )
                manifest = json.loads((directory / "manifest.json").read_text())
                view = self._read(
                    additive_service.read_result_view,
                    self._path(binding["input_directory"]),
                    directory,
                    expected_input_id=payload["input_id"],
                    expected_result_id=manifest["id"],
                )
                content_id = view["result_id"]
                # Publish the sealed fit now; derived outputs remain on this running job.
                with self.database.session() as session:
                    session.execute(text("BEGIN IMMEDIATE"))
                    row = session.get(RelationshipJobRow, identity)
                    if row is None or row.status != "running" or row.generation != generation:
                        return
                    self.research.require_owner(session, binding["owner"], row.research_id)
                    result_id = str(uuid4())
                    session.add(
                        RelationshipResultRow(
                            id=result_id,
                            run_id=identity,
                            payload={
                                "input_job_id": payload["input_job_id"],
                                "input_id": payload["input_id"],
                                "content_result_id": content_id,
                                "generation": generation,
                            },
                        )
                    )
                    row.binding = {
                        **binding,
                        "directory": str(directory.relative_to(self.config.runtime_root)),
                    }
                    self._update(
                        row,
                        "running",
                        result_handle=result_id,
                        content_result_id=content_id,
                        postprocessing_stage="loo",
                    )
                    session.commit()
                try:
                    loo.calculate_loo(
                        directory,
                        expected_input_id=payload["input_id"],
                        expected_result_id=content_id,
                        stop_requested=lambda: self.cancelled(identity, generation),
                        on_process_started=lambda pid: self.record_process(
                            identity, generation, pid
                        ),
                    )
                except InterruptedError:
                    raise
                except Exception:
                    logger.exception("LOO calculation failed (%s)", identity)
                    self._postprocessing(
                        identity,
                        generation,
                        "probability",
                        loo_error="留一预测评分未完成；拟合结果已保留。",
                    )
                self._postprocessing(identity, generation, "probability")
                from grammosaic.modeling.methods.category_probabilities import (
                    produce_category_probabilities,
                )

                # Populate derived readings before resuming the assistant delivery.
                if binding["plan"]["specification"]["terms"]:
                    produce_category_probabilities(
                        self._path(binding["input_directory"]),
                        directory,
                        expected_input_id=payload["input_id"],
                        expected_result_id=content_id,
                        stop_requested=lambda: self.cancelled(identity, generation),
                        on_process_started=lambda pid: self.record_process(
                            identity, generation, pid
                        ),
                    )
                from grammosaic.app.relationships.predictive import calculate_for_run

                self._postprocessing(identity, generation, "predictive")
                calculate_for_run(
                    self, identity, generation, binding, payload, directory, content_id
                )
            with self.database.session() as session:
                session.execute(text("BEGIN IMMEDIATE"))
                row = session.get(RelationshipJobRow, identity)
                if row is None or row.status != "running" or row.generation != generation:
                    return
                self.research.require_owner(session, binding["owner"], row.research_id)
                row.binding = {
                    **binding,
                    "directory": str(directory.relative_to(self.config.runtime_root)),
                }
                if kind == "input":
                    self._update(row, "ready", input_id=content_id)
                    if row.payload.get("run_requested"):
                        # Keep the valid input if its original target no longer permits running.
                        try:
                            with session.begin_nested():
                                _, current = self._plan(
                                    session, binding["owner"], row.research_id, row.plan_id
                                )
                                if any(
                                    current.payload[key] != frozen[key]
                                    for key in ("preparation", "specification")
                                ):
                                    raise ConflictError(
                                        "原规格的科学选择已改变，请确认冻结输入后运行。"
                                    )
                                request = dict(binding["run_request"])
                                request.pop("start_operation_id")
                                command = AuthorizeRun(
                                    **request, input_job_id=identity, input_id=content_id
                                )
                                next_run, _ = self.enqueue_in_session(
                                    session,
                                    binding["owner"],
                                    row.research_id,
                                    row.plan_id,
                                    command,
                                    kind="run",
                                    prepared_input=PreparedRunInput(
                                        identity,
                                        generation,
                                        content_id,
                                        str(directory.relative_to(self.config.runtime_root)),
                                        frozen,
                                        view,
                                    ),
                                )
                                row.payload = {
                                    **row.payload,
                                    "run_job_id": next_run["id"],
                                }
                                from grammosaic.research.delegations import advance

                                research = self.research.owned(
                                    session, binding["owner"], row.research_id
                                )
                                advance(
                                    session,
                                    research,
                                    row,
                                    session.get(RelationshipJobRow, next_run["id"]),
                                )
                        except (ConflictError, AssetChangedError) as error:
                            next_run = None
                            row.payload = {**row.payload, "error": str(error)}
                else:
                    self._update(row, "succeeded", postprocessing_stage=None)
                session.commit()
            if next_run is not None:
                self.dispatch(next_run)
        except Exception as error:
            logger.exception("Relationship job failed (%s)", identity)
            with self.database.session() as session:
                session.execute(text("BEGIN IMMEDIATE"))
                row = session.get(RelationshipJobRow, identity)
                if row and row.status == "running" and row.generation == generation:
                    self._update(
                        row,
                        "stopped" if isinstance(error, InterruptedError) else "failed",
                        error=str(error)
                        if isinstance(error, SupportFailure)
                        else "关系模型准备或执行未完成；输入、授权与后台错误已保留。",
                    )
                    session.commit()

        from grammosaic.research.delegations import feedback

        feedback(self.research, kind, identity, generation)

    def _postprocessing(self, identity, generation, stage, **patch):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(RelationshipJobRow, identity)
            if row is None or row.status != "running" or row.generation != generation:
                raise InterruptedError("Run stopped during postprocessing")
            self._update(row, "running", postprocessing_stage=stage, **patch)
            session.commit()

    @staticmethod
    def _ess_active(row, generation):
        return (
            row is not None
            and row.generation == generation
            and row.payload.get("ess_status") == "running"
        )

    def calculate_ess(self, identity, generation):
        from grammosaic.modeling.methods.local_ess_service import calculate_local_ess

        with self.database.session() as session:
            row = session.get(RelationshipJobRow, identity)
            if not self._ess_active(row, generation):
                return
            binding, payload = dict(row.binding), dict(row.payload)

        def stopped():
            with self.database.session() as session:
                return not self._ess_active(session.get(RelationshipJobRow, identity), generation)

        try:
            calculate_local_ess(
                self._path(binding["input_directory"]),
                self._path(binding["directory"]),
                expected_input_id=payload["input_id"],
                expected_result_id=payload["content_result_id"],
                stop_requested=stopped,
                on_process_started=lambda pid: self.record_process(
                    identity, generation, pid, ess=True
                ),
            )
            status, error = "available", None
        except InterruptedError:
            status, error = "stopped", "ESS 计算已停止。"
        except Exception:
            logger.exception("ESS calculation failed for run %s", identity)
            status, error = "failed", "ESS 未计算完成；模型拟合结果仍保留。"
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(RelationshipJobRow, identity)
            if self._ess_active(row, generation):
                from grammosaic.research.background_work import mark_ess

                self._update(row, row.status, ess_status=status, ess_error=error)
                if binding["ess_context"]["task_context"] is not None:
                    mark_ess(row)
                research_id = row.research_id
                session.commit()
            else:
                return
        if binding["ess_context"]["task_context"] is not None:
            from grammosaic.research.background_work import deliver

            deliver(self.research, binding["owner"], research_id)

    def stop(self, owner, research_id, identity, command):
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            value = self.stop_in_session(session, owner, research_id, identity, command)
            session.commit()
            return value

    def stop_in_session(self, session, owner, research_id, identity, command):
        digest = self._digest("stop", research_id, identity, command)
        row = self._job(session, owner, research_id, identity)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        if row.generation != command.expected_generation:
            raise ConflictError("执行代次已改变。")
        if row.status not in ACTIVE and self._ess_active(row, command.expected_generation):
            self._update(row, row.status, ess_status="stopped", ess_error="ESS 计算已停止。")
            self._save_receipt(session, owner, command, digest, row.payload)
            return row.payload
        if row.status == "succeeded" and row.payload.get("predictive"):
            prediction = dict(row.payload["predictive"])
            for kind in ("prior", "posterior"):
                if prediction[kind] == "running":
                    prediction[kind] = "stopped"
            self._update(row, "succeeded", predictive=prediction)
        if row.status in ACTIVE:
            if not row.payload.get("result_handle"):
                row.generation += 1
            self._update(
                row,
                "stopped",
                **({"ess_status": "stopped"} if row.payload.get("ess_status") == "running" else {}),
            )
        elif row.kind == "input" and row.payload.get("run_job_id"):
            run = self._job(session, owner, research_id, row.payload["run_job_id"], "run")
            if run.payload["input_job_id"] != row.id or run.plan_id != row.plan_id:
                raise ConflictError("接续运行与原输入不匹配。")
            if run.status in ACTIVE:
                if not run.payload.get("result_handle"):
                    run.generation += 1
                self._update(
                    run,
                    "stopped",
                    **(
                        {"ess_status": "stopped"}
                        if run.payload.get("ess_status") == "running"
                        else {}
                    ),
                )
        from grammosaic.research.delegations import stop_for_job

        stop_for_job(session, self.research, row)
        self._save_receipt(session, owner, command, digest, row.payload)
        return row.payload

    def recover(self):
        from research_methods.execution import terminate_owned

        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            for row in session.scalars(
                select(RelationshipJobRow).where(RelationshipJobRow.status.in_(ACTIVE))
            ):
                terminate_owned(row.binding.get("process"))
                prediction = self._recover_predictive_checks(row)
                if not row.payload.get("result_handle"):
                    row.generation += 1
                self._update(
                    row,
                    "interrupted",
                    error="服务中断；不会自动重新准备或拟合，需要新的明确请求。",
                    **({"predictive": prediction} if prediction else {}),
                    **(
                        {"ess_status": "stopped"}
                        if row.payload.get("ess_status") == "running"
                        else {}
                    ),
                )
                from grammosaic.research.delegations import stop_for_job

                stop_for_job(session, self.research, row, status="interrupted")
            for row in session.scalars(
                select(RelationshipJobRow).where(RelationshipJobRow.status.not_in(ACTIVE))
            ):
                prediction = row.payload.get("predictive")
                predictive_running = prediction and "running" in (
                    prediction["prior"],
                    prediction["posterior"],
                )
                ess_running = self._ess_active(row, row.generation)
                if predictive_running or ess_running:
                    terminate_owned(row.binding.get("process"))
                if predictive_running:
                    self._update(row, row.status, predictive=self._recover_predictive_checks(row))
                if ess_running:
                    from grammosaic.modeling.methods.local_ess_service import interrupt_local_ess

                    try:
                        complete = interrupt_local_ess(
                            self._path(row.binding["directory"]) / "ess",
                            expected_input_id=row.payload["input_id"],
                            expected_result_id=row.payload["content_result_id"],
                        )
                    except (ValueError, OSError, KeyError, TypeError) as error:
                        logger.exception("Cannot recover ESS for run %s", row.id)
                        self._update(row, row.status, ess_status="failed", ess_error=str(error))
                    else:
                        self._update(
                            row,
                            row.status,
                            ess_status="available" if complete else "stopped",
                            ess_error=None if complete else "服务中断；可重新请求近似 ESS。",
                        )
            session.commit()

    def _recover_predictive_checks(self, row):
        prediction = row.payload.get("predictive")
        if not prediction:
            return None
        prediction = {**prediction, "errors": dict(prediction["errors"])}
        for kind in ("prior", "posterior"):
            if prediction[kind] != "running":
                continue
            try:
                result_directory = (
                    self._path(row.binding["directory"]) if kind == "posterior" else None
                )
                directory = result_directory or self._path(row.binding["input_directory"])
                completed = predictive_service.interrupt_predictive_check(
                    directory / "predictive" / kind,
                    kind=kind,
                    expected_input_id=row.payload["input_id"],
                    expected_result_id=row.payload["content_result_id"]
                    if result_directory
                    else None,
                    reason="Service interrupted before the predictive check completed.",
                )
            except (AssetChangedError, ValueError, OSError, KeyError, TypeError) as error:
                logger.exception("Cannot recover predictive check %s for run %s", kind, row.id)
                prediction[kind] = "failed"
                prediction["errors"][kind] = f"服务中断后无法恢复预测检查：{error}"
                continue
            prediction[kind] = "available" if completed else "stopped"
            if completed:
                prediction["errors"].pop(kind, None)
            else:
                prediction["errors"][kind] = (
                    "服务中断；预测检查未完成，可明确重试。"
                    if row.status == "succeeded"
                    else "服务中断；预测检查未完成。"
                )
        return prediction

    def validate_focus(self, session, owner, research_id, view):
        if view.get("analysis_contract") is None:
            return
        from grammosaic.app.relationships.assistance import freeze_focus

        self.research.require_owner(session, owner, research_id)
        freeze_focus(session, research_id, view)

    @staticmethod
    def _read(reader, *args, **kwargs):
        try:
            value = reader(*args, **kwargs)
            return value.model_dump(mode="json") if hasattr(value, "model_dump") else value
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise AssetChangedError(
                "冻结输入、结果或来源版本不匹配，不能替换为其他产物。"
            ) from error

    @staticmethod
    def _ready_input(session, research_id, identity, input_id):
        row = session.get(RelationshipJobRow, identity)
        if row is None or row.research_id != research_id or row.kind != "input":
            raise NotFoundError
        if row.status in ACTIVE:
            raise ConflictError("冻结模型输入尚未就绪，请等待准备完成。")
        if row.status == "stopped":
            from grammosaic.errors import StaleVersionError

            raise StaleVersionError("原冻结模型输入已停止，请重新准备。")
        if row.status != "ready":
            raise ConflictError("冻结模型输入准备未完成，请查看失败原因并重新准备。")
        if row.payload["input_id"] != input_id:
            raise ConflictError("所请求的模型输入身份与保存输入不一致。")
        return row

    def _input_binding(self, owner, research_id, identity, input_id):
        with self.database.session() as session:
            self.research.require_owner(session, owner, research_id)
            row = self._ready_input(session, research_id, identity, input_id)
            plan = session.get(RelationshipPlanRow, row.plan_id)
            if plan is None or plan.research_id != research_id:
                raise NotFoundError
            return dict(row.payload), dict(row.binding), plan.revision

    @staticmethod
    def check_input_binding(value, plan):
        """Check already-read input content against its owned original plan."""
        if (
            value["bindings"]["source_preparation_id"]
            != plan["preparation"]["source_preparation_id"]
            or value["bindings"]["catalog_context_id"]
            != plan["preparation"]["catalog_context_id"]
            or value["contract"] != plan["specification"]["version"]
            or frozen_specification(value["specification"])
            != frozen_specification(plan["specification"])
        ):
            raise AssetChangedError("模型输入与原准备身份不一致。")

    def input(self, owner, research_id, identity, input_id):
        job, binding, revision = self._input_binding(owner, research_id, identity, input_id)
        value = self._read(
            additive_service.read_input_view,
            self._path(binding["directory"]),
            expected_input_id=input_id,
        )
        self.check_input_binding(value, binding["plan"])
        return OwnedInput(
            job=job,
            plan=binding["plan"],
            current_specification_matches=job["revision"] == revision,
            value=value,
        ).model_dump(mode="json")

    def _owned_published_result(self, session, owner, research_id, result_id):
        self.research.require_owner(session, owner, research_id)
        result = session.get(RelationshipResultRow, result_id)
        if result is None:
            raise NotFoundError
        run = session.get(RelationshipJobRow, result.run_id)
        if run is None or run.research_id != research_id or run.kind != "run":
            raise NotFoundError
        if not published_result_matches(session, run, result):
            from grammosaic.errors import StaleVersionError

            raise StaleVersionError("原结果的执行代次或发布绑定已失效。")
        return result, run

    def _result_binding(self, owner, research_id, result_id, input_id, content_result_id):
        with self.database.session() as session:
            result, run = self._owned_published_result(session, owner, research_id, result_id)
            if (
                result.payload["input_id"] != input_id
                or result.payload["content_result_id"] != content_result_id
            ):
                raise ConflictError("所请求的输入／结果身份与保存结果不一致。")
            plan = session.get(RelationshipPlanRow, run.plan_id)
            if plan is None or plan.research_id != research_id:
                raise NotFoundError
            return (
                dict(result.payload),
                dict(run.binding),
                plan.revision,
                run.id,
            )

    def result(self, owner, research_id, result_id, input_id, content_result_id):
        saved, binding, revision, run_id = self._result_binding(
            owner, research_id, result_id, input_id, content_result_id
        )
        value = self._read(
            additive_service.read_result_view,
            self._path(binding["input_directory"]),
            self._path(binding["directory"]),
            expected_input_id=input_id,
            expected_result_id=content_result_id,
            for_summary=True,
        )
        if (
            value["input"]["bindings"]["source_preparation_id"]
            != binding["plan"]["preparation"]["source_preparation_id"]
            or value["input"]["contract"] != binding["plan"]["specification"]["version"]
            or frozen_specification(value["input"]["specification"])
            != frozen_specification(binding["plan"]["specification"])
        ):
            raise AssetChangedError("模型结果与原准备身份不一致。")
        return OwnedResult(
            id=result_id,
            run_id=run_id,
            input_job_id=saved["input_job_id"],
            plan=binding["plan"],
            current_specification_matches=binding["plan"]["revision"] == revision,
            value=value,
        ).model_dump(mode="json")

    def owned_result_reference(self, owner, research_id, result_id):
        """Resolve owned stored identities without loading numerical artifacts."""
        with self.database.session() as session:
            row, _ = self._owned_published_result(session, owner, research_id, result_id)
            return {
                "result_id": result_id,
                "input_job_id": row.payload["input_job_id"],
                "input_id": row.payload["input_id"],
                "content_result_id": row.payload["content_result_id"],
            }

    def owned_input_reference(self, owner, research_id, input_job_id):
        """Resolve an owned input job's stored identity without scientific reads."""
        with self.database.session() as session:
            row = self._job(session, owner, research_id, input_job_id, "input")
            return {"input_job_id": input_job_id, "input_id": row.payload["input_id"]}

    def resolve_result(self, owner, research_id, result_id):
        """Resolve a single owned application handle through the frozen reader."""
        reference = self.owned_result_reference(owner, research_id, result_id)
        return self.result(
            owner, research_id, result_id, reference["input_id"], reference["content_result_id"]
        )

    def resolve_input(self, owner, research_id, input_job_id):
        """Resolve the original scientific input without guessing the current focus."""
        reference = self.owned_input_reference(owner, research_id, input_job_id)
        return self.input(owner, research_id, input_job_id, reference["input_id"])

    def _family_read(self, reader, binding, input_id, content_result_id, **selection):
        from grammosaic.modeling.methods.family_comparisons import FamilyComparisonSelectionError

        try:
            value = reader(
                self._path(binding["input_directory"]),
                self._path(binding["directory"]),
                expected_input_id=input_id,
                expected_result_id=content_result_id,
                **selection,
            )
        except FamilyComparisonSelectionError as error:
            raise InvalidInputError(str(error)) from error
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise AssetChangedError(
                "冻结输入、结果或来源版本不匹配，不能替换为其他产物。"
            ) from error
        return value.model_dump(mode="json")

    def comparison_member(self, owner, research_id, reference):
        from grammosaic.modeling.methods.model_comparison import read_comparison_member

        _, binding, _, _ = self._result_binding(
            owner, research_id, reference.result_id, reference.input_id, reference.content_result_id
        )
        member = self._read(
            read_comparison_member,
            self._path(binding["input_directory"]),
            self._path(binding["directory"]),
            input_id=reference.input_id,
            result_id=reference.content_result_id,
        )
        self.check_input_binding(member.input.model_dump(mode="json"), binding["plan"])
        return member

    def comparison_scores(self, owner, research_id, command):
        from grammosaic.modeling.methods.model_comparison import compare_prediction_scores

        old = self.comparison_member(owner, research_id, command.left)
        new = self.comparison_member(owner, research_id, command.right)
        value = self._read(compare_prediction_scores, old, new)
        return {**command.model_dump(mode="json"), "value": value}

    def comparison(self, owner, research_id, command):
        from grammosaic.modeling.methods.model_comparison import compare_saved_results

        bindings = []
        for reference in (command.left, command.right):
            _, binding, _, _ = self._result_binding(
                owner,
                research_id,
                reference.result_id,
                reference.input_id,
                reference.content_result_id,
            )
            bindings.append(binding)
        value = self._read(
            compare_saved_results,
            self._path(bindings[0]["input_directory"]),
            self._path(bindings[0]["directory"]),
            self._path(bindings[1]["input_directory"]),
            self._path(bindings[1]["directory"]),
            old_input_id=command.left.input_id,
            old_result_id=command.left.content_result_id,
            new_input_id=command.right.input_id,
            new_result_id=command.right.content_result_id,
        )
        for side, binding in zip(("old", "new"), bindings, strict=True):
            self.check_input_binding(value[side]["input"], binding["plan"])
        return {**command.model_dump(mode="json"), "value": value}

    def family_options(
        self, owner, research_id, result_id, input_id, content_result_id, contrast_id=None
    ):
        from grammosaic.modeling.methods.family_comparisons import read_family_options

        _, binding, _, _ = self._result_binding(
            owner, research_id, result_id, input_id, content_result_id
        )
        return self._family_read(
            read_family_options, binding, input_id, content_result_id, contrast_id=contrast_id
        )

    def family_comparison(
        self, owner, research_id, result_id, input_id, content_result_id, request
    ):
        from grammosaic.modeling.methods.family_comparisons import read_family_comparison

        _, binding, _, _ = self._result_binding(
            owner, research_id, result_id, input_id, content_result_id
        )
        return self._family_read(
            read_family_comparison, binding, input_id, content_result_id, request=request
        )

    def distribution(self, owner, research_id, identity, input_id):
        from grammosaic.research.sample_distribution import input_distribution

        _, binding, _ = self._input_binding(owner, research_id, identity, input_id)
        return self._read(input_distribution, self._path(binding["directory"]), input_id,
                          self.config.research_data_root)

    def contributions(self, owner, research_id, identity, command):
        _, binding, _ = self._input_binding(owner, research_id, identity, command.input_id)
        return self._read(
            additive_service.read_contribution_page,
            self._path(binding["directory"]),
            expected_input_id=command.input_id,
            offset=command.offset,
            limit=command.limit,
            scope=command.scope,
        )

    def sample_membership(self, owner, research_id, identity, input_id, *, stage, offset, limit):
        _, binding, _ = self._input_binding(owner, research_id, identity, input_id)
        value = self._read(
            additive_service.read_sample_membership,
            self._path(binding["directory"]),
            expected_input_id=input_id,
            stage=stage,
            offset=offset,
            limit=limit,
        )
        if value is None:
            raise ConflictError("此冻结输入未保存分阶段成员。可读取原贡献行。")
        return value

    def fit_measurements(self, owner, research_id, identity, input_id):
        _, binding, _ = self._input_binding(owner, research_id, identity, input_id)
        return self._read(
            additive_service.read_fit_measurements, self._path(binding["directory"]),
            expected_input_id=input_id,
        )

    def measurement(self, owner, research_id, identity, input_id, variable_id):
        _, binding, _ = self._input_binding(owner, research_id, identity, input_id)
        return self._read(
            additive_service.read_measurement,
            self._path(binding["directory"]),
            variable_id,
            expected_input_id=input_id,
        )

    def location(self, owner, research_id, identity, location, *, result_handle=None):
        _, binding, _ = self._input_binding(owner, research_id, identity, location.input_id)
        result_directory = None
        if location.result_id is not None:
            if result_handle is None:
                raise ConflictError("结果来源需要研究拥有的结果句柄。")
            result, run, _, _ = self._result_binding(
                owner, research_id, result_handle, location.input_id, location.result_id
            )
            if result["input_job_id"] != identity:
                raise ConflictError("来源不属于指定模型输入。")
            result_directory = self._path(run["directory"])
        value = self._read(
            additive_service.read_location,
            self._path(binding["directory"]),
            location,
            result_directory=result_directory,
        )
        return {
            **value,
            "input_id": location.input_id,
            "result_id": location.result_id,
            "read_only": True,
        }

    def predictive_review(
        self,
        owner,
        research_id,
        input_job_id,
        input_id,
        kind,
        result_handle=None,
        content_result_id=None,
        *,
        verified_result=None,
        overview=False,
        edition=None,
    ):
        # Paths come exclusively from owned bindings, never from a client path.
        input_job, binding, _ = self._input_binding(owner, research_id, input_job_id, input_id)
        if verified_result is not None:
            if (
                verified_result["input_job_id"] != input_job_id
                or verified_result["value"]["input"]["input_id"] != input_id
                or verified_result["plan"]["research_id"] != research_id
            ):
                raise ConflictError("预测检查与同次读取的原输入不一致。")
            self.check_input_binding(verified_result["value"]["input"], binding["plan"])
        run_id = input_job.get("run_job_id")
        if kind == "prior":
            if result_handle is not None or content_result_id is not None:
                raise InvalidInputError(
                    "先验检查只绑定原输入；result_handle 和 content_result_id 必须为 null。"
                    '使用 JSON null，而不是字符串 "null"、空字符串或结果标识。'
                )
            if verified_result is None and not overview and edition is None:
                bound_input = self._read(
                    additive_service.read_input_view,
                    self._path(binding["directory"]),
                    expected_input_id=input_id,
                )
                self.check_input_binding(bound_input, binding["plan"])
            directory = self._path(binding["directory"]) / "predictive" / "prior"
        elif kind == "posterior":
            if not result_handle or not content_result_id:
                raise InvalidInputError(
                    "后验检查需要原结果；result_handle 和 content_result_id 必须同时提供。"
                )
            saved, run_binding, _, run_id = self._result_binding(
                owner, research_id, result_handle, input_id, content_result_id
            )
            if saved["input_job_id"] != input_job_id:
                raise ConflictError("后验检查与原输入不一致。")
            result_directory = self._path(run_binding["directory"])
            if verified_result is None and not overview and edition is None:
                bound_input = self._read(
                    additive_service.read_result_input,
                    self._path(run_binding["input_directory"]),
                    result_directory,
                    expected_input_id=input_id,
                    expected_result_id=content_result_id,
                )
                self.check_input_binding(bound_input, run_binding["plan"])
            elif verified_result is not None and (
                verified_result["id"] != result_handle
                or verified_result["run_id"] != run_id
                or verified_result["value"]["result_id"] != content_result_id
                or verified_result["plan"] != run_binding["plan"]
            ):
                raise ConflictError("预测检查与同次读取的原结果不一致。")
            directory = result_directory / "predictive" / "posterior"
        else:
            raise InvalidInputError("未知预测检查类型；kind 必须为 prior 或 posterior。")
        expected = dict(
            kind=kind,
            expected_input_id=input_id,
            expected_result_id=content_result_id,
        )
        if edition is not None:
            return self._read(predictive_service.read_predictive_edition, directory, edition,
                              kind, input_id, content_result_id)
        reader = predictive_service.read_saved_predictive
        if overview:
            from grammosaic.assistant.workflows.predictive_feedback import predictive_overview

            reader = predictive_service.read_predictive_overview
            expected["projection"] = predictive_overview
        status, value = self._read(reader, directory, **expected)
        if status == "not_performed" and run_id:
            run = self.job(owner, research_id, run_id)
            if run["input_job_id"] != input_job_id or run["input_id"] != input_id:
                raise ConflictError("预测检查与原输入不一致。")
            prediction = run.get("predictive")
            if prediction:
                progress = prediction[kind]
                if progress in {"running", "failed", "stopped"}:
                    status = progress
                elif progress == "available":
                    # Publication can finish between the file read and the job read.
                    status, value = self._read(
                        reader, directory, **expected
                    )
                    if status != "complete":
                        raise AssetChangedError("已完成的预测检查缺少原保存产物。")
                elif kind == "posterior" and run["status"] in {"queued", "running"}:
                    status = "not_ready"
        if overview and value is not None:
            from grammosaic.app.relationships.contracts import OwnedPredictiveOverview

            choices = value["value"]["report_figure_choices"]
            if result_handle:
                choices.pop("binding_note", None)
                choices.pop("input_job_id", None)
                choices.pop("input_id", None)
                choices["result_handle"] = result_handle
            else:
                choices.update(input_job_id=input_job_id, input_id=input_id)
            return OwnedPredictiveOverview(**value, status=status, input_job_id=input_job_id,
                input_id=input_id, result_handle=result_handle, content_result_id=content_result_id)
        return OwnedPredictiveReview(
            input_job_id=input_job_id,
            input_id=input_id,
            result_handle=result_handle,
            content_result_id=content_result_id,
            kind=kind,
            status=status,
            value=value,
        )
