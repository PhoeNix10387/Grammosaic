from typing import Annotated

from fastapi import Depends, Response

COOKIE = "grammosaic_session"


def install_routes(app, auth, researches, evidence, runtime, config, user):
    CurrentUser = Annotated[object, Depends(user)]

    @app.get("/api/evidence/manifest")
    def manifest(current: CurrentUser):
        evidence.check()
        return Response(content=evidence.manifest_bytes, media_type="application/json")


def install_navigation_routes(app, navigation, user):
    from grammosaic.app.evidence.navigation_contracts import NavigationOut, NavigationRequest

    CurrentUser = Annotated[object, Depends(user)]

    @app.post("/api/researches/{research_id}/evidence/resolve", response_model=NavigationOut)
    def original_reference(research_id: str, command: NavigationRequest, current: CurrentUser):
        return navigation.resolve(current.id, research_id, command)
