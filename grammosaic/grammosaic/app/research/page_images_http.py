"""Display a page or manage the researcher's permission to read it."""

from typing import Annotated

from fastapi import Depends, Response

from grammosaic.research.page_images import (
    InspectPage,
    PageAccess,
    PreviewPage,
    SetPagePermission,
    grants,
    inspect,
    permit,
    preview,
)


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/page-images"

    @app.post(base + "/inspect", response_model=PageAccess, response_model_exclude_none=True)
    def inspect_page_image(research_id: str, body: InspectPage, current: CurrentUser):
        return inspect(service, current.id, research_id, body.source)

    @app.post(base + "/grant", response_model=PageAccess | None, response_model_exclude_none=True)
    def page_grant(research_id: str, body: InspectPage, current: CurrentUser):
        access = grants(service, current.id, research_id, source=body.source)
        return access[0] if access else None

    @app.post(base + "/permission", response_model=PageAccess, response_model_exclude_none=True)
    def set_page_permission(research_id: str, body: SetPagePermission, current: CurrentUser):
        return permit(service, current.id, research_id, body)

    @app.post(base + "/preview", response_class=Response, responses={
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}
    })
    def preview_page_image(research_id: str, body: PreviewPage, current: CurrentUser):
        return Response(
            content=preview(service, current.id, research_id, body), media_type="image/png",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
