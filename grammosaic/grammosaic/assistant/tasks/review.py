"""Commission one independent reading without opening another research workflow."""

import asyncio
from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace
from uuid import uuid4

from grammosaic.assistant.tasks.execution import LoggedClient
from grammosaic.assistant.tools.review_sources import load_sources
from grammosaic.assistant.tools.types import ToolFailure, digest
from grammosaic.assistant.workflows.review_protocol import build_request, parse_response
from grammosaic.errors import InvalidAuthorizationError
from grammosaic.platform.codex_usage import CODEX_FIELDS
from grammosaic.research.mandates import check_operation
from grammosaic.research.review_calculation import run_review_calculation
from grammosaic.research.task_admission import yield_if_queued


def _admit(host, ctx, compute):
    store = host.runtime.store
    host.check(ctx)
    if (not ctx.task_id or not ctx.task_generation or host.row.get("background_delivery")
            or ctx.task_id != host.row["id"] or ctx.task_generation != host.generation):
        raise ToolFailure("invalid_authorization", "Only a foreground request can start review.")
    with store.database.session() as session:
        task = store.owned(session, ctx.owner, ctx.research_id, ctx.task_id)
        if task.generation != ctx.task_generation or task.status != "running":
            raise ToolFailure("cancelled", "Review belongs to an inactive request")
        if task.payload.get("background_delivery"):
            raise ToolFailure("invalid_authorization", "No commissioning on background delivery.")
        yield_if_queued(session, task)
        if compute:
            try:
                check_operation(session, task, {"compute"}, review=True)
            except InvalidAuthorizationError as exc:
                raise ToolFailure("invalid_authorization", str(exc)) from exc


class _ReviewSlots:
    """Revalidate after admission to the study slot, including on an unsent retry."""

    def __init__(self, slots, recheck):
        self.slots, self.recheck = slots, recheck

    @asynccontextmanager
    async def slot(self, *args, **kwargs):
        async with self.slots.slot(*args, **kwargs) if self.slots else nullcontext():
            await asyncio.to_thread(self.recheck)
            yield


async def _ask(host, ctx, args, packet, review_id, calls, recheck, calculation=None):
    """Only the immutable selection enters the separate client. Never bind a thread."""
    can_run = args.allow_calculation and calculation is None
    request = build_request(
        mode=args.mode, question=args.question, conditions=args.conditions,
        argument=args.argument, readings=packet.readings,
        allow_calculation=can_run, calculation=calculation,
    )
    client = host.review_factory()
    if client is host.review_parent.client or getattr(client, "persistent", False):
        raise ToolFailure("service_unavailable", "A separate, stateless reader is required.")
    stage = "after_calculation" if calculation is not None else "initial"

    def emit(kind, data):
        if kind == "model_started":
            calls.append(data["call_id"])
        if (kind in {"model_completed", "model_failed"}
                and getattr(client, "activity_source", None) == "surrogate"
                and data.get("outcome") != "not_sent"):
            metrics = data.get("metrics") or {}
            if not (metrics.get("codex_thread_usage") or metrics.get("codex_not_sent")
                    or all(isinstance(metrics.get(key), int) for key in CODEX_FIELDS)):
                data = {**data, "metrics": {**metrics, "codex_usage_incomplete": True}}
        return host.emit(kind, {**data, "review_id": review_id, "review_step": stage})

    # A live native callback is already inside the serial study slot. A stepped
    # response has released it. Neither branch accepts a model-supplied exemption.
    slots = host.runtime.model_slots if getattr(client, "metered", False) is True else None
    active = host.review_parent.active_native_call
    if ctx.native_origin and active and ctx.native_origin[0] == active:
        slots = None
    logged = LoggedClient(
        client, emit, ctx.cancelled, slots=_ReviewSlots(slots, recheck),
        research_id=ctx.research_id, receipt_deadline=host.review_parent.receipt_deadline,
    )
    try:
        response, _ = await logged.respond(owner_id=ctx.owner, **request)
        return parse_response(response, readings=packet.readings, allow_calculation=can_run)
    except (ValueError, RuntimeError, OSError) as exc:
        await asyncio.to_thread(_admit, host, ctx, args.allow_calculation)
        raise ToolFailure(
            "service_unavailable", "No usable independent assessment. Do not presume agreement."
        ) from exc
    finally:
        if close := getattr(client, "close", None):
            await close()


def review(host, ctx, args):
    """Run on a dispatcher worker. Send model requests on the parent task's loop."""
    _admit(host, ctx, args.allow_calculation)
    try:
        caller = asyncio.get_running_loop()
    except RuntimeError:
        caller = None
    if (not getattr(host, "review_factory", None) or not host.review_loop.is_running()
            or host.review_loop is caller):
        raise ToolFailure("service_unavailable", "No separate reader in this task")
    # Issued observations are immutable. Pin the receipt map as well so a worker
    # never resolves a selection through another callback's later tool reads.
    sources = replace(
        ctx, results=ctx.results.copy(), loaded_evidence_refs=ctx.loaded_evidence_refs.copy()
    )
    packet = load_sources(host.service, sources, args.sources)
    # Different receipt addresses may send the same readings. Include ordered
    # scopes and all bytes available for calculation, even beyond the visible text.
    signature = digest([
        args.model_dump(exclude={"sources"}), packet.readings,
        [r["selection_sha256"] for r in packet.origins],
    ])
    with ctx.lock:
        if signature in host.review_attempts:
            raise ToolFailure(
                "conflict", "This question and evidence were already submitted in this turn. "
                "Use the prior outcome or explain any unresolved uncertainty."
            )
        host.review_attempts.add(signature)
    rid = uuid4().hex
    calls = []

    def recheck():
        try:
            current = load_sources(host.service, sources, args.sources)
        except ToolFailure:
            current = None
        _admit(host, ctx, args.allow_calculation)
        if current != packet:
            raise ToolFailure(
                "invalid_reference", "Review stopped because a selection changed or is no longer "
                "available. Reopen the original sources before requesting another review.",
            )

    def ask(calculation=None):
        _admit(host, ctx, args.allow_calculation)
        pending = _ask(host, ctx, args, packet, rid, calls, recheck, calculation)
        return asyncio.run_coroutine_threadsafe(pending, host.review_loop).result()

    assessment = ask()
    calculation = None
    if assessment["kind"] == "calculation":
        def stopped():
            if ctx.cancelled.is_set():
                return True
            _admit(host, ctx, True)
            return False

        recheck()
        result = run_review_calculation(
            host.service, ctx.owner, ctx.research_id, inputs=packet.files,
            language=assessment["language"], script=assessment["script"], cancelled=stopped,
            before_run=recheck,
        )
        _admit(host, ctx, True)
        if result["status"] == "cancelled":
            raise ToolFailure("service_unavailable", "The independent calculation was interrupted.")
        calculation = {**result, "language": assessment["language"], "script": assessment["script"]}
        assessment = ask(calculation)

    recheck()
    return {
        "review_id": rid, "mode": args.mode, "question": args.question,
        "sources": packet.origins, "assessment": assessment, "model_calls": calls,
        "calculation": calculation,
        "scope": "Opinion on these selections only. Verify against the originals. "
                 "This adds no independent observations or adoption.",
    }
