"""Read the host-owned frozen relationship; never substitute live data or authorize runs."""

import json
from contextlib import suppress
from typing import Literal

from pydantic import Field, JsonValue, ValidationError

from grammosaic.app.relationships.contracts import (
    ContributionRequest,
    OwnedInput,
    OwnedPredictiveReview,
    PlanOut,
    RetryPredictiveCheck,
    StartLocalESS,
)
from grammosaic.app.research.contracts.analysis import RelationshipFocus
from grammosaic.assistant.relationship_versions import (
    parse_result_view,
)
from grammosaic.assistant.tools.contracts import Model
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import InvalidInputError, StaleVersionError
from grammosaic.modeling.methods import additive_contracts as additive
from grammosaic.modeling.methods.relationship_types import ArtifactLocation


class PredictiveRetry(RetryPredictiveCheck):
    job_id: str = Field(min_length=1)
    kind: Literal["prior", "posterior"]
    excerpt: str | None = Field(default=None, min_length=1)


class StartESS(StartLocalESS):
    job_id: str = Field(min_length=1)
    excerpt: str | None = Field(default=None, min_length=1)


class PlanReference(Model):
    plan_id: str = Field(
        description="Compiled numerical plan ID: use the non-null analysis_plan_id from "
        "workspace.read plans[] or workspace.plan.read, not the editable workspace plan ID."
    )
    revision: int | None = Field(
        default=None,
        description="Saved compiled specification revision; null or omission reads the latest. "
        "Reading a specification does not check sample support.",
    )


class ResultReference(Model):
    result_id: str = Field(
        description="Application saved-result handle (analysis_result / saved_result.id); "
        "not the content result ID or an evidence reference."
    )


class ResultReading(ResultReference):
    reading: Literal["findings", "detail"] = Field(
        default="detail",
        description="Use findings for ordinary result questions, detail for a technical audit.",
    )


class ModelComparisonInput(Model):
    left: ResultReference
    right: ResultReference


class FamilyOptionsReference(ResultReference):
    contrast_id: str | None = None


class FamilyComparisonReference(ResultReference):
    family_root: str
    comparison_family_root: str | None = None
    contrast_id: str


def family_evidence(service, ctx, args, *, comparison=False):
    """Selected derived values become ordinary saved tool evidence with original identities."""
    owned = service.relationships.owned_result_reference(ctx.owner, ctx.research_id, args.result_id)
    input_id = owned["input_id"]
    content_result_id = owned["content_result_id"]
    if comparison:
        from grammosaic.modeling.methods.additive_contracts import FamilyComparisonRequest

        value = service.relationships.family_comparison(
            ctx.owner,
            ctx.research_id,
            args.result_id,
            input_id,
            content_result_id,
            FamilyComparisonRequest(
                family_root=args.family_root,
                comparison_family_root=args.comparison_family_root,
                contrast_id=args.contrast_id,
            ),
        )
    else:
        value = service.relationships.family_options(
            ctx.owner,
            ctx.research_id,
            args.result_id,
            input_id,
            content_result_id,
            args.contrast_id,
        )
    return {"value": value}


class AnalysisEvidence(Model):
    value: dict[str, JsonValue]
    binding: RelationshipFocus
    method: dict[str, JsonValue]


class ResultEvidence(AnalysisEvidence):
    findings: dict[str, JsonValue] | None = None


def result_evidence(service, ctx, args):
    from grammosaic.modeling.methods.method_reading import method_reading

    owned = service.relationships.resolve_result(ctx.owner, ctx.research_id, args.result_id)
    value = owned["value"]
    parse_result_view(value)
    plan = owned["plan"]
    findings = None
    if getattr(args, "reading", None) == "findings":
        from grammosaic.assistant.workflows.result_reading import fit_findings

        measurements = service.relationships.fit_measurements(
            ctx.owner, ctx.research_id, owned["input_job_id"], value["input"]["input_id"]
        )
        findings = fit_findings(value, measurements)
    return {
        **({"findings": findings} if findings is not None else {}),
        "value": value,
        "method": method_reading(plan["specification"]),
        "binding": {
            "analysis_contract": plan["specification"]["version"],
            "analysis_plan": plan["id"],
            "analysis_revision": plan["revision"],
            "analysis_input_job": owned["input_job_id"],
            "analysis_input_id": value["input"]["input_id"],
            "analysis_result": owned["id"],
            "analysis_content_result_id": value["result_id"],
        },
    }


def plan_evidence(service, config, ctx, args):
    from grammosaic.modeling.methods.method_reading import method_reading

    plan = PlanOut.model_validate(
        service.relationships.plan(ctx.owner, ctx.research_id, args.plan_id, args.revision),
        strict=True,
    )
    return {
        "value": {
            "version": "relationship-plan-evidence-v1",
            "plan": plan.model_dump(mode="json"),
            "input_binding": None,
            "support_check": "not_checked",
            "limitations": [
                "A saved specification is not a support check or execution authorization."
            ],
            "execution_authorized": False,
        },
        "method": method_reading(plan.specification.model_dump(mode="json")),
        "binding": {
            "analysis_contract": plan.specification.version,
            "analysis_plan": plan.id,
            "analysis_revision": plan.revision,
            "analysis_input_job": None,
            "analysis_input_id": None,
            "analysis_result": None,
            "analysis_content_result_id": None,
        },
    }


class FrozenInput(Model):
    input_job_id: str = Field(description="Application input job handle (analysis_input_job).")


class MeasurementInput(FrozenInput):
    variable_id: str


class ContributionsInput(FrozenInput):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=200)
    scope: additive.Scope | None = None


class LocationInput(FrozenInput):
    location: ArtifactLocation
    result_id: str | None = None


class PredictiveInput(FrozenInput):
    kind: Literal["prior", "posterior"]
    result_id: str | None = Field(
        default=None,
        description="Application saved-result handle for posterior checks; null for prior.",
    )


class PredictiveOutput(Model):
    value: OwnedPredictiveReview


class AnalysisTools:
    def analysis_ess_calculate(self, ctx, args: StartESS):
        self.check(ctx)
        command = StartLocalESS.model_validate(args.model_dump(exclude={"job_id", "excerpt"}))
        return {
            "value": self.service.relationships.start_ess(
                ctx.owner,
                ctx.research_id,
                args.job_id,
                command,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
                authorization_excerpt=args.excerpt,
            )
        }

    def analysis_predictive_retry(self, ctx, args: PredictiveRetry):
        self.check(ctx)
        command = RetryPredictiveCheck.model_validate(
            args.model_dump(exclude={"job_id", "kind", "excerpt"})
        )
        return {
            "value": self.service.relationships.retry_predictive(
                ctx.owner,
                ctx.research_id,
                args.job_id,
                args.kind,
                command,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
                authorization_excerpt=args.excerpt,
            )
        }

    def analysis_predictive(self, ctx, args):
        input_owned = self.service.relationships.owned_input_reference(
            ctx.owner, ctx.research_id, args.input_job_id
        )
        input_id = input_owned["input_id"]
        handle = args.result_id
        result = (
            self.service.relationships.owned_result_reference(ctx.owner, ctx.research_id, handle)
            if handle and args.kind == "posterior"
            else None
        )
        content = result["content_result_id"] if result else None
        try:
            review = self.service.relationships.predictive_review(
                ctx.owner,
                ctx.research_id,
                args.input_job_id,
                input_id,
                args.kind,
                result_handle=handle,
                content_result_id=content,
            )
        except InvalidInputError as error:
            if args.kind == "prior" and handle is not None:
                raise InvalidInputError(
                    str(error)
                    + "请以以下参数重试 analysis.predictive："
                    + json.dumps(
                        {
                            "input_job_id": args.input_job_id,
                            "kind": args.kind,
                            "result_id": None,
                        },
                        ensure_ascii=False,
                    )
                ) from error
            raise
        owned = OwnedPredictiveReview.model_validate(review, strict=True)
        if (
            owned.input_job_id != args.input_job_id
            or owned.input_id != input_id
            or owned.kind != args.kind
            or owned.result_handle != handle
            or owned.content_result_id != content
            or (owned.status == "complete") != (owned.value is not None)
            or owned.value is not None
            and (
                owned.value.kind != args.kind
                or owned.value.input_id != input_id
                or owned.value.result_id != content
            )
        ):
            raise StaleVersionError("预测读取返回不同的原输入／结果或状态。")
        return PredictiveOutput(value=owned)

    def analysis_input(self, ctx, args):
        owned = OwnedInput.model_validate(
            self.service.relationships.resolve_input(ctx.owner, ctx.research_id, args.input_job_id),
            strict=True,
        )
        input_id = owned.value.input_id
        if (
            owned.job.id != args.input_job_id
            or owned.job.kind != "input"
            or owned.job.status != "ready"
            or owned.job.research_id != ctx.research_id
            or owned.job.input_id != input_id
            or owned.value.input_id != input_id
            or owned.job.plan_id != owned.plan.id
            or owned.job.revision != owned.plan.revision
            or owned.value.contract != owned.plan.specification.version
        ):
            raise StaleVersionError("冻结输入的身份或规格修订已改变。")
        return {"value": owned.model_dump(mode="json")}

    def analysis_measurement(self, ctx, args):
        input_id = self.service.relationships.owned_input_reference(
            ctx.owner, ctx.research_id, args.input_job_id
        )["input_id"]
        return {
            "value": self.service.relationships.measurement(
                ctx.owner, ctx.research_id, args.input_job_id, input_id, args.variable_id
            )
        }

    def analysis_contributions(self, ctx, args):
        input_id = self.service.relationships.owned_input_reference(
            ctx.owner, ctx.research_id, args.input_job_id
        )["input_id"]
        command = ContributionRequest.model_validate(
            {**args.model_dump(exclude={"input_job_id"}), "input_id": input_id}
        )
        return {
            "value": self.service.relationships.contributions(
                ctx.owner, ctx.research_id, args.input_job_id, command
            )
        }

    def analysis_location(self, ctx, args):
        input_id = self.service.relationships.owned_input_reference(
            ctx.owner, ctx.research_id, args.input_job_id
        )["input_id"]
        if args.location.input_id != input_id:
            raise InvalidInputError("来源定位不属于指定输入。")
        if args.location.model_dump(mode="json") not in issued_locations(ctx.results):
            raise ToolFailure(
                "invalid_reference",
                "Use an exact ArtifactLocation issued by analysis.input/"
                "result/measurement/contributions; do not invent artifact/pointer or use '/' "
                "as a root locator.",
            )
        return {
            "value": self.service.relationships.location(
                ctx.owner,
                ctx.research_id,
                args.input_job_id,
                args.location,
                result_handle=args.result_id,
            )
        }


def issued_locations(results):
    """Read locator identities from saved envelopes, without resolving or changing sources."""
    locations = []

    def visit(value):
        if isinstance(value, dict):
            if {"input_id", "artifact", "pointer"} <= set(value):
                with suppress(ValidationError):
                    locations.append(
                        ArtifactLocation.model_validate(
                            value,
                            strict=True,
                        ).model_dump(mode="json")
                    )
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    for result in results.values():
        if result.get("status") == "ok" and result.get("tool") in {
            "analysis.input",
            "analysis.result",
            "analysis.family_options",
            "analysis.family_comparison",
            "analysis.model_comparison",
            "analysis.measurement",
            "analysis.contributions",
        }:
            visit(result.get("data"))
    return locations


def model_comparison_evidence(service, ctx, args):
    from grammosaic.app.relationships.comparison import ModelComparisonRequest

    references = {}
    for side in ("left", "right"):
        handle = getattr(args, side).result_id
        owned = service.relationships.owned_result_reference(ctx.owner, ctx.research_id, handle)
        references[side] = {
            "result_id": handle,
            "input_id": owned["input_id"],
            "content_result_id": owned["content_result_id"],
        }
    return service.relationships.comparison(
        ctx.owner, ctx.research_id, ModelComparisonRequest(**references)
    )
