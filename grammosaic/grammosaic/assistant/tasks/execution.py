"""Process-local workers backed by durable tasks; restarting never replays paid work."""

import asyncio
import time
from copy import deepcopy
from uuid import uuid4

from pydantic import ValidationError

from grammosaic.assistant.tools.dispatcher import REUSABLE_READS, ResearchTools, ToolFailure
from grammosaic.assistant.tools.handlers.frozen_reviews import FROZEN_REVIEW_READS
from grammosaic.errors import ConflictError, NotFoundError


class Journal(list):
    def __init__(self, emit):
        super().__init__()
        self.emit = emit

    def append(self, item):
        call_id = (item.get("metrics") or {}).get("call_id")
        persisted = (
            {
                "model_call_id": call_id,
                **{k: v for k, v in item.items() if k not in {"raw", "metrics"}},
            }
            if call_id
            else item
        )
        self.emit("decision", persisted)
        super().append(item)


class DurableTools(ResearchTools):
    report_review_resume = False

    def __init__(self, runtime, row, generation, emit):
        super().__init__(
            runtime.store.service,
            runtime.config,
            runtime.retrieval,
            preparations=getattr(runtime, "preparations", None),
        )
        self.runtime, self.row, self.generation, self.emit = runtime, row, generation, emit
        self.delivered_reads = set()
        self.allowed_proposal_kinds = None
        self.delivery_binding = None
        self.delivery_plan = None
        self.comparison_delivery = None
        self.comparison_delivery_bindings = []
        self.preparation_delivery_target = None
        self.preparation_delivery_ids = None

    def workspace_plan(self, ctx, args):
        if self.delivery_binding is not None:
            if self.delivery_plan is None or args.plan_id != self.delivery_plan["id"]:
                raise ToolFailure(
                    "invalid_reference", "Delivery reads must retain the original delegated plan"
                )
            return self._plan_receipt(ctx, deepcopy(self.delivery_plan))
        return super().workspace_plan(ctx, args)

    def check(self, ctx):
        if not self.runtime.store.live(self.row["id"], self.generation):
            ctx.cancel()
        if ctx.cancelled.is_set():
            raise ToolFailure("cancelled", "Task stopped; late output discarded")
        return super().check(ctx)  # The live state does not replace the frozen view.

    def call(self, ctx, name, arguments, *, track_action=True):
        self.check(ctx)
        if self.comparison_delivery is not None:
            references = [
                reference for pair in self.comparison_delivery for reference in pair.values()
            ]
            if name == "analysis.model_comparison" and arguments not in self.comparison_delivery:
                raise ToolFailure(
                    "invalid_reference", "Comparison delivery must retain its original result pairs"
                )
            for argument, field in (
                ("result_id", "analysis_result"),
                ("input_job_id", "analysis_input_job"),
                ("input_id", "analysis_input_id"),
                ("content_result_id", "analysis_content_result_id"),
            ):
                allowed = (
                    {reference["result_id"] for reference in references}
                    | {binding["analysis_result"] for binding in self.comparison_delivery_bindings}
                    if argument == "result_id"
                    else {binding[field] for binding in self.comparison_delivery_bindings}
                )
                if arguments.get(argument) is not None and arguments[argument] not in allowed:
                    raise ToolFailure(
                        "invalid_reference",
                        "Comparison delivery must retain original inputs and results",
                    )
        if (
            (
                (
                    self.row.get("background_delivery")
                    and not getattr(self, "research_delegation", False)
                )
                or self.row.get("preparation_overview")
            )
            and self.tools[name].effect != "read"
            and name != "research.ask"
            and name != "workspace.activity.update"
        ):
            from grammosaic.assistant.tasks.autoresearch import background_report_request

            if not (
                self.report_review_resume and name in {
                    "research.record.save",
                    "research.review.request",
                    "research.review.resolve",
                    "workspace.report.generate",
                }
                or name == "workspace.report.generate"
                and (
                    not arguments.get("complete")
                    or (arguments.get("report_id") and not arguments.get("closure_record_id"))
                )
                and background_report_request(self.service, ctx) is not None
            ):
                raise ToolFailure(
                    "invalid_authorization",
                    "Background delivery may read the original work or ask the researcher; "
                    "it cannot change research materials or start calculations",
                )
        if (
            self.preparation_delivery_target is not None
            and arguments.get("preparation_job_id") is not None
            and arguments["preparation_job_id"] not in (
                self.preparation_delivery_ids
                or {self.preparation_delivery_target["preparation_job_id"]}
            )
        ):
            raise ToolFailure(
                "invalid_reference", "Overview reads must retain the original preparation"
            )
        if self.delivery_binding is not None:
            if name == "workspace.plan.read" and (
                self.delivery_plan is None or arguments.get("plan_id") != self.delivery_plan["id"]
            ):
                raise ToolFailure(
                    "invalid_reference",
                    "Delivery reads must retain the original delegated plan",
                )
            for argument, field in (
                ("result_id", "analysis_result"),
                ("result_handle", "analysis_result"),
                ("input_id", "analysis_input_id"),
                ("input_job_id", "analysis_input_job"),
                ("plan_id", "analysis_plan"),
                ("content_result_id", "analysis_content_result_id"),
            ):
                if name == "workspace.plan.read" and argument == "plan_id":
                    continue  # Workspace plans and frozen analysis plans have distinct IDs.
                if arguments.get(argument) is not None and arguments[
                    argument
                ] != self.delivery_binding.get(field):
                    raise ToolFailure(
                        "invalid_reference",
                        "Delivery reads must retain the original result and input",
                    )
        if name in REUSABLE_READS:
            try:
                reused = self.reused_read(ctx, name, arguments, track_action=track_action)
            except (
                ToolFailure,
                ConflictError,
                NotFoundError,
                ValidationError,
                ValueError,
                RuntimeError,
                OSError,
                KeyError,
            ):
                return super().call(ctx, name, arguments, track_action=track_action)
            if reused is not None:
                return reused  # No GPU queue or second dispatch for a compatible read.
        search_object = {
            "web.search": "公开资料", "variables.keyword": "变量", "variables.semantic": "变量",
            "literature.keyword": "文献", "literature.hybrid": "文献", "literature.catalogue": "文献",
        }.get(name)
        phase = f"正在查找{search_object}" if search_object else {
            "web.fetch": "正在核对网页来源",
            "exploration.read": "检查样本与分布",
            "analysis.result": "读取分析结果",
            "analysis.predictive": "查看预测检查",
            "analysis.predictive.retry": "重新执行预测检查",
            "analysis.ess.calculate": "计算近似有效样本量",
            "analysis.model_comparison": "比较模型结果",
            "workspace.plan.save": "保存分析设置",
            "workspace.plan.prepare": "准备分析资料",
            "workspace.plan.start": "提交分析计算",
            "workspace.visualize": "生成资料视图",
            "workspace.report.generate": "撰写研究报告",
            "workspace.report.read": "阅读研究报告",
            "research.record.save": "更新研究判断",
            "workspace.requirement.save": "保存专业意见",
            "code.execute": "执行分析代码",
            "code.read": "查看计算进展",
            "code.artifact.replace": "登记采用的研究产物",
            "chart.save": "更新研究图形",
        }.get(name) or {
            "variables": "核查测量",
            "literature": "读取文献",
            "analysis": "核对分析资料",
            "proposals": "记录待采纳提议",
        }.get(name.split(".")[0], "查看研究记录")
        self.emit("progress", {"text": phase})
        started = time.monotonic()
        self.emit(
            "tool_started",
            {
                "tool": name,
                "arguments": arguments,
                **(
                    {"host_context": ctx.start_context.model_dump(mode="json")}
                    if name == "analysis.start" and ctx.start_context is not None
                    else {}
                ),
            },
        )
        if name in {"variables.semantic", "literature.hybrid"}:
            previous = None
            while True:
                self.check(ctx)
                if self.runtime.gpu.acquire(timeout=0.2):
                    break
                state = self.runtime.retrieval.status()["state"]
                text = (f"正在准备查找{search_object}" if state == "loading"
                        else f"{search_object}查找暂不可用" if state == "failed"
                        else f"正在等待查找{search_object}")
                if text != previous:
                    self.emit("progress", {"text": text})
                    previous = text
            try:
                self.check(ctx)
                if previous is not None:
                    self.emit("progress", {"text": phase})
                result = super().call(ctx, name, arguments, track_action=track_action)
            finally:
                self.runtime.gpu.release()
        else:
            result = super().call(ctx, name, arguments, track_action=track_action)
        self.runtime.store.write(
            self.row["id"],
            self.generation,
            "tool_completed",
            {
                "tool": name,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "status": result.status,
                "result_ref": result.result_ref,
                "error": result.error.model_dump() if result.error else None,
                **(
                    {"operation_id": arguments["operation_id"]}
                    if self.tools.get(name)
                    and self.tools[name].effect == "research_action"
                    and isinstance(arguments.get("operation_id"), str)
                    else {}
                ),
                **(
                    {"read_failure": result.model_dump()}
                    if (name in FROZEN_REVIEW_READS or name == "analysis.predictive")
                    and result.status == "error"
                    else {}
                ),
            },
            artifact=result.model_dump(),
        )
        return result

    def on_reused_read(self, ctx, result):
        key = (result.tool, result.result_ref, ctx.progress)
        if key not in self.delivered_reads:
            self.delivered_reads.add(key)
            self.emit(
                "evidence_reused",
                {"result_ref": result.result_ref, "reason": "Compatible source read already saved"},
            )

    def propose(self, ctx, a):
        if self.allowed_proposal_kinds is not None and a.kind not in self.allowed_proposal_kinds:
            raise ToolFailure("invalid_input", "此修改类型不属于本次请求。")
        # The store's task generation is checked inside the proposal transaction as well.
        self.check(ctx)
        return super().propose(ctx, a)


class LoggedClient:
    def __init__(self, client, emit, cancelled, *, usage=None, research_id=None):
        self.client, self.emit, self.cancelled = client, emit, cancelled

        self.usage = usage
        self.research_id = research_id

    async def respond(self, **kwargs):
        if self.usage is None:
            return await self._respond(**kwargs)
        async with self.usage.slot(self.research_id, self.cancelled):
            try:
                result = await self._respond(**kwargs)
            except Exception as error:
                # Some incomplete/provider-failed responses carry billable usage too.
                if (getattr(error, "metrics", None) or {}).get("response_id"):
                    self.usage.check(self.research_id, before=False)
                raise
            self.usage.check(self.research_id, before=False)
            return result

    async def _respond(self, **kwargs):
        kwargs.setdefault("max_output_tokens", 8192)
        call_id = str(uuid4())
        declared_tools = getattr(self.client, "declared_tools", None)
        tools = (
            declared_tools(kwargs.get("tools"), schema=kwargs.get("schema"))
            if callable(declared_tools)
            else kwargs.get("tools")
        )
        from grammosaic.platform.deepseek import DeepSeekResponseError, check_model_input

        try:
            if self.usage is not None:
                self.usage.check(self.research_id)
            input_metrics = check_model_input(kwargs["input"], tools, kwargs.get("schema"))
        except DeepSeekResponseError as exc:
            self.emit(
                "model_failed",
                {
                    "call_id": call_id,
                    "code": exc.code,
                    "metrics": exc.metrics,
                    "outcome": "not_sent",
                },
            )
            raise
        accepted = self.emit(
            "model_started",
            {
                "call_id": call_id,
                "name": kwargs["name"],
                "input": kwargs["input"],
                "schema": kwargs.get("schema"),
                "tools": tools,
                "input_metrics": input_metrics,
                "thinking": kwargs.get("thinking", "disabled"),
                **(
                    {"source": "surrogate"}
                    if getattr(self.client, "activity_source", None) == "surrogate"
                    else {}
                ),
            },
        )
        if not accepted:
            raise RuntimeError("Task stopped before provider dispatch")
        try:
            call = asyncio.create_task(self.client.respond(**kwargs))
            while not call.done():
                await asyncio.wait({call}, timeout=0.2)
                if self.cancelled.is_set():
                    call.cancel()
                    await asyncio.gather(call, return_exceptions=True)
                    raise RuntimeError("Provider outcome unknown after cancellation")
            result = await call
            accepted = self.emit(
                "model_completed",
                {
                    "call_id": call_id,
                    "response": result[0],
                    "tool_narration_public": False,
                    "metrics": result[1],
                },
            )
            # The original response and usage are already durable. Decisions reference that
            # call instead of storing a second copy, including rejected native responses.
            return (result[0], {**result[1], "call_id": call_id}) if accepted else result
        except BaseException as exc:
            if "call" in locals() and not call.done():
                call.cancel()
                await asyncio.gather(call, return_exceptions=True)
            self.emit(
                "model_failed",
                {
                    "call_id": call_id,
                    "code": getattr(exc, "code", type(exc).__name__),
                    "metrics": getattr(exc, "metrics", None),
                    "outcome": "unknown",
                },
            )
            raise
