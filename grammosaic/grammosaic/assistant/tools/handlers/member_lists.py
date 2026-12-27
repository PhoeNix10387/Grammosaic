"""Reuse exact study selections without passing long row identifiers through the model."""

from typing import Literal

from pydantic import Field, ValidationError

from grammosaic.assistant.tools.contracts import ObjectOutput
from grammosaic.assistant.tools.types import Tool, ToolFailure
from grammosaic.platform.contracts import Model
from grammosaic.research import member_lists as lists


class ListReading(Model):
    ref: str | None = Field(default=None, min_length=1)
    view: Literal["members", "added", "removed"] = "members"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


class KeepSelection(Model):
    title: str = Field(min_length=1, max_length=160)
    source_ref: str | None = Field(default=None, min_length=1)
    alongside_ref: str | None = Field(default=None, min_length=1)
    rule: lists.SelectionRule | None = None


class SaveList(Model):
    command: KeepSelection | lists.ReapplyMemberList


def read(service, ctx, args):
    if args.ref is None:
        records = lists.directory(service, ctx.owner, ctx.research_id)
        result = {}
        key = "lists"
    else:
        page = lists.read_list(service, ctx.owner, ctx.research_id, args.ref)
        result = {"summary": page.summary.model_dump(mode="json")}
        if page.rule_columns:
            result["rule_columns"] = [
                column.model_dump(mode="json") for column in page.rule_columns
            ]
        key = args.view
        records = getattr(page, key)
    end = args.offset + args.limit
    result[key] = [item.model_dump(mode="json") for item in records[args.offset : end]]
    return {
        "value": {
            **result,
            "total": len(records),
            "next_offset": end if end < len(records) else None,
        }
    }


def _selection(tools, ctx, ref):
    if ref is None:
        return None
    tools.references(ctx, [ref])
    receipt = ctx.results[ref.partition("#")[0]]
    if receipt["tool"] == "workspace.reference" and "#" not in ref:
        request = receipt["data"]["value"].get("request") or {}
        if request.get("kind") in {"code", "exploration"}:
            return request
    raise ToolFailure(
        "invalid_reference", "Use the workspace.reference result_ref of the selection."
    )


def save(tools, ctx, args):
    command = args.command
    if isinstance(command, KeepSelection):
        try:
            command = lists.KeepMemberList(
                title=command.title,
                source=_selection(tools, ctx, command.source_ref),
                alongside=_selection(tools, ctx, command.alongside_ref),
                rule=command.rule,
            )
        except ValidationError as exc:
            raise ToolFailure("invalid_input", exc.errors()[0]["msg"]) from exc
        operation = lists.keep
    else:
        operation = lists.reapply
    page = operation(
        tools.service,
        ctx.owner,
        ctx.research_id,
        command,
        task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
    )
    return {"value": page.summary.model_dump(mode="json")}


def register(tools):
    tools.tools["exploration.lists"] = Tool(
        "exploration.lists",
        "Omit ref to find saved lists. Supply a list ref to page through original members, "
        "added or removed records. Use the exact ref as member_list_ref in exploration.read "
        "query or a materials input to hold membership fixed across measurements.",
        ListReading,
        ObjectOutput,
        lambda ctx, args: read(tools.service, ctx, args),
        discovery_summary="Find fixed lists and read members, rules or changes between editions.",
    )
    tools.tools["exploration.lists.save"] = Tool(
        "exploration.lists.save",
        "Save only on request or when needed to reuse this selection. Supply command with "
        "title and source_ref (workspace.reference result_ref of an original exploration "
        "or chart selection, alongside_ref for its second chart) or rule (sample_ref and "
        "audit conditions as in exploration.diagnose). If both are given they must agree. "
        "Only for an explicit request to reapply conditions, supply command with just ref "
        "and the new sample_ref. Compare additions and removals before interpreting changes.",
        SaveList,
        ObjectOutput,
        lambda ctx, args: save(tools, ctx, args),
        "workspace_write",
        discovery_summary="Save originals or conditions, or explicitly reapply a rule.",
    )
