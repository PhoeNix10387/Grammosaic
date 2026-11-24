"""Read a confirmed ordinary preparation before asking for one factual description."""

from pydantic import Field

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.app.research.contracts import Model
from grammosaic.assistant.tools.contracts import ToolResult
from grammosaic.assistant.tools.handlers.wide_inclusion import WIDE_VERSION
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import ConflictError


class OverviewTarget(Model):
    preparation_job_id: str
    source_preparation_id: str
    preparation_id: str
    expected_generation: int = Field(strict=True, ge=1)


class PreparationOverview(Model):
    preparation: PreparationOut
    response_variable_id: str
    predictor_variable_ids: list[str]
    wide_schema: ToolResult | None = None
    wide_summary: ToolResult | None = None
    availability: ToolResult | None = None
    data_gaps: list[str] = Field(default_factory=list)


def overview_context(overview):
    """Project only model input; persisted observations remain complete and readable."""
    from grammosaic.assistant.workflows.tool_feedback import compact

    value = overview.model_dump(mode="json")
    for field in ("wide_schema", "wide_summary", "availability"):
        if value[field] is not None:
            value[field] = compact(value[field], candidate_read=True)
    return value


def selected_roles(preparation):
    y = preparation.input.response_variable_id
    variables = preparation.input.variables
    xs = [v for v in variables if v != y]
    if variables.count(y) != 1 or len(set(variables)) != len(variables):
        raise ValueError("Overview needs exactly one prepared response and unique predictors")
    return y, xs


def read_overview(tools, ctx, target, emit, *, previous=None):
    """All identities are host supplied; each read retains the normal boundary checks."""
    target = OverviewTarget.model_validate(target, strict=True)
    tools.check(ctx)
    bridge = getattr(tools.service, "frozen_reviews", None)
    preparations = getattr(bridge, "preparations", None) or tools.preparations
    if preparations is None:
        raise ToolFailure("service_unavailable", "Owned preparation reader unavailable")
    saved = PreparationOut.model_validate(
        preparations.get(ctx.owner, ctx.research_id, target.preparation_job_id)
    )
    if (
        saved.research_id != ctx.research_id
        or saved.status != "ready"
        or saved.generation != target.expected_generation
        or saved.source_preparation_id != target.source_preparation_id
        or saved.preparation_id != target.preparation_id
    ):
        raise ConflictError("Overview must use the original ready preparation and generation")
    y, xs = selected_roles(saved)
    if saved.ordinary_version != WIDE_VERSION:
        raise ConflictError("Only the current single-wide preparation is supported")
    prior = PreparationOverview.model_validate(previous) if previous else None
    if prior and prior.preparation != saved:
        prior = None
    overview = PreparationOverview(
        preparation=saved, response_variable_id=y, predictor_variable_ids=xs
    )

    def persist():
        tools.check(ctx)
        if emit("data_overview", overview.model_dump(mode="json")) is False:
            raise ToolFailure("cancelled", "Stopped overview; late data discarded")

    persist()
    reads = (
        ("wide_schema", "data.wide_schema", {"preparation_job_id": saved.id}),
        ("wide_summary", "data.wide_summary", {"preparation_job_id": saved.id}),
        ("availability", "data.availability", {"preparation_job_id": saved.id}),
    )
    for field, name, arguments in reads:
        tools.check(ctx)
        cached = getattr(prior, field) if prior else None
        anchor = "wide_schema"
        if (
            field != anchor
            and cached is not None
            and cached.status == "ok"
            and getattr(prior, anchor) is not None
            and getattr(prior, anchor).status == "ok"
            and getattr(overview, anchor).status == "ok"
            and getattr(prior, anchor).data == getattr(overview, anchor).data
        ):
            result = cached
            ctx.results[result.result_ref] = result.model_dump(mode="json")
            if emit("overview_evidence_reused", result.model_dump(mode="json")) is False:
                raise ToolFailure("cancelled", "Stopped overview; late data discarded")
        else:
            result = tools.call(ctx, name, arguments)
        if result.error and result.error.code in {"cancelled", "stale_version"}:
            raise ToolFailure(result.error.code, result.error.user_message)
        if result.status == "ok":
            owned = result.data["value"]
            if owned["preparation_job_id"] != saved.id or owned["generation"] != saved.generation:
                raise ConflictError("Overview reader returned another preparation")
        elif result.status != "ok":
            overview.data_gaps.append(
                name + ": " + (result.error.user_message if result.error else result.status)
            )
        setattr(overview, field, result)
        persist()
    return overview


def validate_overview(tools, ctx, overview):
    """Discard late prose if its original ready preparation has changed."""
    tools.check(ctx)
    bridge = getattr(tools.service, "frozen_reviews", None)
    preparations = getattr(bridge, "preparations", None) or tools.preparations
    current = PreparationOut.model_validate(
        preparations.get(ctx.owner, ctx.research_id, overview.preparation.id)
    )
    if current != overview.preparation:
        raise ConflictError("Original preparation changed during description; late text discarded")


def refresh_overview(tools, ctx, overview, emit):
    """Fold successful ordinary-loop rereads into their original prepared-data facts."""
    validate_overview(tools, ctx, overview)
    fields = {
        "data.wide_schema": "wide_schema",
        "data.wide_summary": "wide_summary",
        "data.availability": "availability",
    }
    for value in ctx.results.values():
        name = value.get("tool")
        if name not in fields or value.get("status") != "ok":
            continue
        arguments = value.get("input", {})
        expected = (
            tools.tools[name]
            .input.model_validate({"preparation_job_id": overview.preparation.id})
            .model_dump()
        )
        if tools.tools[name].input.model_validate(arguments).model_dump() != expected:
            continue
        owned = value["data"]["value"]
        if (
            owned["preparation_job_id"] != overview.preparation.id
            or owned["generation"] != overview.preparation.generation
        ):
            continue
        setattr(overview, fields[name], ToolResult.model_validate(value))
    overview.data_gaps = []
    for name, field in fields.items():
        result = getattr(overview, field)
        if result is None or result.status != "ok":
            overview.data_gaps.append(
                name
                + ": "
                + (result.error.user_message if result and result.error else "unavailable")
            )
    tools.check(ctx)
    if emit("data_overview", overview.model_dump(mode="json")) is False:
        raise ToolFailure("cancelled", "Stopped overview; late data discarded")
