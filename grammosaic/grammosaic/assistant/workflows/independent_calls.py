"""Overlap independent source reads with one operation on already identified inputs."""

import asyncio
import json
from dataclasses import replace

from grammosaic.assistant.tasks.store import journal_reader
from grammosaic.assistant.tools.dispatcher import REUSABLE_READS

# Bound acquisition, not the number of sources in a research task. Numerical work
# always enters the existing scheduler; no parallel modification of a working file.
_MAX_READERS = 3
# A new source passage is independently readable, even where a previous
# response (e.g. an optional publication link) should not be reused.
_READERS = REUSABLE_READS | {"variables.source"}
_LOCAL = {"code.read", "code.artifact", "code.execute"}
_FIXED_FILES = {"upload", "run_input", "artifact", "chart_members", "common_sample", "source_table"}


def _ready(ctx, args):
    """Never speculate on a definition, mutable selection or an unseen diagnostic."""
    if args.get("workspace_entry") or args.get("assessment"):
        return False
    if any(item["kind"] not in _FIXED_FILES for item in args.get("files", ())):
        return False
    return all(
        item["reference"].partition("#")[0] in ctx.results for item in args.get("input_refs", ())
    )


def _group(agent, decisions, start, end):
    """Only a contiguous prefix. Never skip a write, unknown or unresolved reference."""
    local = False
    sources = set()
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
        reader = name in _READERS
        if (reader and len(sources) >= _MAX_READERS) or (
            not reader and (local or name not in _LOCAL)
        ):
            break
        try:
            args = agent.call_arguments(step)
            if reader:
                if (ref := args.get("source_ref")) and ref.partition("#")[
                    0
                ] not in agent.ctx.results:
                    break
                identity = (
                    args["url"].strip().partition("#")[0]
                    if name == "web.fetch"
                    else json.dumps(args, sort_keys=True, ensure_ascii=False)
                )
                if (name, identity) in sources:
                    break
                sources.add((name, identity))
            else:
                if name == "code.execute" and not _ready(agent.ctx, args):
                    break
                local = True
        except (ValueError, TypeError, KeyError, AttributeError):
            break  # Diagnose malformed input once in the normal, ordered path.
        calls.append((key, name, args))
    return calls if len(calls) > 1 else []


def _read(tools, ctx, name, args):
    try:
        return tools.call(ctx, name, args)
    finally:
        if name.startswith("literature."):
            tools.close()  # Close this thread's SQLite handles on their owning thread.


def _merge(ctx, reader, name):
    for ref, item in reader.results.items():
        if ref not in ctx.results:
            ctx.results[ref] = item
            if ref in reader.loaded_evidence_refs:
                ctx.loaded_evidence_refs.add(ref)
        elif ref in ctx.loaded_evidence_refs and ref not in reader.loaded_evidence_refs:
            # A deliberate parallel reread can return the very same reference.
            ctx.results[ref] = item
            ctx.loaded_evidence_refs.remove(ref)
    if name in reader.unavailable_tools:
        ctx.unavailable_tools[name] = reader.unavailable_tools[name]
    else:
        ctx.unavailable_tools.pop(name, None)
    ctx.progress += reader.progress


async def independent_calls(agent, decisions, start, end, refresh_research):
    """Share authorization and cancellation, never a mutable index or SQLite connection."""
    ctx = agent.ctx
    if start + 1 >= end or agent.requirements.background_delivery:
        return {}
    calls = _group(agent, decisions, start, end)
    if not calls:
        return {}
    local = next((c for c in calls if c[1] in _LOCAL), None)
    if local and local[1] == "code.execute" and calls[0][0] != local[0]:
        refresh_research()  # Only the first step passed the runner's refresh point.
    readers = {}
    loop = asyncio.get_running_loop()
    read = journal_reader(_read)
    for key, name, args in calls:
        if name in _READERS:
            remote = replace(
                ctx,
                results=ctx.results.copy(),
                trace=[],
                progress=0,
                loaded_evidence_refs=ctx.loaded_evidence_refs.copy(),
                unavailable_tools=ctx.unavailable_tools.copy(),
                observed_script_revisions=ctx.observed_script_revisions.copy(),
            )
            readers[key] = (
                remote,
                loop.run_in_executor(None, read, agent.tools, remote, name, args),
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
                    pages = all(name == "web.fetch" for _, name, _ in calls if name not in _LOCAL)
                    agent.emit(
                        "progress",
                        {"text": "正在等待网页原文" if pages else "正在等候资料核查结果"},
                    )
    finally:
        await pending
        # The event store records real completion order. Preserve every completed
        # sibling even if the task was stopped or a worker raised during dispatch.
        ordered = []
        for key, name, _ in calls:
            if key in readers:
                reader = readers[key][0]
                _merge(ctx, reader, name)
                ordered.extend(reader.trace)
            else:
                ordered.extend(ctx.trace[trace_start:])
        ctx.trace[trace_start:] = ordered
    agent.tools.check(ctx)
    return {
        key: (args, readers[key][1].result() if key in readers else outcome)
        for key, _, args in calls
    }
