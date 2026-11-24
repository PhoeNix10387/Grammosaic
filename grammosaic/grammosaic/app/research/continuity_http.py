"""Dedicated persistence commands; ordinary view saves cannot write continuity."""

from typing import Annotated

from fastapi import Depends

from grammosaic.app.research.contracts.continuity import ContinuityOut, SaveContinuity


def install_routes(app, continuity, user):
    CurrentUser = Annotated[object, Depends(user)]

    @app.get("/api/researches/{research_id}/continuity", response_model=ContinuityOut)
    def read(research_id: str, current: CurrentUser):
        return continuity.read(current.id, research_id)

    @app.put("/api/researches/{research_id}/continuity", response_model=ContinuityOut)
    def save(research_id: str, command: SaveContinuity, current: CurrentUser):
        return continuity.save(current.id, research_id, command)
