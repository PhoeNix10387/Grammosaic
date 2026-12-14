"""Process-local workers backed by durable tasks; restarting never replays paid work."""

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from sqlalchemy.exc import OperationalError

from grammosaic import assistant
from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.actions import (
    read_discussion,
    read_user_request,
    recover_actions,
    selection_request,
)
from grammosaic.assistant.tasks.code_continuation import completed_run_reads
from grammosaic.assistant.tasks.context import (
    backend_research,
    read_assistant_operations,
    reference_directory,
    worker_context,
)
from grammosaic.assistant.tasks.execution import DurableTools, Journal, LoggedClient
from grammosaic.assistant.tasks.retrieval import Retrieval
from grammosaic.assistant.tasks.store import ACTIVE, TaskResult, TaskStore, located_source
from grammosaic.assistant.tasks.surrogate_threads import (
    ResearchThreadBinding,
    ResearchThreadClaimRejected,
)
from grammosaic.assistant.tools import contracts as c
from grammosaic.assistant.tools.dispatcher import REUSABLE_READS, Invocation, ToolFailure, digest
from grammosaic.assistant.tools.handlers.actions import ACTION_TOOLS, ActionHandoff
from grammosaic.assistant.tools.handlers.frozen_reviews import (
    FROZEN_REVIEW_READS,
)
from grammosaic.assistant.tools.native_bindings import direct_readers, opening_tools
from grammosaic.assistant.tools.types import supports_read
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.config import ResourceConfig
from grammosaic.errors import ConflictError
from grammosaic.platform.codex_cli import REASONING_EFFORT, CodexClient, ContinuousCodexClient
from grammosaic.platform.model_requests import MODEL_INPUT_LIMIT_MESSAGE

RESEARCH_TASK_WORKERS = 4


class AssistantRuntime:
    def __init__(self, service, config: ResourceConfig, client_factory=None):
        self.store = TaskStore(service, config)
        self.usage = self.store.usage
        self.config = config
        self.client_factory = client_factory if client_factory is not None else ContinuousCodexClient
        if isinstance(self.client_factory, type) and issubclass(self.client_factory, CodexClient):
            self.usage.provider = "codex"
        self.pool = ThreadPoolExecutor(max_workers=RESEARCH_TASK_WORKERS, thread_name_prefix="research-task")
        self.gpu = threading.Lock()
        self.retrieval = Retrieval(config, catalog=service.evidence)
        self.lock = threading.RLock()
        self.active = {}
        self.contexts = {}
        self.research_locks = {}
        self.closing = False
        self._retrieval_warmup = None
        from grammosaic.assistant.tasks.code_continuation import install

        install(self)

    def start_retrieval_warmup(self):
        """Start once in this process, using the same resources and GPU queue as tools."""
        with self.lock:
            if self._retrieval_warmup is None:
                self._retrieval_warmup = self.pool.submit(self._warmup_retrieval)
            return self._retrieval_warmup

    def _warmup_retrieval(self):
        try:
            with self.gpu:
                self.retrieval.warmup()
        except Exception:
            logging.getLogger(__name__).exception("Retrieval resource warmup failed")
            raise

    def submit(self, owner, research_id, task):
        if task["status"] != "queued":
            return
        if not assistant.MULTI_AGENT_ENABLED and task.get("worker"):
            self.store.write(task["id"], task["generation"], "stopped", {"message": "独立助手任务已停用。"}, status="stopped")
            return
        key = (task["id"], task["generation"])
        with self.lock:
            if self.closing:
                return
            self.active = {k: f for k, f in self.active.items() if not f.done()}
            if key in self.active:
                return
            self.active[key] = self.pool.submit(self._execute, owner, research_id, task)

    def cancel(self, task_id, *, generation=None):
        with self.lock:
            for (identity, attempt), ctx in self.contexts.items():
                if identity == task_id and (generation is None or attempt == generation):
                    ctx.cancel()

    def close(self):
        with self.lock:
            self.closing = True
            for ctx in self.contexts.values():
                ctx.cancel()
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.store.close_poll_reader()

    def _execute(self, owner, research_id, row, *, owns_slot=False):
        try:
            if row.get("worker") or owns_slot:
                if self.store.live(row["id"], row["generation"]):
                    self._work(owner, research_id, row)
                return
            with self.lock:
                serial = self.research_locks.setdefault(research_id, threading.Lock())
            with serial:
                if link := row.get("interrupted_work"):
                    parent = self.store.get(owner, research_id, link["task_id"])
                    if parent["generation"] == link["generation"] and parent["status"] == "queued":
                        self._execute(owner, research_id, parent, owns_slot=True)
                    while question := self._next_question(owner, research_id, link):
                        self._execute(owner, research_id, question, owns_slot=True)
                elif self.store.live(row["id"], row["generation"]):
                    self._work(owner, research_id, row)
        except Exception as exc:
            self.store.write(
                row["id"],
                row["generation"],
                "error",
                {"message": "准备未完成；可检查记录后继续。", "detail": str(exc)},
                status="failed",
            )
        finally:
            if assistant.MULTI_AGENT_ENABLED and row.get("worker"):
                from grammosaic.assistant.tasks.worker_continuation import after_turn

                after_turn(self, owner, research_id, row["id"], row["generation"])

    def _next_question(self, owner, research_id, link, *, fit_reader=False):
        from sqlalchemy import and_, or_, select

        from grammosaic.app.storage import TaskRow
        from grammosaic.assistant.tasks.store import task_output

        with self.store.database.session() as session:
            relation = TaskRow.payload["interrupted_work"]
            stmt = select(TaskRow).where(
                TaskRow.research_id == research_id,
                TaskRow.status == "queued",
                TaskRow.payload["owner"].as_string() == owner,
                TaskRow.payload["origin"].as_string() == "user",
            )
            target = and_(
                relation["task_id"].as_string() == link["task_id"],
                relation["generation"].as_integer() == link["generation"],
            )
            if fit_reader:
                target = or_(target, relation["task_id"].as_string().is_(None))
            stmt = stmt.where(target).order_by(
                TaskRow.payload["session_context"]["through_event"].as_integer()
            )
            question = session.scalar(stmt.limit(1))
            return task_output(question) if question is not None else None

    def _serve_waiting_questions(self, owner, research_id, tools, ctx, question, *, fit_reader):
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
            question = self._next_question(owner, research_id, link, fit_reader=fit_reader)
        return exchanges

    def _save_result(self, tools, ctx, output, *, offer_repair=False):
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
            explained_fit=ctx.explained_fit,
            reply_direction=ctx.reply_direction,
            issued=ctx.results,
            offer_repair=offer_repair,
        )

    def _work(self, owner, research_id, row):
        generation = row["generation"]
        key = (row["id"], generation)

        def emit(kind, data):
            accepted = self.store.write(row["id"], generation, kind, data)
            if not accepted:
                self.store.late_audit(row["id"], generation, kind, data)
            return accepted

        if not self.store.write(
            row["id"], generation, "progress", {"text": "查看研究记录"}, status="running"
        ):
            return
        try:
            # Retry and recovery can reuse an old scientific input. The permission
            # for a new execution always comes from the current research instead.
            current = self.store.service.get(owner, research_id)
            tools = DurableTools(
                self, row, generation, emit, allow_web=current.get("web_search_enabled") is True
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
            references=row.get("references", []),
        )
        ctx.worker_scope = row.get("worker")
        # Version-compatible read artifacts are reusable, but writes are reconciled through
        # receipts.
        prior_tasks = (
            [self.store.get(owner, research_id, row["parent_id"])] if row.get("parent_id") else []
        )
        if row.get("worker"):
            prior_tasks = [prior for prior in prior_tasks if prior.get("worker") == row["worker"]]
        excluded = ACTION_TOOLS | FROZEN_REVIEW_READS | {
            "research.context", "research.memory", "research.record.read", "workspace.read",
            "evidence.sources",
            "workspace.plan.read", "workspace.proposals.read", "analysis.predictive",
            "data.assets", "analysis.binary_defaults", "analysis.plan", "analysis.input",
            "analysis.result", "analysis.family_options", "analysis.family_comparison",
            "analysis.measurement", "analysis.contributions", "analysis.location",
        }
        possible = (set(tools.tools) | {"literature.web"}) - excluded
        prior_tasks = [row] + [task for task in prior_tasks if task["id"] != row["id"]]
        for prior in prior_tasks:
            identity = prior["id"]
            same = prior["input"]["evidence"] == row["input"]["evidence"]
            allowed = possible if same else {
                name for name in possible if name.startswith(("variables.", "literature."))
            }
            artifacts = self.store.artifacts(owner, research_id, identity, reusable_tools=allowed)
            inherited = []
            for ref, value in artifacts.items():
                # A continued task already owns these artifacts. Repeated historical copies
                # carry no new evidence and must not rewrite its partial progress.
                if ref in ctx.results:
                    continue
                reusable = True
                if (
                    value["tool"] == "workspace.proposal.create"
                    and same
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
                    and tools.read_versions(value["tool"], versions)
                    != tools.read_versions(value["tool"], tools.resource_versions())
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
                select(EventRow).where(EventRow.task_id == row["id"], text(PROPOSAL_START_FILTER)).order_by(EventRow.id)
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
                        evidence=ctx.research["evidence"],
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
                payload = session.get(TaskRow, row["id"]).payload
                row = {**row, "session_context": payload["session_context"],
                       "screen_focus_at_send": (payload.get("request") or {}).get("viewing")}
                if link := row.get("interrupted_work"):
                    from grammosaic.assistant.tasks.interjections import remaining_work

                    original = remaining_work(session, research_id, link)
                    if original is None:
                        row["interrupted_work"] = None
                    else:
                        row["interrupted_question"] = original.payload["question"]
                overview_target = payload.get("preparation_overview")
                overview_group = payload.get("preparation_delivery_group")
                comparison_group = payload.get("comparison_delivery")
                continuation = payload["session_context"].get("continuation_from") or {}
                if continuation.get("reason") == "background_work":
                    row["completed_code_runs"] = completed_run_reads(
                        session, research_id, row["id"]
                    )
            # Direction and guidance are live shared content, alongside delegations.
            # Keep actual task inputs frozen; never rebind scientific results here.
            for field in ("question", "goal_origin", "requirements", "delegations", "version"):
                ctx.research[field] = current.get(field)
            if overview_target:
                row = {**row, "preparation_overview": overview_target}
            if overview_group:
                row = {**row, "preparation_delivery_group": overview_group}
            if comparison_group:
                row = {**row, "comparison_delivery": comparison_group}
            output = asyncio.run(self._assist(tools, ctx, row, emit))
            if output is not None:  # A direction may already have been delivered in the live thread.
                self._save_result(tools, ctx, output)
        except ResearchThreadClaimRejected:
            # An invalid or duplicate executor cannot end another executor's attempt.
            return
        except ActionHandoff:
            # The shared transaction saved the receipt, stopped this generation and queued
            # its successor. No writes or automatic continuation on the old task.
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
                    else MODEL_INPUT_LIMIT_MESSAGE
                    if code in {"model_input_too_large", "research_token_limit", "research_usage_unavailable"}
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
                    else "模型服务繁忙。研究记录已保存，请稍后重试。"
                    if code == "provider_overloaded"
                    else "模型连接中断。研究记录已保存，请重试。"
                    if code == "provider_connection"
                    else "等待模型响应超时。研究记录已保存，请重试。"
                    if code == "provider_timeout"
                    else "当前模型不可用。研究记录已保存，请联系管理员。"
                    if code == "model_unavailable"
                    else "原讨论的模型会话已无法接续。研究资料已保存，可重试并重新读取依据。"
                    if code == "conversation_not_found"
                    else "助手未返回可读答复，可重试。"
                    if code == "provider_empty_response"
                    else "数据概述未完成；已取得的准备资料仍可查看。"
                    if row.get("preparation_overview")
                    else (
                        "解释步骤未完成；已取得的证据仍可查看，继续时将复用这些证据。"
                        if code == "no_progress"
                        else "模型接口未满足 JSON Schema 约定；已有证据已保留。这是接口兼容问题。"
                        if code in {"schema_incompatible", "provider_schema_violation"}
                        else "操作结果未知；请核对原 operation 回执，不自动重新提交。"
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
            from grammosaic.assistant.tasks.code_continuation import after_turn

            after_turn(self, owner, research_id, row["id"], generation)
            if assistant.MULTI_AGENT_ENABLED and not row.get("worker"):
                from grammosaic.assistant.tasks.worker_continuation import (
                    after_turn as worker_after_turn,
                )

                worker_after_turn(self, owner, research_id, row["id"], generation)

    async def _assist(self, tools, ctx, row, emit):
        client = self.client_factory()
        if isinstance(client, CodexClient):
            client.codex_home = self.config.codex_home
            client.native_web = tools.web_provider == "codex"
        logged = LoggedClient(
            client, emit, ctx.cancelled,
            usage=self.usage if getattr(client, "metered", False) is True else None,
            research_id=ctx.research_id,
        )
        try:
            bind_research_thread = getattr(client, "bind_research_thread", None)
            if callable(bind_research_thread):
                bind_research_thread(
                    ResearchThreadBinding(
                        self.store.database,
                        ctx.owner,
                        ctx.research_id,
                        row["id"],
                        row["generation"],
                        cwd=self.config.runtime_root.resolve() / "codex-surrogate",
                    )
                )
            if row.get("worker"):
                return await self._assist_worker(tools, ctx, row, emit, logged)
            from grammosaic.assistant.tasks import reviewers

            saved_draft = reviewers.recover_report(self, ctx)
            report_resume = saved_draft if assistant.MULTI_AGENT_ENABLED else None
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
                if any(worker["status"] in ACTIVE for worker in review_statuses):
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
            overview = None
            other_overviews = []
            overview_group = row.get("preparation_delivery_group")
            if row.get("preparation_overview"):
                from grammosaic.assistant.tasks.preparation_overview import read_overview

                tools.preparation_delivery_target = row["preparation_overview"]
                if overview_group:
                    tools.preparation_delivery_ids = {
                        target["preparation_job_id"] for target in overview_group["targets"]
                    }
                overview = read_overview(
                    tools,
                    ctx,
                    row["preparation_overview"],
                    emit,
                    previous=row.get("partial_data_overview"),
                )
                if overview_group:
                    for target in overview_group["targets"][1:]:
                        other_overviews.append(
                            read_overview(
                                tools, ctx, target,
                                lambda kind, data: emit(
                                    "group_data_overview" if kind == "data_overview" else kind,
                                    data,
                                ),
                            )
                        )
            comparison_group = row.get("comparison_delivery")
            review_delivery = None
            if row.get("origin") == "host_continuation":
                from grammosaic.app.storage import TaskRow

                with self.store.database.session() as session:
                    review_delivery = session.get(TaskRow, row["id"]).payload.get("interpretation_review_id")
                if review_delivery and not assistant.MULTI_AGENT_ENABLED:
                    return {"text": "独立审阅已停用。", "status": "answered", "disposition": "answer"}
            request = None if review_delivery else read_user_request(tools, ctx)
            from grammosaic.assistant.tasks.session import recent_history

            local_request = request is not None and not any(
                (
                    row.get("delegation_id"),
                    row.get("delegated_request"),
                    overview,
                    saved_draft,
                    row.get("background_delivery"),
                )
            )
            open_state = getattr(client, "open_prompt_state", None)
            prompt_state = open_state() if callable(open_state) else None
            continuing_thread = bool(prompt_state)

            def read_history():
                return recent_history(
                    tools.service, ctx.owner, ctx.research_id, ctx.task_id,
                    index_errors=local_request, branch_only=prompt_state is not None,
                )

            history = (
                []
                if report_resume or comparison_group or continuing_thread
                else read_history()
            )
            focused_request = local_request and bool(
                continuing_thread or history or ctx.references or row.get("screen_focus_at_send")
            )
            if not comparison_group and not focused_request:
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
            if not comparison_group and actions is not None:
                state = read_assistant_operations(tools, ctx)
            if (
                request is None
                and not review_delivery
                and not report_resume
                and not overview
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
                allowed = {name for name in allowed if supports_read(tools.tools[name])
                           or name in {"research.record.save", "research.review.resolve", "workspace.activity.update"}}
            tools.research_delegation = (delegation or {}).get("deliverable") == "research"
            if request is None and not tools.research_delegation:
                allowed.discard("analysis.stop_job")
            research_delegation = (delegation or {}).get("deliverable") == "research"
            background_delivery = bool(row.get("background_delivery") and not research_delegation)
            if background_delivery or overview:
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
            tools.workspace_reads_only = bool(
                background_delivery or overview or review_delivery or report_resume
            )
            result_binding = (
                (delegation or {}).get("result") if row.get("background_delivery") else None
            )
            comparison_results = (
                (delegation or {}).get("comparison_results", [])
                if row.get("background_delivery")
                else []
            )
            if comparison_group:
                from grammosaic.assistant.workflows.comparison_delivery import (
                    fit_summary,
                    plan_targets,
                )
                from grammosaic.research.comparison_delivery import comparison_reading
                from grammosaic.research.objects import RecordTarget

                comparison_targets = [
                    RecordTarget.model_validate(target)
                    for target in (delegation or {}).get("targets", [])
                ]
                if preparation := (delegation or {}).get("preparation_job_id"):
                    from grammosaic.app.storage import PreparationRow

                    comparison_targets.append(RecordTarget(kind="preparation", id=preparation))
                    with self.store.database.session() as session:
                        prepared = session.get(PreparationRow, preparation)
                        if prepared is not None and prepared.research_id == ctx.research_id:
                            comparison_targets.extend(plan_targets(prepared.binding))
                comparison_task_ids = {
                    identity for identity in (row["id"], row.get("parent_id")) if identity
                }
                baseline = None
                requests = []
                comparison_results = []
                for branch in comparison_group["branches"]:
                    if branch["status"] != "ready":
                        continue
                    result = branch["result"]
                    reference = {"result_id": result["result_handle"]}
                    observed = tools.call(
                        ctx, "analysis.result", {**reference, "reading": "findings"}
                    )
                    if observed.status != "ok":
                        branch.update(status="unavailable", reason=observed.error.user_message)
                        continue
                    binding = observed.data["binding"]
                    if (
                        binding["analysis_result"] != result["result_handle"]
                        or binding["analysis_input_id"] != result["input_id"]
                        or binding["analysis_content_result_id"] != result["content_result_id"]
                    ):
                        branch.update(status="unavailable", reason="保存结果与原运行的绑定不一致。")
                        continue
                    comparison_results.append(result)
                    tools.comparison_delivery_bindings.append(binding)
                    comparison_targets.extend([
                        RecordTarget(kind="result", id=result["result_handle"]),
                        RecordTarget(kind="job", id=binding["analysis_input_job"]),
                        RecordTarget(kind="analysis", id=binding["analysis_plan"]),
                    ])
                    branch["findings"] = fit_summary(observed.data, observed.result_ref)
                    branch["result_ref"] = observed.result_ref
                    if branch["role"] == "baseline":
                        baseline = reference
                    elif baseline:
                        request_pair = dict(left=baseline, right=reference)
                        compared = tools.call(ctx, "analysis.model_comparison", request_pair)
                        if compared.status == "ok":
                            requests.append(request_pair)
                            branch["paired_baseline"] = comparison_reading(
                                compared.data["value"]["value"]
                            )
                            branch["paired_baseline"]["result_ref"] = compared.result_ref
                        else:
                            branch["paired_baseline"] = {
                                "comparable": False, "reasons": [compared.error.user_message]
                            }
                if background_delivery:
                    tools.comparison_delivery = requests
                allowed &= {
                    "analysis.result", "analysis.model_comparison", "evidence.result",
                    "research.history", "research.memory", "research.record.read",
                    "workspace.requirement.read",
                }
            elif comparison_results:
                references = [
                    {
                        "result_id": result["result_handle"],
                    }
                    for result in comparison_results
                ]
                tools.comparison_delivery_bindings = []
                for reference in references:
                    observed = tools.call(ctx, "analysis.result", reference)
                    if observed.status != "ok":
                        raise ToolFailure(observed.error.code, observed.error.user_message)
                    tools.comparison_delivery_bindings.append(observed.data["binding"])
                requests = [dict(left=references[0], right=right) for right in references[1:]]
                for comparison_request in requests:
                    observed = tools.call(ctx, "analysis.model_comparison", comparison_request)
                    if observed.status != "ok":
                        raise ToolFailure(observed.error.code, observed.error.user_message)
                if background_delivery:
                    tools.comparison_delivery = requests
            from grammosaic.research.delegations import default_fit_delivery, pending_fit_delivery

            standard_fit = background_delivery and default_fit_delivery(delegation)
            if result_binding:
                result_binding = {
                    "result_id": result_binding["result_handle"],
                }
                observed = tools.call(
                    ctx,
                    "analysis.result",
                    {**result_binding, **({"reading": "findings"} if standard_fit else {})},
                )
                if observed.status != "ok":
                    raise ToolFailure(observed.error.code, observed.error.user_message)
                if standard_fit:
                    reads.append(observed.model_dump(mode="json"))
                if background_delivery:
                    tools.delivery_binding = observed.data["binding"]
                    tools.delivery_plan = (delegation or {}).get("plan")
            if (
                request is not None
                and not row.get("delegation_id")
                and any(
                    default_fit_delivery(item) and item["status"] in {"waiting", "delivering"}
                    for item in ctx.research.get("delegations", [])
                )
            ):
                with self.store.database.session() as session:
                    record = tools.service.owned(session, ctx.owner, ctx.research_id)
                    ctx.pending_fit = pending_fit_delivery(session, record)
            screen_focus = row.get("screen_focus_at_send") if focused_request else None
            references = ctx.references or ([screen_focus] if screen_focus else [])
            initial = set(opening_tools(allowed, references))
            if ctx.pending_fit or result_binding or comparison_results:
                initial.add("analysis.result")
            if len(comparison_results) > 1:
                initial.add("analysis.model_comparison")
            if overview:
                initial.update({
                    "analysis.job", "data.wide_schema", "data.wide_summary",
                    "data.wide_page", "data.availability",
                })
            if history or continuing_thread:
                initial.add("research.history")
            if saved_draft:
                initial.add("workspace.report.read")
            requirements = TaskRequirements(
                requested_output=row.get("requested_output"),
                background_delivery=bool(
                    background_delivery or overview or review_delivery or report_resume
                ),
                comparison_group=comparison_group,
                result_ids=[result["result_handle"] for result in comparison_results]
                if comparison_results
                else [result_binding["result_id"]]
                if result_binding and not standard_fit
                else [],
                allowed_tools=sorted(initial & allowed),
                discoverable_tools=sorted(allowed),
            )
            if requirements.result_ids:
                emit("interpretation_started", {"result_ids": requirements.result_ids})
            driver = ResearchAgent(
                tools, ctx, requirements, skills=registry,
                thread_addresses=(prompt_state or {}).get("addresses"),
            )
            if prompt_state is not None:
                from grammosaic.assistant.workflows.hosted_prompt import hosted_conversation

                driver.open_conversation = hosted_conversation(
                    prompt_state, client.save_prompt_state, driver.handles,
                    restart_thread=client.restart_missing_thread, read_branch=read_history,
                )
            driver.reference_kinds = {ref["kind"] for ref in references}
            driver.interrupted_work = row.get("interrupted_work")
            if ctx.pending_fit or result_binding or comparison_results:
                driver.reference_kinds.add("result")
            driver.draft_delivery = draft_delivery
            if (
                requirements.requested_output == "report" or saved_draft or report_resume
            ) and "workspace.report.generate" in allowed:
                driver.open_tools(["workspace.report.generate"])
            driver.review_delivery_id = review_delivery
            driver.records = Journal(emit)
            driver.emit = emit
            driver.start_request = request
            driver.on_skill_load = lambda value: emit(
                "skill_loaded", {k: value[k] for k in ("id", "version", "sha256", "part")}
            )
            if research_delegation:
                from grammosaic.assistant.tasks.autoresearch import frame as autoresearch_frame

                automatic_frame = autoresearch_frame(
                    delegation,
                    ctx.research,
                    service=tools.service,
                    owner=ctx.owner,
                    research_id=ctx.research_id,
                )
                driver.activate("research", "entry")
                driver.activate("research", "delegation")
            # The selected object supplies evidence. A requested operation can
            # require a procedure; viewing the same object need not invoke it.
            if comparison_group:
                from grammosaic.assistant.workflows.comparison_delivery import SYNTHESIS_INSTRUCTION

                delegated = {
                    key: value for key, value in (row.get("delegated_request") or {}).items()
                    if key != "operation_id"
                }
                if not delegated and (delegation or {}).get("request"):
                    delegated = {"text": delegation["request"]}
                if attached := delegated.get("references"):
                    delegated["references"] = reference_directory(attached, reads)
                if originating_task := delegated.get("task_id"):
                    comparison_task_ids.add(originating_task)
                driver.comparison_memory_scope = (comparison_targets, comparison_task_ids)
                frame = {
                    "delivery_language_source": "delegated_request" if delegated else "current_request",
                    "current_request": {"text": text, "source": "host_continuation"},
                    "delegated_request": delegated,
                    **({"references": reference_directory(ctx.references, reads)} if ctx.references else {}),
                    "research_state": {
                        "question": ctx.research.get("question"),
                        "requirements": ctx.research.get("requirements", []),
                    },
                    "history_reader": "research.history",
                    "comparison_delivery": {**comparison_group, "instruction": SYNTHESIS_INSTRUCTION},
                }
            else:
                frame = worker_context(ctx, row, text, request, state, reads)
            if row.get("completed_code_runs"):
                frame["completed_code_runs"] = row["completed_code_runs"]
            if not row.get("worker") and not comparison_group:
                frame["source_access"] = {
                    "provider_web_tools": bool(getattr(client, "native_web", False)),
                    **({"save_public_text": "web.fetch"} if "web.fetch" in allowed else {}),
                    "code_network": False,
                    "local_sources": "Library, uploads and saved readings (evidence.sources).",
                }
            if requirements.requested_output == "report":
                frame["requested_output"] = "Publish a research report in the workbench and hand it over in chat."
                driver.activate("reporting", "entry")
            if saved_draft and not report_resume:
                frame["saved_report_draft"] = {
                    "report_id": draft_delivery,
                    "instruction": "Resume the original request from this draft. Read the rendered body, revise if needed, and publish the checked edition when requested.",
                }
            if report_resume:
                frame["report_review_resume"] = report_resume
                driver.activate("reporting", "entry")
            if link := row.get("interrupted_work"):
                frame["interrupted_work"] = {
                    **link, "original_request": row["interrupted_question"],
                    "instruction": "Answer this follow-up first. Use "
                    "finish.interrupted_work_disposition when this reply delivers the outstanding "
                    "original request (fulfilled), or the researcher replaces or withdraws it. "
                    "Plain text answers continue the original work.",
                }
            else:
                fit_reader = (
                    background_delivery
                    and (delegation or {}).get("deliverable") == "analysis_result"
                )
                original = {"task_id": ctx.task_id, "generation": ctx.task_generation}

                async def yield_slot(conversation):
                    question = self._next_question(
                        ctx.owner, ctx.research_id, original, fit_reader=fit_reader
                    )
                    if question is None:
                        return False
                    release = getattr(client, "release_for_interjection", None)
                    if release:
                        client.save_prompt_state({
                            **conversation.surface.state,
                            "addresses": driver.handles.thread_addresses(),
                        })
                        await release()
                    exchanges = await asyncio.to_thread(
                        self._serve_waiting_questions, ctx.owner, ctx.research_id, tools, ctx,
                        question, fit_reader=fit_reader,
                    )
                    if release:
                        cursor = client.refresh_after_interjection() or {}
                        conversation.surface.state = cursor
                        driver.handles.restore_addresses(cursor.get("addresses", {}))
                    if exchanges:
                        resume = conversation.surface.frame.setdefault("resume_original_work", {
                            "original_request": text, "answered_followups": [],
                            "instruction": "Resume the remaining original work using these "
                            "intervening replies and the saved operation receipts.",
                        })
                        resume["answered_followups"].extend(exchanges)
                    return bool(exchanges)

                driver.before_reading_step = yield_slot
                if fit_reader and standard_fit:
                    frame["fit_explanation"] = (
                        "The workbench displays the saved estimates. Use the supplied findings "
                        "to explain the measured relationship, uncertainty and remaining "
                        "question directly in finish.text. Technical details are available on demand."
                    )
            if ctx.pending_fit:
                frame["pending_fit_explanation"] = {
                    "result_id": ctx.pending_fit["result_handle"],
                    "scope": "An original workbench fit also awaits a general explanation. "
                    "Answer the researcher's current question first. If the same reply "
                    "explains the main finding, measurement and uncertainty of this fit, "
                    "read its findings and set finish.explained_pending_fit=true. For "
                    "other questions leave it false; the original explanation continues.",
                }
            if report_resume:
                frame["background_delivery_scope"] = (
                    "Continue the original report request using the saved document "
                    "and independent opinions. Read or document treatment within that scope."
                )
            elif (background_delivery or overview) and not comparison_group:
                frame["background_delivery_scope"] = (
                    "Read the original saved work. If permitted, save a stage document within "
                    "the original user's request with workspace.report.generate "
                    "with complete=false, then read and publish that document with complete=true. "
                    "This continuation does not authorize new calculations, material changes, "
                    "or completion of a research mandate."
                )
            if research_delegation:
                frame["autoresearch"] = automatic_frame
            if overview:
                from grammosaic.assistant.tasks.preparation_overview import overview_context

                frame["preparation_overview"] = {
                    "task": "Describe the original prepared data and factual gaps. "
                    "Additional detail may be read through the same native tools. "
                    "This is prepared data without a model specification or model input; "
                    "availability is not final estimation support.",
                    **overview_context(overview),
                }
                if overview_group:
                    frame["preparation_delivery_group"] = {
                        "task": "Give the researcher one synthesis for their original request. "
                        "Identify each preparation and preserve its individual status or failure. "
                        "A joint overview does not establish a common estimation sample.",
                        "branches": overview_group["branches"],
                        "other_ready_preparations": [
                            overview_context(item) for item in other_overviews
                        ],
                    }
            from grammosaic.assistant.tasks.followup import ordinary_turn
            from grammosaic.assistant.tasks.object_readings import object_readings

            if focused_request and ordinary_turn(frame):
                frame["_user_followup"] = True
                frame["_followup_parent"] = row.get("parent_id")
                readings = object_readings(tools.service, ctx, row.get("screen_focus_at_send"))
                if readings:
                    frame["object_readings"] = readings
                    driver.discussion_objects.update(
                        r["kind"] for r in readings if r.get("status") != "unavailable"
                    )
                if any(entry.get("common_samples") or entry.get("selected_passages") for entry in history):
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
                frame.get("comparison_delivery"),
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
                    **{key: value for key, value in result.items() if key in TaskResult.model_fields},
                    "sources": [
                        source for value in ctx.results.values() if (source := located_source(value))
                    ],
                    "proposals": [
                        value["data"]["value"]
                        for value in ctx.results.values()
                        if value["tool"] == "workspace.proposal.create" and value.get("status") == "ok"
                    ],
                    "fit_executed": False,
                }

            if not overview:
                driver.save_direction = lambda result: self._save_result(
                    tools, ctx, reply(result), offer_repair=True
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
            if result is None:
                return None
            if overview:
                from grammosaic.assistant.tasks.preparation_overview import refresh_overview

                refresh_overview(tools, ctx, overview, emit)
                for item in other_overviews:
                    refresh_overview(
                        tools, ctx, item,
                        lambda kind, data: emit(
                            "group_data_overview" if kind == "data_overview" else kind, data
                        ),
                    )
                delivery = result.get("delivery") or {
                    "status": "complete" if result.get("status") == "answered" else "partial",
                    "items": [],
                }
                if delivery["status"] == "complete" and any(
                    item.data_gaps for item in [overview, *other_overviews]
                ):
                    delivery = {**delivery, "status": "partial"}
                return {
                    **{
                        key: value
                        for key, value in result.items()
                        if key in TaskResult.model_fields and key != "proposals"
                    },
                    "kind": "preparation",
                    "text": result.get("text") or result.get("question") or "",
                    "data_overview": overview.model_dump(mode="json"),
                    "delivery": delivery,
                    "fit_executed": False,
                }
            return reply(result)
        finally:
            await client.close()

    async def _assist_worker(self, tools, ctx, row, emit, logged):
        """Use the native domain loop with a fresh, explicitly bounded context."""
        from grammosaic.assistant.tasks.context import bounded_worker_context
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
        driver.records = Journal(emit)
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
        driver.open_tools(direct_readers(
            allowed, frame.get("requested_reads"), frame.get("completed_code_runs"),
            frame.get("scientific_facts"),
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
            driver.records, driver.emit = Journal(emit), emit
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
            driver.open_tools(direct_readers(
                allowed, frame.get("scientific_facts"), frame.get("current_author_basis"),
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
