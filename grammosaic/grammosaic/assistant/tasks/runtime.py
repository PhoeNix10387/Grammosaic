"""Process-local workers backed by durable tasks; restarting never replays paid work."""

import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from sqlalchemy.exc import OperationalError

from grammosaic import policy
from grammosaic.app.research.discussion_contracts import evidence_references
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.actions import (
    read_discussion,
    read_user_request,
    recover_actions,
    selection_request,
)
from grammosaic.assistant.tasks.code_continuation import recovery_reads
from grammosaic.assistant.tasks.context import (
    backend_research,
    read_assistant_operations,
    worker_context,
)
from grammosaic.assistant.tasks.execution import (
    DurableTools,
    LoggedClient,
    ResearchModelSlots,
    web_allowed,
)
from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.tasks.store import TaskResult, TaskStore, observe_journal
from grammosaic.assistant.tasks.surrogate_threads import (
    ResearchThreadBinding,
    ResearchThreadClaimRejected,
)
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.dispatcher import REUSABLE_READS, Invocation, ToolFailure, digest
from grammosaic.assistant.tools.handlers.actions import ACTION_TOOLS
from grammosaic.assistant.tools.native_bindings import direct_readers, opening_tools
from grammosaic.assistant.tools.types import supports_read
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.config import ResourceConfig
from grammosaic.errors import ConflictError, diagnostic
from grammosaic.platform.codex_cli import REASONING_EFFORT, CodexClient, ContinuousCodexClient
from grammosaic.platform.study_queue import StudyQueue
from grammosaic.research.source_locations import located_source
from grammosaic.research.task_admission import ACTIVE_TASK_STATES

RESEARCH_TASK_WORKERS = 4


class AssistantRuntime:
    def __init__(self, service, config: ResourceConfig, client_factory=None):
        from grammosaic.platform.codex_connections import CodexConnections
        from grammosaic.research.private_files import pin_cli

        self.store = TaskStore(service, config)
        self.cli_connections = CodexConnections(
            capacity=RESEARCH_TASK_WORKERS, pin=lambda rid: pin_cli(config, rid)
        )
        service.retire_cli = self.cli_connections.discard
        service.cancel_private_attempt = self.cancel
        self.model_slots = ResearchModelSlots(self.store.database)
        self.config = config
        self.client_factory = (
            client_factory if client_factory is not None else ContinuousCodexClient
        )
        self.turns = StudyQueue(RESEARCH_TASK_WORKERS, "research-task")
        self.warmup_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="retrieval-warmup")
        self.gpu = threading.Lock()
        self.retrieval = Retrieval(config, catalog=service.evidence)
        self.lock = threading.RLock()
        self.active = {}
        self.pending_failures = set()
        self.contexts = {}
        self.closing = False
        self.receipt_deadline = 0.0
        self._retrieval_warmup = None
        from grammosaic.assistant.tasks.code_continuation import install

        install(self)

    def start_retrieval_warmup(self):
        """Start once in this process, using the same resources and GPU queue as tools."""
        with self.lock:
            if self._retrieval_warmup is None:
                self._retrieval_warmup = self.warmup_pool.submit(self._warmup_retrieval)
            return self._retrieval_warmup

    def _warmup_retrieval(self):
        try:
            with self.gpu:
                self.retrieval.warmup()
            self.retrieval.warmup_library()
        except Exception:
            logging.getLogger(__name__).exception("Retrieval resource warmup failed")
            raise

    def submit(self, owner, research_id, task):
        if task["status"] != "queued":
            return
        if not policy.MULTI_AGENT_ENABLED and task.get("worker"):
            self.store.write(
                task["id"],
                task["generation"],
                "stopped",
                {"message": "独立助手任务已停用。"},
                status="stopped",
            )
            return
        key = (task["id"], task["generation"])
        with self.lock:
            if self.closing:
                return
            if key in self.active or key in self.pending_failures:
                return
            if link := task.get("interrupted_work"):
                original = self.contexts.get((link["task_id"], link["generation"]))
                if original and original.owner == owner and original.research_id == research_id:
                    wake = original.notify_question
                    if wake:
                        wake()
            try:
                future = self.turns.submit(research_id, self._execute, owner, research_id, task)
            except Exception as error:
                self._defer_failure(owner, research_id, key, error)
                raise
            self.active[key] = future

            def finished(done):
                with self.lock:
                    self.active.pop(key, None)
                    if not done.cancelled() and (error := done.exception()) is not None:
                        self._defer_failure(owner, research_id, key, error)

            future.add_done_callback(finished)

    def _defer_failure(self, owner, research_id, key, error):
        logging.getLogger(__name__).error(
            "Assistant worker failed for task %s generation %s (%s)", *key, diagnostic(error)
        )
        if retry := getattr(self.store.service, "completion_retry", None):
            # Keep only the attempt identity. A duplicate submission must not
            # replay work while the database still says queued or running.
            with self.lock:
                self.pending_failures.add(key)
            retry.defer(("assistant_failure", *key), self._record_failure, owner, research_id, key)

    def _record_failure(self, owner, research_id, key):
        from grammosaic.assistant.tasks.code_continuation import after_turn

        # A deleted task is no longer live. write rechecks generation and
        # status under the writer lock, including a success committed meanwhile.
        if self.store.live(*key) and self.store.write(
            *key, "error", {"message": "任务中断，未自动重复执行。请核对已有记录后继续。"},
            status="failed",
        ):
            after_turn(self, owner, research_id, *key)
        with self.lock:
            self.pending_failures.discard(key)

    def cancel(self, task_id, *, generation=None):
        with self.lock:
            for (identity, attempt), future in list(self.active.items()):
                if identity == task_id and (generation is None or attempt == generation):
                    future.cancel()
            for (identity, attempt), ctx in self.contexts.items():
                if identity == task_id and (generation is None or attempt == generation):
                    ctx.cancel()

    def close(self):
        with self.lock:
            # Allow the current metered request to leave a real receipt.
            if not self.closing:
                self.receipt_deadline = time.monotonic() + 12
            self.closing = True
            self.retrieval.stop_warmup()
            for ctx in self.contexts.values():
                ctx.cancel()
        self.turns.shutdown()
        self.cli_connections.close()
        self.warmup_pool.shutdown(wait=True, cancel_futures=True)
        self.retrieval.release()

    def _execute(self, owner, research_id, row, *, owns_slot=False):
        if self.closing:
            return
        key = row["id"], row["generation"]
        with self.lock:
            if key in self.pending_failures:
                if owns_slot:
                    raise RuntimeError("Earlier attempt awaits failure registration")
                return
        try:
            if row.get("worker") or owns_slot:
                if self.store.live(row["id"], row["generation"]):
                    with observe_journal(*key):
                        self._work(owner, research_id, row)
                return
            if link := row.get("interrupted_work"):
                parent = self.store.get(owner, research_id, link["task_id"])
                if parent["generation"] == link["generation"] and parent["status"] == "queued":
                    self._execute(owner, research_id, parent, owns_slot=True)
                while not self.closing and (
                    question := self._next_question(owner, research_id, link)
                ):
                    self._execute(owner, research_id, question, owns_slot=True)
            elif self.store.live(row["id"], row["generation"]):
                with observe_journal(*key):
                    self._work(owner, research_id, row)
        except Exception as exc:
            try:
                self.store.write(
                    *key, "error",
                    {"message": "准备未完成；可检查记录后继续。", "detail": str(exc)},
                    status="failed",
                )
            except Exception as error:
                # A foreground question may be running inside another turn's
                # Future. Record its own failure before unwinding that turn.
                if owns_slot:
                    self._defer_failure(owner, research_id, key, error)
                raise
        finally:
            # Even a failure preparing tools can unblock an earlier delivery.
            from grammosaic.assistant.tasks.code_continuation import after_turn

            after_turn(self, owner, research_id, *key)
            if policy.MULTI_AGENT_ENABLED:
                from grammosaic.assistant.tasks.worker_continuation import (
                    after_turn as worker_after_turn,
                )

                worker_after_turn(self, owner, research_id, *key)

    def _next_question(self, owner, research_id, link):
        from grammosaic.app.storage import TaskRow
        from grammosaic.assistant.tasks.store import task_output
        from grammosaic.research.task_admission import queued_question

        with self.store.database.session() as session:
            stmt = queued_question(research_id, link["task_id"], link["generation"])
            question = session.scalar(stmt.where(TaskRow.payload["owner"].as_string() == owner))
            return task_output(question) if question is not None else None

    def _serve_waiting_questions(self, owner, research_id, tools, ctx, question):
        from grammosaic.assistant.tasks.interjections import take_reply

        exchanges = []
        link = {"task_id": ctx.task_id, "generation": ctx.task_generation}
        while question:
            with self.lock:
                if self.closing:
                    break
            self._execute(owner, research_id, question, owns_slot=True)
            tools.check(ctx)
            exchange = take_reply(self.store, research_id, link, question)
            if exchange:
                exchanges.append(exchange)
            tools.check(ctx)
            question = self._next_question(owner, research_id, link)
        return exchanges

    def _save_result(
        self, tools, ctx, output, *, offer_repair=False, yield_to_question=False,
        stage_revision=None,
    ):
        tools.check(ctx)
        return self.store.write(
            ctx.task_id,
            ctx.task_generation,
            "result",
            TaskResult.model_validate(output).model_dump(),
            status=(
                "waiting_for_input"
                if output.get("status") == "needs_clarification"
                else "succeeded"
            ),
            reply_direction=ctx.reply_direction,
            issued=ctx.results,
            offer_repair=offer_repair,
            yield_to_question=yield_to_question,
            stage_revision=stage_revision,
        )

    def _work(self, owner, research_id, row):
        generation = row["generation"]
        key = (row["id"], generation)

        tools = None

        def emit(kind, data, *, thread_checkpoint=None):
            boundary = kind in {
                "model_started", "tool_started", "evidence_reused", "native_feedback",
            }
            accepted = self.store.write(
                row["id"], generation, kind, data,
                yield_to_question=bool(boundary and getattr(tools, "yield_to_question", False)),
                **({"thread_checkpoint": thread_checkpoint} if thread_checkpoint else {}),
            )
            if not accepted:
                self.store.late_audit(row["id"], generation, kind, data)
            return accepted

        if not self.store.write(
            row["id"], generation, "progress",
            {"text": "已收到请求，正在查看研究记录"}, status="running",
        ):
            return
        try:
            current = self.store.service.get(owner, research_id)
            tools = DurableTools(
                self, row, generation, emit,
                allow_web=self.config.web_available and web_allowed(
                    self.store.database, owner, research_id, row
                ),
            )
        except Exception as exc:
            self.store.write(
                row["id"],
                generation,
                "error",
                {"message": "证据服务不可用：" + str(exc)},
                status="failed",
            )
            return
        ctx = Invocation(
            owner,
            research_id,
            backend_research(row["input"]),
            task_id=row["id"],
            task_generation=generation,
            references=evidence_references(row.get("references", [])),
        )
        ctx.worker_scope = row.get("worker")
        # Version-compatible read artifacts are reusable, but writes are reconciled through
        # receipts.
        prior_tasks = [row]
        if row.get("parent_id") and row["parent_id"] != row["id"]:
            parent = self.store.inheritable_parent(owner, research_id, row)
            if parent and (not row.get("worker") or parent["worker"] == row["worker"]):
                prior_tasks.append(parent)
        excluded = ACTION_TOOLS | {
            "research.context",
            "research.memory",
            "research.record.read",
            "workspace.read",
            "evidence.sources",
            "evidence.page",
            "workspace.proposals.read",
            "data.assets",
        }
        possible = (set(tools.tools) | {"literature.web"}) - excluded
        # The resource snapshots belong to this invocation and stay pinned.
        versions_now = tools.resource_versions()
        for prior in prior_tasks:
            identity = prior["id"]
            artifacts = self.store.artifacts(owner, research_id, identity, reusable_tools=possible)
            inherited = []
            for ref, value in artifacts.items():
                # A continued task already owns these artifacts. Repeated historical copies
                # carry no new evidence and must not rewrite its partial progress.
                if ref in ctx.results:
                    continue
                reusable = True
                if (
                    value["tool"] == "workspace.proposal.create"
                    and value.get("status") == "ok"
                ):
                    from grammosaic.errors import NotFoundError

                    try:
                        proposal = tools.service.proposal(
                            owner, research_id, value["data"]["value"]["id"]
                        )
                    except NotFoundError:
                        reusable = False
                    else:
                        reusable = (
                            proposal == value["data"]["value"]
                            and proposal["status"] == "pending"
                            and proposal["kind"] == "measurements"
                        )
                        if reusable:
                            with tools.service.database.session() as session:
                                research = tools.service.owned(session, owner, research_id)
                                tools.service.validate_measurements(
                                    research, proposal["measurements"]
                                )
                versions = value.get("resource_versions", {})
                if (value["tool"] not in tools.tools and value["tool"] != "literature.web") or (
                    value["tool"] in REUSABLE_READS
                    and not (
                        value["tool"] == "literature.read"
                        and value.get("input", {}).get("source_ref")
                    )
                    and tools.read_versions(value["tool"], versions, value.get("data") or {})
                    != tools.read_versions(value["tool"], versions_now, value.get("data") or {})
                ):
                    reusable = False
                if reusable and value.get("status") == "ok":
                    ctx.results[ref] = value
                    ctx.trace.append({"arguments": value.get("input", {}), "result": value})
                    if identity != row["id"]:
                        inherited.append(ref)
            if not self.store.record_inherited_reads(
                row["id"], generation, identity, inherited
            ):
                tools.close()
                return
        from sqlalchemy import select, text

        from grammosaic.app.storage import PROPOSAL_START_FILTER, EventRow, ReceiptRecord

        with self.store.database.session() as session:
            for event in session.scalars(
                select(EventRow)
                .where(EventRow.task_id == row["id"], text(PROPOSAL_START_FILTER))
                .order_by(EventRow.id)
            ):
                data = event.payload.get("data", {})
                if event.payload["kind"] != "tool_started" or data.get("tool") not in {
                    "workspace.proposal.create",
                }:
                    continue
                args = data["arguments"]
                receipt = session.get(ReceiptRecord, (owner, args["operation_id"]))
                if receipt and receipt.result.get("research_id") == research_id:
                    payload = {"value": receipt.result}
                    ref = "result:" + digest([research_id, ctx.research, data["tool"], payload])
                    recovered = c.ToolResult(
                        input=args,
                        tool=data["tool"],
                        status="ok",
                        research_id=research_id,
                        result_ref=ref,
                        data=payload,
                    ).model_dump()
                    ctx.results[ref] = recovered
                    self.store.write(
                        row["id"],
                        generation,
                        "receipt_recovered",
                        {"result_ref": ref},
                        artifact=recovered,
                    )
        ctx.progress = len(ctx.results)
        with self.lock:
            self.contexts[key] = ctx
            if self.closing:
                ctx.cancel()
        try:
            tools.check(ctx)
            if not row.get("worker"):
                recover_actions(tools, ctx, row)
            from grammosaic.app.storage import TaskRow

            with self.store.database.session() as session:
                task = session.get(TaskRow, row["id"])
                payload = task.payload
                row = {**row, "session_context": payload["session_context"],
                       "user_message_event_id": payload.get("user_message_event_id"),
                       "reading_cleared": (payload.get("request") or {}).get("reading_cleared"),
                       "screen_focus_at_send": (payload.get("request") or {}).get("viewing")}
                if link := row.get("interrupted_work"):
                    from grammosaic.assistant.tasks.interjections import remaining_work

                    original = remaining_work(session, research_id, link)
                    if original is None:
                        row["interrupted_work"] = None
                    else:
                        from grammosaic.app.research.user_messages import bound_user_message

                        request = bound_user_message(session, original)
                        row["interrupted_question"] = (
                            request.text if request else original.payload["question"]
                        )
                context = payload["session_context"]
                if context["source"] == "host_continuation" and (
                    context.get("continuation_from") or {}
                ).get("reason") in {"continue", "background_work"}:
                    row["completed_code_runs"] = recovery_reads(session, task)
            # Direction and guidance are live shared content, alongside delegations.
            # Keep actual task inputs frozen; never rebind scientific results here.
            for field in ("question", "goal_origin", "requirements", "delegations", "version"):
                ctx.research[field] = current.get(field)
            output = asyncio.run(self._assist(tools, ctx, row, emit))
            if (
                output is not None
            ):  # A direction may already have been delivered in the live thread.
                self._save_result(tools, ctx, output)
        except ResearchThreadClaimRejected:
            # An invalid or duplicate executor cannot end another executor's attempt.
            return
        except Exception as exc:
            if self.closing and ctx.cancelled.is_set():
                # Startup retires this attempt and preserves the original request.
                return
            code = getattr(exc, "code", "no_progress" if "no_progress" in str(exc) else "failed")
            if isinstance(exc, OperationalError) and (
                getattr(exc.orig, "sqlite_errorcode", 0) & 0xFF
            ) in {SQLITE_BUSY, SQLITE_LOCKED}:
                code = "database_busy"
            self.store.write(
                row["id"],
                generation,
                "error",
                {
                    "message": "输入版本已变化，请重新发起任务。"
                    if code == "stale_version"
                    else "保存等待超时，数据库暂时繁忙。已有研究记录可查看，稍后可继续。"
                    if code == "database_busy"
                    else (
                        "模型服务拒绝访问当前模型。请联系管理员检查模型授权；"
                        "更改研究问题或重试不会解决权限问题。"
                    )
                    if code == "provider_access_denied"
                    else "模型服务凭据无效。请联系管理员更新凭据后继续，研究内容已保留。"
                    if code == "provider_authentication"
                    else "模型服务请求受限。研究记录已保存，请稍后重试。"
                    if code == "provider_rate_limit"
                    else "模型服务已达到用量上限。研究记录已保存，请在额度恢复后重试。"
                    if code == "provider_usage_limit"
                    else (
                        "模型服务的内容检查拒绝了本次请求，未说明具体是哪一段。"
                        "已保存的资料仍可查看。"
                    )
                    if code == "provider_content_refusal"
                    else "模型服务无法接受这次输入。已保存的资料仍可查看，请检查问题和所附资料。"
                    if code == "provider_invalid_prompt"
                    else "模型服务繁忙。研究记录已保存，请稍后重试。"
                    if code == "provider_overloaded"
                    else "重新连接后仍未发出请求。已有成果已保留，可稍后继续。"
                    if code in {"provider_connection", "provider_timeout"}
                    and (getattr(exc, "metrics", None) or {}).get("codex_not_sent") is True
                    else "连接中断，尚未确认是否完成。已有成果可查看，继续可能重复计入模型用量。"
                    if code == "provider_connection"
                    else "等待超时，尚未确认是否完成。已有成果可查看，继续可能重复计入模型用量。"
                    if code == "provider_timeout"
                    else "当前模型不可用。研究记录已保存，请联系管理员。"
                    if code == "model_unavailable"
                    else "原讨论的模型会话已无法接续。研究资料已保存，可重试并重新读取依据。"
                    if code == "conversation_not_found"
                    else "助手未返回可读答复，可重试。"
                    if code == "provider_empty_response"
                    else "助手持续返回空白，已停止这次回复。已保存的结果仍可查看，可从这里继续。"
                    if code == "provider_stalled_output"
                    else (
                        "解释步骤未完成；已取得的证据仍可查看，继续时将复用这些证据。"
                        if code == "no_progress"
                        else "模型接口未满足 JSON Schema 约定；已有证据已保留。这是接口兼容问题。"
                        if code in {"schema_incompatible", "provider_schema_violation"}
                        else (
                            "尚未确认上次操作是否成功。请先查看已保存的记录，系统不会自动重复操作。"
                        )
                        if code == "action_outcome_unknown"
                        else getattr(
                            exc, "message", "本次任务未完成，已保存读取记录，可检查后继续。"
                        )
                    ),
                    "diagnostic": str(exc),
                    "code": code,
                },
                status="stale" if code == "stale_version" else "failed",
            )
        finally:
            tools.close()
            with self.lock:
                self.contexts.pop(key, None)

    async def _assist(self, tools, ctx, row, emit):
        from grammosaic.research.private_files import cli_home, writing

        client = self.client_factory()
        if isinstance(client, CodexClient):
            scope = self.config.cli_scope or self.config.environment
            with writing(
                self.store.service, ctx.research_id, "codex-surrogate",
                f"cli-state/{scope}/researches", owner=ctx.owner,
            ):
                client.codex_home = cli_home(self.config, ctx.research_id)
                client.native_web = tools.web_provider == "codex"
                client.web_allowed = lambda: web_allowed(
                    self.store.database, ctx.owner, ctx.research_id, row
                )
                if type(client) is ContinuousCodexClient:
                    client.session = self.cli_connections.transport(ctx.owner, ctx.research_id)
                return await self._assist_with_client(client, tools, ctx, row, emit)
        return await self._assist_with_client(client, tools, ctx, row, emit)

    async def _assist_with_client(self, client, tools, ctx, row, emit):
        from grammosaic.research.private_files import private_directory

        logged = LoggedClient(
            client,
            emit,
            ctx.cancelled,
            slots=self.model_slots if getattr(client, "metered", False) is True else None,
            receipt_deadline=(lambda: self.receipt_deadline)
            if getattr(client, "metered", False) is True
            else None,
            research_id=ctx.research_id,
        )
        try:
            bind_research_thread = getattr(client, "bind_research_thread", None)
            if callable(bind_research_thread):
                logged.thread = ResearchThreadBinding(
                    self.store.database, ctx.owner, ctx.research_id, row["id"], row["generation"],
                    cwd=private_directory(
                        self.config.runtime_root, "codex-surrogate", ctx.research_id,
                    ),
                )
                bind_research_thread(logged.thread)
            if row.get("worker"):
                return await self._assist_worker(tools, ctx, row, emit, logged)
            from grammosaic.assistant.tasks import reviewers

            saved_draft = reviewers.recover_report(self, ctx)
            report_resume = saved_draft if policy.MULTI_AGENT_ENABLED else None
            draft_delivery = saved_draft["report_id"] if saved_draft else None
            if report_resume:
                report_id = report_resume["report_id"]
                if report_resume.get("publish"):
                    draft_delivery = report_id
                worker_ids = reviewers.request_report(self, ctx, report_id)
                review_statuses = [
                    self.store.get(ctx.owner, ctx.research_id, identity)
                    for identity in worker_ids
                ]
                if any(worker["status"] in ACTIVE_TASK_STATES for worker in review_statuses):
                    return reviewers.wait_for_report(report_id, worker_ids)
                report_resume = {
                    "report": {
                        "tool": "workspace.report.read",
                        "arguments": {"report_id": report_id, "reading": "body"},
                    },
                    "reviews": [
                        {
                            "status": worker["status"],
                            "read": {
                                "tool": "research.worker.read",
                                "arguments": {"worker_id": worker["id"]},
                            },
                        }
                        for worker in review_statuses
                    ],
                    "instruction": (
                        "Read this report's rendered body and the returned reviews. Reuse saved "
                        "scientific work and address consequential concerns within the original "
                        "request. Record actual treatment with research.review.resolve and an "
                        "effective linked record. A failed review may be explicitly retried "
                        "when needed. "
                        + (
                            "For report delivery, apply needed edits to the draft and publish the "
                            "same report_id if it still holds. An unresolved failure leaves the "
                            "draft available."
                            if draft_delivery
                            else "Return the review outcome at the requested scope."
                        )
                    ),
                }
            review_delivery = None
            if row.get("origin") == "host_continuation":
                from grammosaic.app.storage import TaskRow

                with self.store.database.session() as session:
                    review_delivery = session.get(TaskRow, row["id"]).payload.get(
                        "interpretation_review_id"
                    )
                if review_delivery and not policy.MULTI_AGENT_ENABLED:
                    return {
                        "text": "独立审阅已停用。",
                        "status": "answered",
                        "disposition": "answer",
                    }
            request = None if review_delivery else read_user_request(tools, ctx)
            from grammosaic.assistant.tasks.session import recent_history

            local_request = request is not None and not any(
                (
                    row.get("delegation_id"),
                    row.get("delegated_request"),
                    saved_draft,
                    row.get("background_delivery"),
                )
            )
            open_state = getattr(client, "open_prompt_state", None)
            prompt_state = open_state() if callable(open_state) else None
            if prompt_state and prompt_state.get("page_grants"):
                from grammosaic.research import page_images

                if not page_images.current(
                    tools.service.database, ctx.research_id, prompt_state["page_grants"]
                ):
                    client.restart_missing_thread()
                    prompt_state = {}
            if prompt_state is not None and self.config.cli_tool_exchange == "stepped":
                from grammosaic.assistant.tasks.page_delivery import PageDelivery

                logged.pages = tools.pages = PageDelivery(
                    tools.service, ctx, getattr(client, "web_allowed", None),
                )
            continuing_thread = bool(prompt_state)

            def read_history():
                return recent_history(
                    tools.service, ctx.owner, ctx.research_id, ctx.task_id,
                    index_errors=local_request, branch_only=prompt_state is not None,
                )

            history = [] if report_resume or continuing_thread else read_history()
            focused_request = local_request and bool(
                continuing_thread or history or row.get("references")
                or row.get("screen_focus_at_send")
                or row.get("inquiry_id") or row["session_context"].get("previous_subject")
            )
            if not focused_request:
                context = tools.call(ctx, "research.context", {})
                if context.status == "error":
                    raise ToolFailure(context.error.code, context.error.user_message)
            if request is not None:
                text = request.text
            else:
                from grammosaic.app.storage import TaskRow
                from grammosaic.assistant.tasks.session import current_turn_text

                with self.store.database.session() as session:
                    text = current_turn_text(session, session.get(TaskRow, row["id"]))
            state = None
            actions = getattr(tools.service, "actions", None)
            if actions is not None:
                state = read_assistant_operations(tools, ctx)
            if (
                request is None
                and not review_delivery
                and not report_resume
                and not row.get("background_delivery")
            ):
                text = selection_request(state or {}, row["id"], ctx.research["question"]) or text
            discussion = None if report_resume else read_discussion(tools, ctx)
            reads = (
                discussion if isinstance(discussion, list) else [discussion] if discussion else []
            )
            for observed in reads:
                self.store.write(
                    row["id"],
                    row["generation"],
                    "reference_read",
                    {"result_ref": observed["result_ref"]},
                    artifact=observed,
                )
            registry = SkillRegistry()
            delegation = next(
                (
                    item
                    for item in ctx.research.get("delegations", [])
                    if item["id"] == row.get("delegation_id")
                ),
                None,
            )
            from grammosaic.assistant.tasks.autoresearch import permitted

            allowed = permitted(tools.tools, delegation)
            if review_delivery:
                allowed = {
                    name
                    for name in allowed
                    if supports_read(tools.tools[name])
                    or name
                    in {
                        "research.record.save",
                        "research.review.resolve",
                        "workspace.activity.update",
                    }
                }
            research_delegation = delegation is not None
            tools.research_delegation = research_delegation
            background_delivery = bool(row.get("background_delivery") and not research_delegation)
            if background_delivery:
                from grammosaic.assistant.tasks.autoresearch import background_report_request

                report_request = background_report_request(tools.service, ctx)
                allowed = {
                    name
                    for name in allowed
                    if supports_read(tools.tools[name])
                    or name == "research.ask"
                    or name == "workspace.activity.update"
                    or (name == "workspace.report.generate" and report_request is not None)
                }
            if report_resume:
                allowed = {
                    name
                    for name in permitted(tools.tools, delegation)
                    if supports_read(tools.tools[name])
                    or name in {
                        "research.ask",
                        "research.record.save",
                        "research.review.request",
                        "research.review.resolve",
                        "workspace.activity.update",
                        "workspace.report.generate",
                    }
                }
                tools.report_review_resume = True
            needs_confirmation = any(
                run.get("requires_confirmation") for run in row.get("completed_code_runs", [])
            )
            if needs_confirmation:
                # A notice can explain confirmed siblings, never retry an
                # uncertain computation on behalf of the researcher.
                allowed = set(allowed) - {"code.execute"}
            if logged.pages is None:
                allowed = set(allowed) - {"evidence.page"}
            tools.workspace_reads_only = bool(
                background_delivery or review_delivery or report_resume
            )
            screen_focus = row.get("screen_focus_at_send") if focused_request else None
            references = ctx.references or ([screen_focus] if screen_focus else [])
            initial = set(opening_tools(allowed, references))
            if (
                len(ctx.references) < len(row.get("references", []))
                or row["session_context"].get("parent_turn")
            ):
                initial.add("workspace.activity.source")
            if history or continuing_thread:
                initial.add("research.history")
            if saved_draft:
                initial.add("workspace.report.read")
            requirements = TaskRequirements(
                requested_output=row.get("requested_output"),
                background_delivery=bool(background_delivery or review_delivery or report_resume),
                allowed_tools=sorted(initial & allowed),
                discoverable_tools=sorted(allowed),
            )
            driver = ResearchAgent(
                tools, ctx, requirements, skills=registry,
                thread_addresses=(prompt_state or {}).get("addresses"),
            )
            if logged.pages is not None:
                logged.pages.encode = driver.handles.encode
            if prompt_state is not None:
                from grammosaic.assistant.workflows.hosted_prompt import hosted_conversation

                driver.open_conversation = hosted_conversation(
                    prompt_state, client.save_prompt_state, driver.handles,
                    restart_thread=client.restart_missing_thread, read_branch=read_history,
                    native=(
                        type(client) is ContinuousCodexClient
                        and self.config.cli_tool_exchange == "native"
                    ),
                )
            driver.reference_kinds = {ref["kind"] for ref in references}
            driver.interrupted_work = row.get("interrupted_work")
            driver.user_event_id = row.get("user_message_event_id")
            driver.draft_delivery = draft_delivery
            if (
                requirements.requested_output == "report" or saved_draft or report_resume
            ) and "workspace.report.generate" in allowed:
                from grammosaic.assistant.tools.capability_routes import (
                    REPORT_DRAFT,
                    REPORT_EDITION,
                )

                report_group = REPORT_EDITION if saved_draft or report_resume else REPORT_DRAFT
                driver.open_tools(["workspace.report.generate"], groups=[report_group])
            driver.review_delivery_id = review_delivery
            driver.emit = emit
            driver.on_skill_load = lambda value: emit(
                "skill_loaded", {k: value[k] for k in ("id", "version", "sha256", "part")}
            )
            if research_delegation:
                from grammosaic.assistant.tasks.autoresearch import frame as autoresearch_frame

                automatic_frame = autoresearch_frame(delegation)
                driver.activate("research", "entry")
                driver.activate("research", "delegation")
            frame = worker_context(ctx, row, text, request, state, reads)
            if row.get("completed_code_runs"):
                frame["completed_code_runs"] = row["completed_code_runs"]
                if needs_confirmation:
                    frame["execution_recovery"] = (
                        "Explain verified results now. For runs marked requires_confirmation, "
                        "report what is still unknown and leave any rerun to the researcher."
                    )
                elif (row["session_context"].get("continuation_from") or {}).get(
                    "reason"
                ) == "continue":
                    frame["execution_recovery"] = (
                        "Use these saved runs from the interrupted request. Read the originals "
                        "and resume unfinished work without repeating completed calculations."
                    )
            if not row.get("worker"):
                frame["source_access"] = {
                    "provider_web_tools": bool(getattr(client, "native_web", False)),
                    **({"save_public_text": "web.fetch"} if "web.fetch" in allowed else {}),
                    **(
                        {"import_public_data": "web.import_data"}
                        if "web.import_data" in allowed else {}
                    ),
                    "code_network": False,
                    "local_sources": {
                        purpose: operation for purpose, operation in (
                            ("database chapters and codebooks", "variables.source"),
                            ("library", "literature.read"),
                            ("uploads", "research.files"),
                            ("saved readings", "evidence.sources"),
                        ) if operation in allowed
                    },
                }
            if requirements.requested_output == "report":
                frame["requested_output"] = (
                    "Publish a research report in the workbench and hand it over in chat."
                )
                driver.activate("reporting", "entry")
            if saved_draft and not report_resume:
                frame["saved_report_draft"] = {
                    "report_id": draft_delivery,
                    "instruction": (
                        "Resume the original request from this draft. Read the rendered body, "
                        "revise if needed, and publish the checked edition when requested."
                    ),
                }
            if report_resume:
                frame["report_review_resume"] = report_resume
                driver.activate("reporting", "entry")
            if link := row.get("interrupted_work"):
                agreement = driver.interrupted_delegation()
                frame["interrupted_work"] = {
                    **link, "original_request": row["interrupted_question"],
                    **({"mandate": {
                        key: agreement[key]
                        for key in ("request", "requested_outputs", "change_source")
                        if key in agreement
                    }} if agreement else {}),
                    "instruction": "Answer this follow-up first. Use "
                    "finish.interrupted_work_disposition when this reply delivers the outstanding "
                    "original request (fulfilled), or the researcher replaces or withdraws it. "
                    "Plain text answers continue the original work.",
                }
            else:
                original = {"task_id": ctx.task_id, "generation": ctx.task_generation}

                async def yield_slot(conversation):
                    question = self._next_question(ctx.owner, ctx.research_id, original)
                    if question is None:
                        return False
                    release = getattr(client, "release_for_interjection", None)
                    if release:
                        if getattr(conversation, "native", None):
                            await conversation.native.interrupt()
                        lent = client.thread_id
                        client.save_prompt_state({
                            **conversation.surface.state,
                            "addresses": driver.handles.thread_addresses(),
                        })
                        await release()
                    exchanges = await asyncio.to_thread(
                        self._serve_waiting_questions,
                        ctx.owner,
                        ctx.research_id,
                        tools,
                        ctx,
                        question,
                    )
                    if release:
                        cursor = client.refresh_after_interjection() or {}
                        conversation.surface.state = cursor
                        driver.handles.restore_addresses(cursor.get("addresses", {}))
                        if lent and lent == client.thread_id and not cursor.get("compacted"):
                            conversation.surface.shared_replies.update(
                                item["task_id"] for item in exchanges if item.get("reply_read")
                            )
                        else:
                            conversation.surface.shared_replies.clear()
                    if exchanges:
                        resume = conversation.surface.frame.setdefault("resume_original_work", {
                            "original_request": text, "answered_followups": [],
                            "instruction": "Resume the remaining original work using these "
                            "intervening replies and the saved operation receipts.",
                        })
                        resume["answered_followups"].extend(exchanges)
                    return bool(exchanges)

                driver.before_reading_step = yield_slot
            if report_resume:
                frame["background_delivery_scope"] = (
                    "Continue the original report request using the saved document "
                    "and independent opinions. Read or document treatment within that scope."
                )
            elif background_delivery:
                frame["background_delivery_scope"] = (
                    "Read the original saved work. If permitted, save a stage document within "
                    "the original user's request with workspace.report.generate "
                    "with complete=false, then read and publish that document with complete=true. "
                    "This continuation does not authorize new calculations, material changes, "
                    "or completion of a research mandate."
                )
            if research_delegation:
                frame["autoresearch"] = automatic_frame
            from grammosaic.assistant.tasks.followup import ordinary_turn
            from grammosaic.assistant.tasks.object_readings import (
                bind_previous_tables,
                bind_screen_selection,
                object_readings,
            )

            if focused_request and ordinary_turn(frame):
                frame["_user_followup"] = True
                frame["_followup_parent"] = row.get("parent_id")
                readings = object_readings(tools.service, ctx, screen_focus)
                if located := bind_screen_selection(ctx, screen_focus, readings):
                    self.store.write(
                        row["id"], row["generation"], "reference_read",
                        {"result_ref": located["result_ref"], "source": "screen"},
                        artifact=located,
                    )
                    driver.handles.register(located)
                if prior := frame.get("previous_subject"):
                    table_refs = {}
                    for index, located in bind_previous_tables(ctx, prior):
                        self.store.write(
                            row["id"], row["generation"], "reference_read",
                            {"result_ref": located["result_ref"], "source": "previous_subject"},
                            artifact=located,
                        )
                        driver.handles.register(located)
                        table_refs[index] = located["result_ref"] + "#/data/value/request"
                    if table_refs:
                        frame["previous_subject"] = {**prior, "_table_refs": table_refs}
                if readings:
                    frame["object_readings"] = readings
                    driver.discussion_objects.update(
                        r["kind"] for r in readings if r.get("status") != "unavailable"
                    )
                if any(
                    entry.get("common_samples") or entry.get("selected_passages")
                    for entry in history
                ):
                    from grammosaic.assistant.tasks.followup import conversation_index

                    _, adjacent_turns, _ = conversation_index(
                        history, row.get("parent_id"), [r.get("request", r) for r in references]
                    )
                    readers = direct_readers(allowed, adjacent_turns)
                    if "exploration.sample" in readers:
                        driver.discussion_objects.add("common_sample")
                    if "literature.read" in readers:
                        driver.discussion_objects.add("literature")
                    driver.open_tools(readers)
            driver.open_tools(direct_readers(
                allowed,
                frame.get("references"),
                frame.get("requested_reads"),
                frame.get("object_readings"),
                frame.get("completed_code_runs"),
                frame.get("report_review_resume"),
                frame.get("autoresearch"),
                (frame.get("delegated_request") or {}).get("references"),
            ))
            named_measurements = tools.evidence.mentioned_ids(text)
            if named_measurements and "variables.read" in allowed:
                driver.open_tools(["variables.read"])
            if frame.get("_user_followup"):
                frame["current_measurements"] = sorted(named_measurements)
            named_measurements.update(
                card["measurement"]["id"]
                for event in history
                for card in event.get("candidates", [])
            )
            frame["named_measurements"] = (
                frame["current_measurements"] if frame.get("_user_followup")
                else sorted(named_measurements)
            )
            driver.handles.register_history(history)
            frame = driver.handles.encode(frame)

            def reply(result):
                return {
                    **{
                        key: value
                        for key, value in result.items()
                        if key in TaskResult.model_fields
                    },
                    "sources": [
                        source
                        for value in ctx.results.values()
                        if (source := located_source(value))
                    ],
                    "proposals": [
                        value["data"]["value"]
                        for value in ctx.results.values()
                        if value["tool"] == "workspace.proposal.create"
                        and value.get("status") == "ok"
                    ],
                }

            tools.yield_to_question = driver.before_reading_step is not None
            driver.save_reply = lambda result, repair: self._save_result(
                tools, ctx, reply(result), offer_repair=repair,
                yield_to_question=tools.yield_to_question,
                stage_revision=result.get("stage_revision"),
            )
            result = await driver.run(
                logged,
                frame,
                user_turn=row.get("origin") in {"initial_question", "user"},
                initial_actions=state,
                history=[
                    {
                        **driver.handles.encode(
                            {
                                key: value
                                for key, value in item.items()
                                if key != "native_web_output"
                            }
                        ),
                        **(
                            {"native_web_output": item["native_web_output"]}
                            if "native_web_output" in item
                            else {}
                        ),
                    }
                    for item in history
                ],
                thinking=REASONING_EFFORT,
            )
            if result is not None:
                # A dropped connection during client teardown must not discard
                # the accepted answer or leave a second explanation to deliver.
                self._save_result(
                    tools, ctx, reply(result), stage_revision=result.get("stage_revision")
                )
            return None
        finally:
            if (
                type(client) is ContinuousCodexClient and not self.closing
                and not ctx.cancelled.is_set() and getattr(client, "thread_id", None)
            ):
                await client.session.release(client.thread_id)
            else:
                await client.close()

    async def _assist_worker(self, tools, ctx, row, emit, logged):
        """Use the native domain loop with a fresh, explicitly bounded context."""
        from grammosaic.assistant.tasks.context import bounded_worker_context
        from grammosaic.assistant.tasks.reviewers import compact_evidence
        from grammosaic.assistant.tools.worker_scope import allowed_worker_tools, stage_tools

        scope = row["worker"]
        allowed = set(scope["allowed_tools"]) & set(
            allowed_worker_tools(tools.tools, scope["allow_computation"])
        )
        allowed = stage_tools(scope, allowed)
        tools.worker_allowed_tools = allowed
        requirements = TaskRequirements(
            background_delivery=True,
            allowed_tools=opening_tools(allowed, ctx.references),
            discoverable_tools=sorted(allowed),
        )
        driver = ResearchAgent(tools, ctx, requirements, skills=SkillRegistry())
        driver.emit = emit
        driver.on_skill_load = lambda value: emit(
            "skill_loaded", {key: value[key] for key in ("id", "version", "sha256", "part")}
        )
        driver.activate("research", "worker")
        reads = read_discussion(tools, ctx)
        for observed in reads:
            self.store.write(
                row["id"],
                row["generation"],
                "reference_read",
                {"result_ref": observed["result_ref"]},
                artifact=observed,
            )
        frame = bounded_worker_context(ctx, row, reads)
        if row.get("completed_code_runs"):
            frame["completed_code_runs"] = row["completed_code_runs"]
        if scope.get("review"):
            # Resolve the stage's actual source readers, never tools mentioned in
            # a scientific observation, a previous request or an author's text.
            frame = compact_evidence(frame)
        driver.open_tools(direct_readers(
            allowed, frame.get("requested_reads"), frame.get("completed_code_runs"),
            frame.get("scientific_facts"), frame.get("evidence_directory"),
        ))
        result = await driver.run(
            logged,
            driver.handles.encode(frame),
            history=[],
            thinking=REASONING_EFFORT,
        )
        if scope.get("review") and result.get("disposition") != "blocked":
            initial = result["worker_output"]
            if not emit("reviewer_initial", initial):
                raise ConflictError("Review stopped before its second reading")
            # A second fresh native loop sees concise first observations and the
            # author's saved explanations, not a transcript of hidden reasoning.
            from grammosaic.assistant.tasks.reviewers import author_context

            current_author = author_context(self, ctx, scope["review"])
            ctx.worker_scope = {
                **scope,
                "review_stage": "informed",
                "informed_evidence_refs": [
                    item["reference"] for item in current_author["evidence"] if "read" in item
                ],
            }
            allowed = stage_tools(
                ctx.worker_scope,
                set(scope["allowed_tools"]) & allowed_worker_tools(tools.tools, False),
            )
            requirements = TaskRequirements(
                background_delivery=True,
                allowed_tools=opening_tools(allowed, ctx.references),
                discoverable_tools=sorted(allowed),
            )
            driver = ResearchAgent(tools, ctx, requirements, skills=SkillRegistry())
            driver.emit = emit
            driver.activate("research", "worker")
            frame = {
                **frame,
                "review_stage": "informed",
                "initial_observations": initial,
                "coordinator_reasoning": current_author.pop("reasoning"),
                "current_author_basis": current_author,
                "instructions": "Reassess your initial concerns against the author's "
                "current saved choices, handled concerns and evidence. The original "
                "scientific facts and initial observations retain their original identity; "
                "current_author_basis identifies changed, replaced or removed nodes. "
                "New context does not extend the original review coverage. "
                "When documents are listed, read each exact saved report body through its "
                "provided reader. Assess whether its actual claims, figures and conclusions "
                "follow from the evidence you inspected. Include supplied knowledge and expert "
                "choices when assessing how background, interpretation and conclusion relate "
                "to the actual analysis. A closure record or the author's "
                "summary is not the report. Distinguish a computational failure, an unread "
                "check and an adverse scientific diagnostic; state the consequence for the "
                "claim rather than requiring every possible test. Use original evidence "
                "and current readers for status, not a historical running receipt. "
                "Withdraw already answered or mistaken "
                "objections. Return only consequential remaining review_concerns, with "
                "basis, possible_answer_change and minimal_remedy. No issue is a valid "
                "outcome. Do not require additional fits or unanimous agreement.",
            }
            frame = compact_evidence(frame)
            driver.open_tools(direct_readers(
                allowed, frame.get("scientific_facts"), frame.get("current_author_basis"),
                frame["evidence_directory"],
            ))
            result = await driver.run(
                logged,
                driver.handles.encode(frame),
                history=[],
                thinking=REASONING_EFFORT,
            )
            documents = {item["report_id"] for item in current_author["documents"]}
            read_documents = {
                value["input"]["report_id"]
                for value in ctx.results.values()
                if value.get("tool") == "workspace.report.read"
                and value.get("status") == "ok"
                and value.get("input", {}).get("reading", "body") in {"body", "details", "html"}
            }
            if missing := documents - read_documents:
                # A completed opinion without reading its document is an incomplete
                # assignment, not scientific approval or a reason to spin the model loop.
                output = dict(result["worker_output"])
                output["limitations"] = [
                    *output.get("limitations", []),
                    "Actual saved report body was not read: " + ", ".join(sorted(missing)),
                ]
                result = {**result, "disposition": "blocked", "worker_output": output}
        # Workers deliver opinions through worker_output. Report.proposals contains
        # references, while persisted TaskResult.proposals contains committed objects.
        output = {
            key: value
            for key, value in result.items()
            if key in TaskResult.model_fields and key != "proposals"
        }
        output["sources"] = [
            source for value in ctx.results.values() if (source := located_source(value))
        ]
        return output
