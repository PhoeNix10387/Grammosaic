"""Overlap public acquisition with work whose inputs are already available."""

import asyncio
from dataclasses import replace

from grammosaic.assistant.tools.dispatcher import REUSABLE_READS

_LOCAL = (REUSABLE_READS - {"web.fetch"}) | {"code.read", "code.artifact", "code.execute"}
_CONCURRENT_PAGES = 3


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
            url = args["url"].strip().partition("#")[0]
            if url in pages or len(pages) >= _CONCURRENT_PAGES:
                break
            pages.add(url)
        else:
            if name == "code.execute" and any(
                ref["reference"].partition("#")[0] not in agent.ctx.results
                for ref in args["input_refs"]
            ):
                break
            local = key
        calls.append((key, name, args))
    return calls if pages and len(calls) > 1 else []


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
    local = next((c for c in calls if c[1] != "web.fetch"), None)
    if local and local[1] == "code.execute" and calls[0][0] != local[0]:
        # Only the first step has passed the runner's usual refresh point.
        refresh_research()
    ctx = agent.ctx
    readers = {}
    loop = asyncio.get_running_loop()
    for key, name, args in calls:
        if name == "web.fetch":
            remote = replace(
                ctx, results=ctx.results.copy(),
                loaded_evidence_refs=ctx.loaded_evidence_refs.copy(), trace=[], progress=0,
            )
            readers[key] = (
                remote, loop.run_in_executor(None, agent.tools.call, remote, name, args)
            )
    trace_start = len(ctx.trace)
    pending = asyncio.gather(*(job for _, job in readers.values()), return_exceptions=True)
    try:
        if local:
            _, name, args = local
            outcome = agent.tools.call(ctx, name, args)
            if not ctx.cancelled.is_set():
                await asyncio.wait({pending}, timeout=0.5)
                if not pending.done() and not ctx.cancelled.is_set():
                    agent.emit("progress", {"text": "正在等待网页原文"})
    finally:
        await pending
    agent.tools.check(ctx)
    # Store events retain wall-clock completion order. The model and trace
    # retain request order, including when the page was a cache hit.
    local_trace = ctx.trace[trace_start:]
    ordered, received = [], {}
    for key, name, args in calls:
        if name != "web.fetch":
            ordered.extend(local_trace)
            received[key] = args, outcome
            continue
        remote, job = readers[key]
        received[key] = args, job.result()
        ordered.extend(remote.trace)
        for ref, item in remote.results.items():
            if ref not in ctx.results:
                ctx.results[ref] = item
                if ref in remote.loaded_evidence_refs:
                    ctx.loaded_evidence_refs.add(ref)
        ctx.progress += remote.progress
    ctx.trace[trace_start:] = ordered
    return received
