"""Owned inclusion endpoints; no filesystem paths are accepted from clients."""

from typing import Annotated

from fastapi import Depends

from grammosaic.app.relationships import inclusion_contracts as c
from grammosaic.app.relationships.contracts import JobOut


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/inclusions"

    @app.post(base + "/start", response_model=JobOut)
    def start(research_id: str, body: c.StartInclusion, current: CurrentUser):
        return service.start(current.id, research_id, body)

    @app.post(base + "/{identity}/result", response_model=c.OwnedInclusion)
    def result(research_id: str, identity: str, body: c.InclusionRead, current: CurrentUser):
        return service.read(current.id, research_id, identity, body)

    @app.post(base + "/{identity}/members", response_model=c.OwnedInclusionMembers)
    def members(
        research_id: str, identity: str, body: c.InclusionMembersRequest, current: CurrentUser
    ):
        return service.read(current.id, research_id, identity, body, "members")

    @app.post(base + "/{identity}/source", response_model=c.OwnedInclusionSource)
    def source(
        research_id: str, identity: str, body: c.InclusionSourceRequest, current: CurrentUser
    ):
        return service.read(current.id, research_id, identity, body, "source")

    @app.post(base + "/{identity}/predictive", response_model=c.OwnedInclusionPredictive)
    def predictive(
        research_id: str, identity: str, body: c.InclusionPredictiveRequest, current: CurrentUser
    ):
        return service.read(current.id, research_id, identity, body, "predictive")

    @app.post(base + "/{identity}/predictive/start", response_model=JobOut)
    def start_checks(
        research_id: str, identity: str, body: c.StartInclusionChecks, current: CurrentUser
    ):
        return service.start_checks(current.id, research_id, identity, body)
