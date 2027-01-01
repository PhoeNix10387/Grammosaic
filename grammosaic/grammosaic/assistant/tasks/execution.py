"""Process-local workers backed by durable tasks; restarting never replays paid work."""

import asyncio
import fcntl
import hashlib
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from uuid import uuid4

from grammosaic.assistant.retrieval_metrics import measure
from grammosaic.assistant.tools.dispatcher import ResearchTools, ToolFailure
from grammosaic.assistant.tools.types import IssuedObservation, operation_effects, tool_effect
from grammosaic.research.evidence_readings import reading_target


def web_allowed(database, owner, research_id, row):
    """A new request may grant web access. A retry or a host handoff cannot."""
    from sqlalchemy import select

    from grammosaic.storage.workspace import AttemptRow, ResearchRecord, RevisionRecord, TaskRow

    snapshot = row["input"]
    if snapshot.get("web_search_enabled") is not True:
        return False
    version = snapshot["version"]
    with database.session() as session:
        # An automatic child has a new study snapshot. Preserve the ceiling
        # from the actual request even after a service restart.
        if row.get("origin") == "host_continuation" and (source := row.get("delegated_request")):
            original = AttemptRow.payload["input"]
            version = session.scalar(
                select(original["version"].as_integer()).join(TaskRow).where(
                    TaskRow.research_id == research_id, AttemptRow.task_id == source["task_id"],
                    AttemptRow.generation == source["generation"],
                    original["web_search_enabled"].as_boolean().is_(True),
                )
            )
            if version is None:
                return False
        # The switch can be turned off and back on between two sends.
        revoked = select(RevisionRecord.id).where(
            RevisionRecord.research_id == research_id, RevisionRecord.version > version,
            RevisionRecord.payload["research"]["web_search_enabled"].as_boolean().is_(False),
        ).exists()
        return session.scalar(
            select(ResearchRecord.payload["web_search_enabled"].as_boolean()).where(
                ResearchRecord.id == research_id, ResearchRecord.owner_id == owner, ~revoked
            )
        ) is True


class DurableTools(ResearchTools):
    workspace_reads_only = False
    limits = frozenset()

    def __init__(self, runtime, row, generation, emit, *, allow_web=True):
        super().__init__(
            runtime.store.service,
            runtime.config,
            runtime.retrieval,
            allow_web=allow_web,
        )
        self.runtime, self.row, self.generation, self.emit = runtime, row, generation, emit
        self.review_attempts = set()

    def independent_review(self, ctx, args):
        from grammosaic.assistant.tasks.review import review

        return review(self, ctx, args)

    def check(self, ctx):
        if not ctx.cancelled.is_set() and not self.runtime.store.live(
            self.row["id"], self.generation
        ):
            ctx.cancel()
        if ctx.cancelled.is_set():
            raise ToolFailure("cancelled", "Task stopped; late output discarded")

    def refresh_scope(self, ctx):
        """Refresh after a real amendment, including when the CLI thread survives it."""
        from grammosaic.research.mandates import operating_scope

        with self.service.database.session() as session:
            task = self.runtime.store.owned(session, ctx.owner, ctx.research_id, ctx.task_id)
            scope = operating_scope(session, task)
        self.limits = frozenset(scope.get("unavailable", ()))
        self.workspace_reads_only = "edit" in self.limits
        return scope

    def bind_scope(self, ctx, interpretation):
        from pydantic import ValidationError

        from grammosaic.platform.request_scope import RequestScope

        try:
            scope = RequestScope.model_validate(interpretation, strict=True)
        except ValidationError:
            # An absent or malformed first reading cannot confer write authority.
            scope = RequestScope(mode="read", target="", products=[], forbid=[])
        if not self.emit("request_scope", scope.model_dump()):
            raise ToolFailure("cancelled", "Request was replaced before its first operation")
        return self.refresh_scope(ctx)

    def call(self, ctx, name, arguments):
        from grammosaic.errors import InvalidAuthorizationError
        from grammosaic.research.mandates import check_operation, performing
        from grammosaic.storage.workspace import TaskRow

        tool = self.tools.get(name)
        if tool is None:
            return super().call(ctx, name, arguments)
        effects = operation_effects(tool, arguments, ctx)
        if (name in {"code.workspace", "code.edit", "project.edit"}
                and self.workspace_reads_only and effects):
            raise ToolFailure("invalid_authorization", "This task may only inspect script files")
        if self.row.get("background_delivery") and not getattr(self, "research_delegation", False):
            from grammosaic.assistant.tools.types import background_operation

            if not background_operation(tool, arguments, ctx) and not (
                name == "workspace.report.generate" and not arguments.get("closure_record_id")
                and (not arguments.get("complete") or arguments.get("report_id"))
            ):
                raise ToolFailure(
                    "invalid_authorization", "Background delivery may read the original work "
                    "or complete an already requested report.",
                )
        if not effects:
            return super().call(ctx, name, arguments)
        with self.service.database.session() as session:
            task = session.get(TaskRow, ctx.task_id)
            if (not task or task.research_id != ctx.research_id
                    or task.generation != ctx.task_generation or task.status != "running"):
                raise ToolFailure("cancelled", "This operation no longer belongs to a live task")
            try:
                check_operation(session, task, effects)
            except InvalidAuthorizationError as exc:
                raise ToolFailure("invalid_authorization", str(exc)) from exc
        if (self.row.get("background_delivery") and not getattr(self, "research_delegation", False)
                and "report" in effects):
            from grammosaic.assistant.tasks.autoresearch import background_report_request

            if background_report_request(self.service, ctx) is None:
                raise ToolFailure(
                    "invalid_authorization", "This handoff cannot publish that report"
                )
        with performing(ctx.task_id, ctx.task_generation, effects):
            return super().call(ctx, name, arguments)

    def execute_handler(self, ctx, name, arguments, handler, parsed, *, timing):
        if name in {"web.fetch", "web.import_data"}:
            # A queued request may have lost web access. Already saved local
            # readings have returned before this point and incur no new transfer.
            if not web_allowed(self.service.database, ctx.owner, ctx.research_id, self.row):
                raise ToolFailure(
                    "invalid_authorization", "This request no longer permits web access"
                )
            timing["web_attempt"] = uuid4().hex
        # A deliberate second read can return the same immutable result.
        timing["invocation_id"] = uuid4().hex
        if ctx.native_origin:
            timing["model_call_id"], timing["callback_id"] = ctx.native_origin
        if name == "code.execute":
            # A committed run remains identifiable even if the connection
            # drops before the tool receipt or the next decision is recorded.
            timing["operation_id"] = timing["invocation_id"]
            ctx = replace(ctx, code_operation_id=timing["operation_id"])
        accepted = self.emit(
            "tool_started",
            {
                "tool": name,
                "arguments": arguments,
                **timing,
            },
        )
        if accepted is False:
            ctx.cancel()
            raise ToolFailure("cancelled", "Task stopped before tool execution")

        if name in {"web.fetch", "web.import_data"}:
            try:
                with measure(timing):
                    return handler(ctx, parsed)
            except ToolFailure as exc:
                if reason := getattr(exc, "reason", None):
                    timing["web_failure"] = reason
                raise

        @contextmanager
        def device():
            search_object = "变量" if name == "variables.semantic" else "文献"
            previous = None
            waiting = time.monotonic()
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
                timing["retrieval_wait_ms"] = timing.get("retrieval_wait_ms", 0) + round(
                    (time.monotonic() - waiting) * 1000
                )
                self.check(ctx)
                if previous is not None:
                    self.emit("progress", {"text": f"正在查找{search_object}"})
                yield
            finally:
                self.runtime.gpu.release()
        if name in {"variables.keyword", "variables.source.search", "variables.semantic",
                    "literature.catalogue", "literature.keyword", "literature.hybrid",
                    "literature.read", "literature.contents"}:
            start = time.monotonic()
            try:
                with measure(timing, device):
                    return handler(ctx, parsed)
            finally:
                timing["retrieval_ms"] = max(
                    0, round((time.monotonic() - start) * 1000) - timing.get("retrieval_wait_ms", 0)
                )
        if (getattr(self, "yield_to_question", False)
                and tool_effect(self.tools[name], arguments) != "read"):
            from grammosaic.research.task_admission import foreground_action

            with foreground_action(self.row["id"], self.generation):
                return handler(ctx, parsed)
        return handler(ctx, parsed)

    def on_tool_completed(self, ctx, name, arguments, result, started, *, timing):
        from grammosaic.research.evidence_readings import storable_selection

        if result.error and result.error.code == "cancelled" and ctx.cancelled.is_set():
            raise ToolFailure("cancelled", "Task stopped; late output discarded")
        # This invocation already committed this exact selection. The new event
        # records another attempt without serializing or updating its artifact.
        repeated_read = name == "evidence.result" and isinstance(
            ctx.results.get(result.result_ref), IssuedObservation
        )
        tool = self.tools.get(name)
        effect = tool_effect(tool, arguments) if tool else None
        from grammosaic.research.knowledge.access import transient

        protected_read = transient(
            {
                "tool": name,
                "object_ref": result.object_ref,
                "input": arguments,
                "data": result.data,
            },
            ctx.results,
        )
        accepted = self.runtime.store.write(
            self.row["id"],
            self.generation,
            "tool_completed",
            {
                "tool": name,
                "duration_ms": round((time.monotonic() - started) * 1000),
                **timing,
                "invocation_id": timing.get("invocation_id") or uuid4().hex,
                "status": result.status,
                "result_ref": result.result_ref,
                **({"object_ref": result.object_ref} if result.object_ref else {}),
                "error": result.error.model_dump() if result.error else None,
                **(
                    {"workspace_changed": True}
                    if result.status == "ok"
                    and effect in {"workspace_write", "research_action"}
                    and name != "research.ask"
                    and not (
                        name in {"knowledge.retain", "knowledge.copy", "knowledge.review"}
                        and result.data["value"].get("confirmation_required")
                    )
                    else {}
                ),
                **(
                    {"operation_id": arguments["operation_id"]}
                    if self.tools.get(name)
                    and self.tools[name].effect == "research_action"
                    and isinstance(arguments.get("operation_id"), str)
                    else {}
                ),
            },
            artifact=None
            if repeated_read or protected_read
            else storable_selection(result.model_dump(), ctx.results),
        )
        if (accepted is not False and result.status == "ok"
                and (delivery := getattr(self, "pages", None)) is not None):
            if name == "evidence.page":
                delivery.request(result)
            elif name.startswith("code."):
                # Only host-produced envelopes carry dependencies. Script output is untrusted.
                payload = result.data
                for item in payload.get("items", [payload.get("value")]):
                    if isinstance(item, dict) and item.get("image_dependencies"):
                        delivery.include_documents(item["image_dependencies"])
        return accepted

    def on_reused_read(self, ctx, result, arguments, started):
        accepted = self.emit(
            "evidence_reused",
            {
                "invocation_id": uuid4().hex,
                **({"model_call_id": ctx.native_origin[0], "callback_id": ctx.native_origin[1]}
                   if ctx.native_origin else {}),
                "tool": result.tool,
                "status": result.status,
                "arguments": arguments,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "result_ref": result.result_ref,
                **(
                    {"object_ref": reading_target(ctx.results[result.result_ref])}
                    if result.status == "ok"
                    else {}
                ),
                "reason": "Compatible source read already saved",
            },
        )
        if accepted is False:
            ctx.cancel()
            raise ToolFailure("cancelled", "Task stopped; late output discarded")


class ResearchModelSlots:
    """Serialize access to a study's model thread, including across service processes."""

    def __init__(self, database):
        self.database = database
        self.local_locks = {}
        self.lock = threading.Lock()

    @asynccontextmanager
    async def slot(self, research_id, cancelled, *, on_wait=None):
        path = self.database.sqlite_path
        if path is not None:
            folder = path.parent / ".research-model-locks"
            folder.mkdir(mode=0o700, exist_ok=True)
            lockfile = folder / hashlib.sha256(research_id.encode()).hexdigest()
            handle = lockfile.open("a")
            try:
                while True:
                    if cancelled.is_set():
                        raise RuntimeError("Task stopped before provider dispatch")
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if on_wait is not None:
                            on_wait()
                            on_wait = None
                        await asyncio.sleep(0.1)
                yield
            finally:
                handle.close()
        else:
            with self.lock:
                gate = self.local_locks.setdefault(research_id, threading.Lock())
            while not gate.acquire(blocking=False):
                if cancelled.is_set():
                    raise RuntimeError("Task stopped before provider dispatch")
                if on_wait is not None:
                    on_wait()
                    on_wait = None
                await asyncio.sleep(0.1)
            try:
                yield
            finally:
                gate.release()


class LoggedClient:
    def __init__(
        self, client, emit, cancelled, *, slots=None, research_id=None, receipt_deadline=None
    ):
        self.client, self.emit, self.cancelled = client, emit, cancelled
        self.thread = None
        self.pages = None

        self.slots = slots
        self.receipt_deadline = receipt_deadline
        self.research_id = research_id
        self.active_native_call = None

    async def respond(self, **kwargs):
        from grammosaic.platform.model_requests import ModelResponseError

        try:
            return await self._attempt(**kwargs)
        except ModelResponseError as exc:
            # The CLI drops this flag *before* sending turn/start. A timeout,
            # disconnect or missing response alone can never establish non-delivery.
            if (exc.code not in {"provider_connection", "provider_timeout"}
                    or (exc.metrics or {}).get("codex_not_sent") is not True
                    or self.cancelled.is_set()):
                raise
            if not self.emit("model_progress", {"state": "retrying", "code": exc.code}):
                raise
        # Re-enter admission, including any new question, stop or access change.
        # Leave a second failure to the researcher; don't recurse through respond.
        return await self._attempt(**kwargs)

    async def _attempt(self, **kwargs):
        if self.slots is None:
            return await self._respond(**kwargs)
        async with self.slots.slot(
            self.research_id, self.cancelled,
            on_wait=lambda: self.emit("model_progress", {"state": "queued"}),
        ):
            return await self._respond(**kwargs)

    async def respond_with_state(self, remember, **kwargs):
        """Commit the visible CLI definitions, prompt cursor and reply together."""
        if self.thread is None:
            result = await self.respond(**kwargs)
            remember(*result)
            return result
        with self.thread.with_receipt():
            return await self.respond(remember=remember, **kwargs)

    async def _respond(self, *, remember=None, **kwargs):
        if self.cancelled.is_set():
            raise RuntimeError("Task stopped before provider dispatch")
        # Log the effective CLI policy even for callers requesting a different effort.
        if getattr(self.client, "reasoning_effort", None):
            kwargs["thinking"] = self.client.reasoning_effort
        call_id = str(uuid4())
        if (native := kwargs.get("native")) is not None:
            native.model_call_id = call_id
        prepare_request = getattr(self.client, "prepare_request", None)
        from grammosaic.platform.model_requests import ModelResponseError, model_input_metrics

        try:
            tools = kwargs.get("tools")
            if callable(prepare_request):
                # Only this invocation may reuse the projection. A callback can
                # change the same thread's available tools before its next request.
                prepared = prepare_request(kwargs["input"], tools, kwargs.get("schema"))
                kwargs["prepared"] = prepared
                tools, input_metrics = prepared.tools, prepared.metrics
            else:
                input_metrics = model_input_metrics(kwargs["input"], tools, kwargs.get("schema"))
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
        # On restart a missing receipt for a resumed thread must break attribution
        # for that thread only. A new thread has no identity until the CLI starts it.
        thread = getattr(self.client, "thread_id", None)
        accepted = self.emit(
            "model_started",
            {
                "call_id": call_id,
                **({"codex_thread_id": thread} if isinstance(thread, str) and thread else {}),
                "name": kwargs["name"],
                **({"draft_title": True} if kwargs.get("draft_title") else {}),
                **({"tool_exchange": "native"} if native is not None else {}),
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
            # The journal retains periodic confirmations for responding. Writing
            # is a more specific observation of that same ongoing activity.
            if state == "writing":
                self.emit("model_progress", {"state": "responding", "writing": True})
                return
            self.emit("model_progress", {
                "state": state,
                **({"code": code} if code else {}),
            })

        reports_progress = hasattr(self.client, "on_progress")
        checkpoint = {"thread_checkpoint": self.thread.write_receipt} if remember else {}
        if native is not None and self.slots is not None:
            self.active_native_call = call_id
        if reports_progress:
            self.client.on_progress = on_progress
        try:
            call = asyncio.create_task(self.client.respond(**kwargs))
            while not call.done():
                await asyncio.wait({call}, timeout=0.2)
                if self.cancelled.is_set() and not call.done():
                    # Shutdown can allow the provider to finish. A user stop
                    # invalidates delivery immediately. Interrupt an accepted
                    # native turn and drain only its final accounting events.
                    if self.receipt_deadline and time.monotonic() < self.receipt_deadline():
                        continue
                    if native is not None and native.notify_question():
                        await asyncio.wait({call}, timeout=2)
                        if call.done():
                            break
                    call.cancel()
                    await asyncio.gather(call, return_exceptions=True)
                    raise RuntimeError("Provider outcome unknown after cancellation")
            result = await call
        except BaseException as exc:
            if "call" in locals() and not call.done():
                call.cancel()
                await asyncio.gather(call, return_exceptions=True)
            metrics = getattr(exc, "metrics", None)
            if metrics is None and ("call" in locals() and call.cancelled()):
                snapshot = getattr(self.client, "failure_metrics", None)
                if callable(snapshot):
                    metrics = snapshot()
            code = getattr(exc, "code", type(exc).__name__)
            outcome = "unknown"
            if (metrics or {}).get("codex_not_sent") is True:
                outcome = "not_sent"
            elif code in {
                "provider_invalid_prompt", "provider_content_refusal", "provider_access_denied",
                "provider_authentication", "provider_rate_limit", "provider_usage_limit",
            }:
                outcome = "rejected"
            failure = {
                "call_id": call_id,
                "code": code,
                "metrics": metrics,
                "outcome": outcome,
            }
            if isinstance(exc, ModelResponseError) and exc.response_body is not None:
                failure["response_body"] = exc.response_body
            if (remember and outcome != "not_sent" and self.pages is not None
                    and self.pages.has_unconfirmed_access()):
                # A sent turn may have retained an image or its derived text in
                # the CLI even when it never returned the matching grant receipt.
                # Retire the cursor (including any loan) with the failure event.
                self.thread.discard_projection()
            self.emit("model_failed", failure, **checkpoint)
            raise
        else:
            # A projection failure after receipt is not a provider failure. Keep
            # the original reply and usage even when the local update fails.
            try:
                if remember:
                    remember(*result)
            except Exception:
                self.thread.discard_projection()
                raise
            finally:
                accepted = self.emit(
                    "model_completed",
                    {
                        "call_id": call_id,
                        "response": result[0],
                        "tool_narration_public": False,
                        "metrics": result[1],
                    },
                    **checkpoint,
                )
            if self.cancelled.is_set() and self.receipt_deadline and self.receipt_deadline():
                # The receipt is durable but this attempt no longer owns delivery.
                # Keep this outside the failure handler so it is accounted once.
                raise RuntimeError("Service stopped after provider receipt")
            return (result[0], {**result[1], "call_id": call_id}) if accepted else result
        finally:
            self.active_native_call = None
            if reports_progress:
                self.client.on_progress = None
