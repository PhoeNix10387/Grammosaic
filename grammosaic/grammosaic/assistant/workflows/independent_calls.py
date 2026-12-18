"""Overlap public acquisition with work whose inputs are already available."""

import asyncio
from dataclasses import replace

from grammosaic.assistant.tools.dispatcher import REUSABLE_READS

_LOCAL = (REUSABLE_READS - {"web.fetch"}) | {"code.read", "code.artifact", "code.execute"}


def _group(agent, decisions, start, end):
    """One local operation at most. Other writes, unknowns and new references are barriers."""
    local = None
    pages = set()
    calls = []
    allowed = agent.requirements.allowed_tools
    for index in range(start, end):
        decision, key = decisions[index]
        step = getattr(decision, "step", None)
        if getattr(step, "kind", None) != "tool":
            break
        name = step.name
        if name not in agent.tools.tools or (allowed is not None and name not in allowed):
            break
        if name != "web.fetch" and (local is not None or name not in _LOCAL):
            break
        try:
            args = agent.call_arguments(step)
        except (ValueError, TypeError, KeyError):
            break  # Let the usual ordered path diagnose malformed inputs.
        if name == "web.fetch":
            if args["url"] in pages:
                break
            pages.add(args["url"])
        else:
            if name == "code.execute" and any(
                ref["reference"].partition("#")[0] not in agent.ctx.results
                for ref in args["input_refs"]
            ):
                break
            local = key
        calls.append((key, name, args))
    return calls if pages and local is not None else []


async def independent_calls(agent, decisions, start, end, refresh_research):
    """Each operation goes through ordinary authorization, reuse and durable execution.

    A web reader has its own observation index and trace, sharing only immutable
    readings and the stop signal. It cannot see the concurrent calculation. The
    caller processes both receipts in the submitted order before another decision.
    """
    if start + 1 >= end or agent.ctx.worker_scope or agent.requirements.background_delivery:
        return {}
    if not any(
        getattr(getattr(item, "step", None), "name", None) == "web.fetch"
        for item, _ in decisions[start : start + 2]
    ):
        return {}
    calls = _group(agent, decisions, start, end)
    if not calls:
        return {}
    key, name, args = next(call for call in calls if call[1] != "web.fetch")
    if name == "code.execute" and calls[0][0] != key:
        # Only the first step has passed the runner's usual refresh point.
        refresh_research()
    ctx = agent.ctx
    remote = replace(
        ctx, results=ctx.results.copy(), loaded_evidence_refs=ctx.loaded_evidence_refs.copy(),
        trace=[], progress=0,
    )

    def fetch():
        return {
            key: (args, agent.tools.call(remote, name, args))
            for key, name, args in calls if name == "web.fetch"
        }

    pending = asyncio.get_running_loop().run_in_executor(None, fetch)
    trace_start = len(ctx.trace)
    try:
        local = agent.tools.call(ctx, name, args)
        if not pending.done() and not ctx.cancelled.is_set():
            await asyncio.wait({pending}, timeout=0.5)
            if not pending.done() and not ctx.cancelled.is_set():
                agent.emit("progress", {"text": "正在等待网页原文"})
    finally:
        received = await pending
    agent.tools.check(ctx)
    received[key] = (args, local)
    for ref in remote.results:
        if ref in ctx.results:
            continue
        ctx.results[ref] = remote.results[ref]
        if ref in remote.loaded_evidence_refs:
            ctx.loaded_evidence_refs.add(ref)
    ctx.progress += remote.progress
    # Store events retain wall-clock completion order. The model and trace
    # retain request order, including when the page was a cache hit.
    offset = next(i for i, call in enumerate(calls) if call[0] == key)
    ctx.trace[trace_start:trace_start] = remote.trace[:offset]
    ctx.trace.extend(remote.trace[offset:])
    return received
