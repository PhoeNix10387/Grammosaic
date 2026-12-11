"""Authenticated versioned relationship routes; no client filesystem locations."""

from typing import Annotated, Literal

from fastapi import Depends, Query

from grammosaic.app.accounts.types import User
from grammosaic.app.relationships.comparison import ModelComparisonRequest, ModelResultReference
from grammosaic.app.relationships.contracts import (
    AdditiveRelationshipMeasurement,
    AuthorizeRun,
    ContributionRequest,
    JobOut,
    LocationRequest,
    OwnedInput,
    OwnedPredictiveReview,
    OwnedResult,
    PlanOut,
    PrepareInput,
    RelationshipAnalysisStarted,
    RelationshipLocationOut,
    RetryPredictiveCheck,
    StartCompiledAnalysis,
    StartLocalESS,
    StopJob,
)
from grammosaic.modeling.methods.additive_contracts import (
    ContributionPage as AdditiveContributionPage,
)
from grammosaic.modeling.methods.additive_contracts import (
    FamilyComparisonOptions,
    FamilyComparisonRead,
    FamilyComparisonRequest,
)
from grammosaic.modeling.methods.model_comparison import ModelComparison
from grammosaic.modeling.methods.sample_formation import SampleMembershipPage, Stage
from grammosaic.platform.contracts import Model
from grammosaic.research.sample_distribution import SampleDistribution


class ModelComparisonRead(Model):
    left: ModelResultReference
    right: ModelResultReference
    value: ModelComparison


def install_routes(app, service, user):
    CurrentUser = Annotated[User, Depends(user)]
    base = "/api/researches/{research_id}/relationships"

    @app.post(base + "/comparison", response_model=ModelComparisonRead)
    def comparison(research_id: str, body: ModelComparisonRequest, current: CurrentUser):
        return service.comparison(current.id, research_id, body)

    @app.get(base, response_model=list[PlanOut])
    def plans(research_id: str, current: CurrentUser):
        return service.plans(current.id, research_id)

    @app.post(base + "/plans/{plan_id}/start", response_model=RelationshipAnalysisStarted)
    def start(research_id: str, plan_id: str, body: StartCompiledAnalysis, current: CurrentUser):
        return service.start_compiled(current.id, research_id, plan_id, body)

    @app.get(base + "/plans/{plan_id}", response_model=PlanOut)
    def plan(research_id: str, plan_id: str, current: CurrentUser, revision: int | None = None):
        return service.plan(current.id, research_id, plan_id, revision)

    @app.get(base + "/plans/{plan_id}/jobs", response_model=list[JobOut])
    def jobs(research_id: str, plan_id: str, current: CurrentUser):
        return service.jobs(current.id, research_id, plan_id)

    @app.post(base + "/plans/{plan_id}/inputs", response_model=JobOut)
    def prepare(research_id: str, plan_id: str, body: PrepareInput, current: CurrentUser):
        return service.enqueue(current.id, research_id, plan_id, body, kind="input")

    @app.post(base + "/plans/{plan_id}/runs", response_model=JobOut)
    def run(research_id: str, plan_id: str, body: AuthorizeRun, current: CurrentUser):
        return service.enqueue(current.id, research_id, plan_id, body, kind="run")

    @app.get(base + "/jobs/{job_id}", response_model=JobOut)
    def job(research_id: str, job_id: str, current: CurrentUser):
        return service.job(current.id, research_id, job_id)

    @app.post(base + "/jobs/{job_id}/stop", response_model=JobOut)
    def stop(research_id: str, job_id: str, body: StopJob, current: CurrentUser):
        return service.stop(current.id, research_id, job_id, body)

    @app.post(base + "/jobs/{job_id}/ess", response_model=JobOut)
    def start_ess(research_id: str, job_id: str, body: StartLocalESS, current: CurrentUser):
        return service.start_ess(current.id, research_id, job_id, body)

    @app.post(base + "/jobs/{job_id}/predictive/{kind}/retry", response_model=JobOut)
    def retry_predictive(
        research_id: str,
        job_id: str,
        kind: Literal["prior", "posterior"],
        body: RetryPredictiveCheck,
        current: CurrentUser,
    ):
        return service.retry_predictive(current.id, research_id, job_id, kind, body)

    @app.get(base + "/inputs/{job_id}", response_model=OwnedInput)
    def input_view(research_id: str, job_id: str, input_id: str, current: CurrentUser):
        return service.input(current.id, research_id, job_id, input_id)

    @app.get(base + "/results/{result_id}", response_model=OwnedResult)
    def result(
        research_id: str,
        result_id: str,
        input_id: str,
        content_result_id: str,
        current: CurrentUser,
    ):
        return service.result(current.id, research_id, result_id, input_id, content_result_id)

    @app.get(base + "/results/{result_id}/family-options", response_model=FamilyComparisonOptions)
    def family_options(
        research_id: str,
        result_id: str,
        input_id: str,
        content_result_id: str,
        current: CurrentUser,
        contrast_id: str | None = None,
    ):
        return service.family_options(
            current.id, research_id, result_id, input_id, content_result_id, contrast_id
        )

    @app.get(base + "/results/{result_id}/family-comparison", response_model=FamilyComparisonRead)
    def family_comparison(
        research_id: str,
        result_id: str,
        input_id: str,
        content_result_id: str,
        family_root: str,
        contrast_id: str,
        current: CurrentUser,
        comparison_family_root: str | None = None,
    ):
        return service.family_comparison(
            current.id,
            research_id,
            result_id,
            input_id,
            content_result_id,
            FamilyComparisonRequest(
                family_root=family_root,
                comparison_family_root=comparison_family_root,
                contrast_id=contrast_id,
            ),
        )

    @app.get(base + "/inputs/{job_id}/distribution", response_model=SampleDistribution)
    def distribution(research_id: str, job_id: str, input_id: str, current: CurrentUser):
        return service.distribution(current.id, research_id, job_id, input_id)

    @app.get(base + "/inputs/{job_id}/sample-membership", response_model=SampleMembershipPage)
    def sample_membership(
        research_id: str,
        job_id: str,
        input_id: str,
        current: CurrentUser,
        stage: Stage = "included",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 20,
    ):
        return service.sample_membership(
            current.id, research_id, job_id, input_id, stage=stage, offset=offset, limit=limit
        )

    @app.post(
        base + "/inputs/{job_id}/contributions",
        response_model=AdditiveContributionPage,
    )
    def contributions(
        research_id: str, job_id: str, body: ContributionRequest, current: CurrentUser
    ):
        return service.contributions(current.id, research_id, job_id, body)

    @app.get(
        base + "/inputs/{job_id}/measurement",
        response_model=AdditiveRelationshipMeasurement,
    )
    def measurement(
        research_id: str, job_id: str, input_id: str, variable_id: str, current: CurrentUser
    ):
        return service.measurement(current.id, research_id, job_id, input_id, variable_id)

    @app.post(base + "/inputs/{job_id}/location", response_model=RelationshipLocationOut)
    def location(
        research_id: str,
        job_id: str,
        body: LocationRequest,
        current: CurrentUser,
        result_handle: str | None = None,
    ):
        return service.location(
            current.id, research_id, job_id, body.location, result_handle=result_handle
        )

    @app.get(base + "/inputs/{job_id}/predictive/{kind}", response_model=OwnedPredictiveReview)
    def predictive(
        research_id: str,
        job_id: str,
        kind: Literal["prior", "posterior"],
        input_id: str,
        current: CurrentUser,
        result_handle: str | None = None,
        content_result_id: str | None = None,
    ):
        return service.predictive_review(
            current.id, research_id, job_id, input_id, kind, result_handle, content_result_id
        )

    @app.get(base + "/inputs/{identity}/retained/archive.zip")
    def retained_input(research_id: str, identity: str, input_id: str, current: CurrentUser):
        from grammosaic.app.retained import model_archive

        return model_archive(service, current.id, research_id, identity, input_id)

    @app.get(base + "/results/{identity}/retained/archive.zip")
    def retained_result(
        research_id: str,
        identity: str,
        input_id: str,
        content_result_id: str,
        current: CurrentUser,
    ):
        from grammosaic.app.retained import model_archive

        return model_archive(
            service, current.id, research_id, identity, input_id, content_result_id
        )
