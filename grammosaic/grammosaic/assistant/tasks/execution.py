"""Process-local workers backed by durable tasks; restarting never replays paid work."""

import asyncio
import time
from copy import deepcopy
from uuid import uuid4

from grammosaic.app.evidence.references import reading_target
from grammosaic.assistant.tools.dispatcher import ResearchTools, ToolFailure
from grammosaic.assistant.tools.handlers.frozen_reviews import FROZEN_REVIEW_READS
from grammosaic.assistant.tools.types import IssuedObservation, tool_effect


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
    workspace_reads_only = False

    def __init__(self, runtime, row, generation, emit, *, allow_web=True):
        super().__init__(
            runtime.store.service,
            runtime.config,
            runtime.retrieval,
            preparations=getattr(runtime, "preparations", None),
            allow_web=allow_web and not row.get("worker"),
        )
        self.runtime, self.row, self.generation, self.emit = runtime, row, generation, emit
        self.allowed_proposal_kinds = None
        self.delivery_binding = None
        self.delivery_plan = None
        self.comparison_delivery = None
        self.comparison_delivery_bindings = []
        self.preparation_delivery_target = None
        self.preparation_delivery_ids = None

    @property
    def overview_job_ids(self):
        """The preparation jobs actually assigned to this background delivery."""
        if self.preparation_delivery_target is None:
            return ()
        return tuple(sorted(self.preparation_delivery_ids or {
            self.preparation_delivery_target["preparation_job_id"]
        }))

    def workspace_plan(self, ctx, args):
        if self.delivery_binding is not None:
            if self.delivery_plan is None or args.plan_id != self.delivery_plan["id"]:
                raise ToolFailure(
                    "invalid_reference", "Delivery reads must retain the original delegated plan"
                )
            return self._plan_receipt(ctx, deepcopy(self.delivery_plan))
        return super().workspace_plan(ctx, args)

    def check(self, ctx):
        if not ctx.cancelled.is_set() and not self.runtime.store.live(self.row["id"], self.generation):
            ctx.cancel()
        if ctx.cancelled.is_set():
            raise ToolFailure("cancelled", "Task stopped; late output discarded")

    def call(self, ctx, name, arguments):
        tool = self.tools.get(name)
        if tool is None:
            return super().call(ctx, name, arguments)
        effect = tool_effect(tool, arguments)
        if name in {"code.workspace", "code.edit"} and self.workspace_reads_only and effect != "read":
            raise ToolFailure("invalid_authorization", "This task may only inspect script files")
        if self.comparison_delivery is not None:
            references = [
                reference for pair in self.comparison_delivery for reference in pair.values()
            ]
            pair = {side: arguments.get(side) for side in ("left", "right")}
            if name == "analysis.model_comparison" and pair not in self.comparison_delivery:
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
            and effect != "read"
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
        job_id = arguments.get("preparation_job_id")
        assigned = self.overview_job_ids if job_id is not None else ()
        if assigned and job_id not in assigned:
            raise ToolFailure(
                "invalid_reference",
                "Overview reads must retain the original preparation. Available "
                "preparation_job_id values for this delivery: " + ", ".join(assigned),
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
        return super().call(ctx, name, arguments)

    def execute_handler(self, ctx, name, arguments, handler, parsed):
        accepted = self.emit(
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
        if accepted is False:
            ctx.cancel()
            raise ToolFailure("cancelled", "Task stopped before tool execution")
        if name in {"variables.semantic", "literature.hybrid"}:
            search_object = "变量" if name == "variables.semantic" else "文献"
            previous = None
            while not self.runtime.gpu.acquire(timeout=0.5):
                self.check(ctx)
                state = self.runtime.retrieval.status()["state"]
                text = (f"正在准备查找{search_object}" if state == "loading"
                        else f"{search_object}查找暂不可用" if state == "failed"
                        else f"正在等待查找{search_object}")
                if text != previous:
                    self.emit("progress", {"text": text})
                    previous = text
            try:
                if previous is not None:
                    self.check(ctx)
                    self.emit("progress", {"text": f"正在查找{search_object}"})
                return handler(ctx, parsed)
            finally:
                self.runtime.gpu.release()
        return handler(ctx, parsed)

    def on_tool_completed(self, ctx, name, arguments, result, started):
        from grammosaic.app.evidence.references import storable_selection

        if result.error and result.error.code == "cancelled" and ctx.cancelled.is_set():
            raise ToolFailure("cancelled", "Task stopped; late output discarded")
        # This invocation already committed this exact selection. The new event
        # records another attempt without serializing or updating its artifact.
        repeated_read = name == "evidence.result" and isinstance(ctx.results.get(result.result_ref), IssuedObservation)
        tool = self.tools.get(name)
        effect = tool_effect(tool, arguments) if tool else None
        accepted = self.runtime.store.write(
            self.row["id"],
            self.generation,
            "tool_completed",
            {
                "tool": name,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "status": result.status,
                "result_ref": result.result_ref,
                **({"object_ref": result.object_ref} if result.object_ref else {}),
                "error": result.error.model_dump() if result.error else None,
                **({"workspace_changed": True} if result.status == "ok"
                   and effect in {"workspace_write", "research_action"}
                   and name != "research.ask" else {}),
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
            artifact=None if repeated_read else storable_selection(result.model_dump(), ctx.results),
        )
        return accepted

    def on_reused_read(self, ctx, result, arguments, started):
        accepted = self.emit("evidence_reused", {
            "tool": result.tool, "status": result.status, "arguments": arguments,
            "duration_ms": round((time.monotonic() - started) * 1000),
            "result_ref": result.result_ref,
            **({"object_ref": reading_target(ctx.results[result.result_ref])} if result.status == "ok" else {}),
            "reason": "Compatible source read already saved",
        })
        if accepted is False:
            ctx.cancel()
            raise ToolFailure("cancelled", "Task stopped; late output discarded")

    def propose(self, ctx, a):
        if self.allowed_proposal_kinds is not None and a.kind not in self.allowed_proposal_kinds:
            raise ToolFailure("invalid_input", "此修改类型不属于本次请求。")
        return super().propose(ctx, a)


class LoggedClient:
    def __init__(self, client, emit, cancelled, *, usage=None, research_id=None):
        self.client, self.emit, self.cancelled = client, emit, cancelled

        self.usage = usage
        self.research_id = research_id

    async def respond(self, **kwargs):
        if self.usage is None:
            return await self._respond(**kwargs)
        async with self.usage.slot(
            self.research_id, self.cancelled,
            on_wait=lambda: self.emit("model_progress", {"state": "queued"}),
        ):
            result = await self._respond(**kwargs)
            self.usage.check(self.research_id, before=False)
            return result

    async def _respond(self, **kwargs):
        # Log the effective CLI policy even for callers requesting a different effort.
        if getattr(self.client, "reasoning_effort", None):
            kwargs["thinking"] = self.client.reasoning_effort
        kwargs.setdefault("max_output_tokens", 8192)
        call_id = str(uuid4())
        declared_tools = getattr(self.client, "declared_tools", None)
        project_tools = getattr(self.client, "project_tools", None)
        from grammosaic.platform.model_requests import ModelResponseError, check_model_input

        try:
            if self.usage is not None:
                self.usage.check(self.research_id)
            tools = kwargs.get("tools")
            if callable(project_tools):
                tools = project_tools(tools, schema=kwargs.get("schema"))
            elif callable(declared_tools):
                tools = declared_tools(tools, schema=kwargs.get("schema"))
            input_metrics = check_model_input(kwargs["input"], tools, kwargs.get("schema"))
        except ModelResponseError as exc:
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
                **({"model": self.client.model} if getattr(self.client, "model", None) else {}),
                **(
                    {"source": "surrogate"}
                    if getattr(self.client, "activity_source", None) == "surrogate"
                    else {}
                ),
            },
        )
        if not accepted:
            raise RuntimeError("Task stopped before provider dispatch")

        def on_progress(state, code=None):
            self.emit("model_progress", {
                "state": state,
                **({"code": code} if code else {}),
            })

        reports_progress = hasattr(self.client, "on_progress")
        if reports_progress:
            self.client.on_progress = on_progress
        try:
            call = asyncio.create_task(self.client.respond(**kwargs))
            while not call.done():
                await asyncio.wait({call}, timeout=0.2)
                if self.cancelled.is_set() and not call.done():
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
            metrics = getattr(exc, "metrics", None)
            if metrics is None and ("call" in locals() and call.cancelled()):
                snapshot = getattr(self.client, "failure_metrics", None)
                if callable(snapshot):
                    metrics = snapshot()
            failure = {
                "call_id": call_id,
                "code": getattr(exc, "code", type(exc).__name__),
                "metrics": metrics,
                "outcome": "unknown",
            }
            if isinstance(exc, ModelResponseError) and exc.response_body is not None:
                failure["response_body"] = exc.response_body
            self.emit("model_failed", failure)
            raise
        finally:
            if reports_progress:
                self.client.on_progress = None
