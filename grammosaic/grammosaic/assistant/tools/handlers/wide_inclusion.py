"""Owned single-table and inclusion reads; control identities come from the host."""

from pydantic import Field, TypeAdapter

from grammosaic.app.evidence.references import resolve
from grammosaic.app.preparations import wide as wide_service
from grammosaic.app.preparations import wide_contracts as wide
from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.app.relationships import inclusion_contracts as inclusion
from grammosaic.app.relationships.contracts import JobOut
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.data.samples.analysis_wide_reader import WideQuery
from grammosaic.data.samples.frozen_review_types import FrozenLocation
from grammosaic.errors import InvalidInputError, StaleVersionError
from grammosaic.modeling.methods.inclusion_types import InclusionLocation, InclusionMemberQuery
from grammosaic.platform.contracts import Model

WIDE_VERSION = "analysis-wide-preparation-v1"
WIDE_READS = {
    "data.wide_schema",
    "data.wide_measurement",
    "data.wide_summary",
    "data.wide_page",
    "data.availability",
}
INCLUSION_READS = {
    "inclusion.list",
    "inclusion.result",
    "inclusion.members",
    "inclusion.source",
    "inclusion.predictive",
}


class WideInput(Model):
    preparation_job_id: str
    query: WideQuery = Field(default_factory=WideQuery)


class WideMeasurementInput(Model):
    preparation_job_id: str
    variable_id: str = Field(min_length=1)


class WidePageInput(WideInput):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)


class InclusionInput(Model):
    job_id: str


class InclusionMembersInput(InclusionInput):
    query: InclusionMemberQuery = Field(default_factory=InclusionMemberQuery)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)


InclusionPhase = inclusion.InclusionPredictiveRequest.model_fields["kind"].annotation


class InclusionPredictiveInput(InclusionInput):
    kind: InclusionPhase


class InclusionSourceInput(Model):
    evidence_ref: str


def inclusion_source(ctx, reference):
    root = reference.partition("#")[0]
    original = ctx.results.get(root)
    if (
        not original
        or original.get("status") != "ok"
        or original["tool"]
        not in {
            "inclusion.result",
            "inclusion.members",
            "inclusion.predictive",
        }
    ):
        raise ValueError("Choose a source issued by the original inclusion read")
    location = TypeAdapter(InclusionLocation | FrozenLocation).validate_python(
        resolve(ctx.results, reference), strict=True
    )
    return original["input"]["job_id"], location


class WideInclusionTools:
    def _wide(self, ctx, args, operation, request, output):
        preparations = (
            getattr(self.service.frozen_reviews, "preparations", None) or self.preparations
        )
        if preparations is None:
            raise ToolFailure("service_unavailable", "Owned preparation reader unavailable")
        saved = preparations.get(ctx.owner, ctx.research_id, args.preparation_job_id)
        bridge = getattr(self.service, "frozen_reviews", None)
        if bridge is None:
            raise ToolFailure("service_unavailable", "Owned wide reader unavailable")
        if operation != "availability" and saved.get("ordinary_version") != WIDE_VERSION:
            raise FrozenAccessError("single_wide_format_required", status_code=422)
        command = request.model_validate(
            {
                **args.model_dump(exclude={"preparation_job_id"}),
                "source_preparation_id": saved["source_preparation_id"],
                "preparation_id": saved["preparation_id"],
                "expected_generation": saved["generation"],
            },
            strict=True,
        )
        owned = output.model_validate(
            wide_service.read(bridge, ctx.owner, ctx.research_id, saved["id"], command, operation),
            strict=True,
        )
        if owned.preparation_job_id != saved["id"] or owned.generation != saved["generation"]:
            raise StaleVersionError("Wide reader returned another original preparation")
        return {"value": owned.model_dump(mode="json")}

    def wide_schema(self, ctx, args):
        return self._wide(ctx, args, "schema", wide.WideRead, wide.OwnedWideSchema)

    def wide_measurement(self, ctx, args):
        return self._wide(
            ctx, args, "measurement", wide.WideMeasurementRequest, wide.OwnedWideMeasurement
        )

    def wide_summary(self, ctx, args):
        return self._wide(ctx, args, "summary", wide.WideSummaryRequest, wide.OwnedWideSummary)

    def wide_page(self, ctx, args):
        return self._wide(ctx, args, "page", wide.WidePageRequest, wide.OwnedWidePage)

    def value_availability(self, ctx, args):
        return self._wide(ctx, args, "availability", wide.WideRead, wide.OwnedAvailability)

    def inclusion_list(self, ctx, _):
        service = getattr(self.service, "inclusions", None)
        if service is None:
            raise ToolFailure("service_unavailable", "Owned inclusion service unavailable")
        jobs = [
            JobOut.model_validate(job).model_dump(mode="json")
            for plan in service.relationships.plans(ctx.owner, ctx.research_id)
            for job in service.relationships.jobs(ctx.owner, ctx.research_id, plan["id"])
            if job["kind"] == "inclusion"
        ]
        return {"value": {"jobs": jobs}}

    def _inclusion(self, ctx, identity, arguments, operation, request, output):
        service = getattr(self.service, "inclusions", None)
        if service is None:
            raise ToolFailure("service_unavailable", "Owned inclusion service unavailable")
        job = JobOut.model_validate(service.relationships.job(ctx.owner, ctx.research_id, identity))
        for reference in ctx.references:
            if reference["kind"] != "inclusion":
                continue
            original = reference["request"]
            if identity == original["job_id"] and (
                job.inclusion_input_id != original["read"]["inclusion_input_id"]
                or job.content_result_id != original["read"]["content_result_id"]
            ):
                raise StaleVersionError("Original inclusion attachment binding changed")
        if job.id != identity or job.research_id != ctx.research_id or job.kind != "inclusion":
            raise InvalidInputError("Choose an owned inclusion job, not a relationship result")
        if job.status != "succeeded" or not job.inclusion_input_id or not job.content_result_id:
            raise ToolFailure(
                "insufficient_evidence", "The original inclusion result is not complete"
            )
        command = request.model_validate(
            {
                **arguments,
                "inclusion_input_id": job.inclusion_input_id,
                "content_result_id": job.content_result_id,
            },
            strict=True,
        )
        owned = output.model_validate(
            service.read(ctx.owner, ctx.research_id, identity, command, operation), strict=True
        )
        returned_id = owned.job.id if isinstance(owned, inclusion.OwnedInclusion) else owned.job_id
        if returned_id != identity:
            raise StaleVersionError("Inclusion reader returned another original job")
        if isinstance(owned, inclusion.OwnedInclusion) and (
            owned.job.generation != job.generation
            or owned.value.input.input_id != job.inclusion_input_id
            or owned.value.result_id != job.content_result_id
            or owned.relationship_input_id != job.input_id
        ):
            raise StaleVersionError("Inclusion result changed its original input/result binding")
        if isinstance(owned, inclusion.OwnedInclusionMembers) and (
            owned.value.input_id != job.inclusion_input_id
            or owned.value.result_id != job.content_result_id
        ):
            raise StaleVersionError("Inclusion members changed their original input/result binding")
        if (
            isinstance(owned, inclusion.OwnedInclusionPredictive)
            and owned.value is not None
            and (
                owned.value.input.input_id != job.inclusion_input_id
                or owned.value.kind != command.kind
                or owned.value.result_id
                != (job.content_result_id if command.kind == "posterior" else None)
            )
        ):
            raise StaleVersionError(
                "Inclusion check changed its original phase/input/result binding"
            )
        return {"value": owned.model_dump(mode="json")}

    def inclusion_result(self, ctx, args):
        return self._inclusion(
            ctx, args.job_id, {}, "result", inclusion.InclusionRead, inclusion.OwnedInclusion
        )

    def inclusion_members(self, ctx, args):
        return self._inclusion(
            ctx,
            args.job_id,
            args.model_dump(exclude={"job_id"}),
            "members",
            inclusion.InclusionMembersRequest,
            inclusion.OwnedInclusionMembers,
        )

    def inclusion_predictive(self, ctx, args):
        return self._inclusion(
            ctx,
            args.job_id,
            {"kind": args.kind},
            "predictive",
            inclusion.InclusionPredictiveRequest,
            inclusion.OwnedInclusionPredictive,
        )

    def inclusion_location(self, ctx, args):
        identity, location = inclusion_source(ctx, args.evidence_ref)
        return self._inclusion(
            ctx,
            identity,
            {"location": location.model_dump()},
            "source",
            inclusion.InclusionSourceRequest,
            inclusion.OwnedInclusionSource,
        )
