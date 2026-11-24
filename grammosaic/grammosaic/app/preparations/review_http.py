"""Strict owned review routes, installed by the application composition root."""

from typing import Annotated

from fastapi import Depends
from fastapi.responses import JSONResponse

from grammosaic.app.preparations import review_contracts as contracts
from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.errors import GrammosaicError


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/preparations/{identity}"

    def call(action):
        try:
            return action()
        except FrozenAccessError as error:
            return JSONResponse(
                {
                    "detail": "冻结读取未完成，请检查返回的原因。",
                    "code": error.code,
                    "issues": [i.model_dump(mode="json") for i in error.issues],
                },
                status_code=error.status_code,
            )
        except GrammosaicError as error:
            # Do not expose exception messages or saved filesystem paths.
            return JSONResponse(
                {"detail": "请求的冻结资源不可用。", "code": error.code},
                status_code=error.status_code,
            )

    @app.post(base + "/binding", response_model=contracts.OwnedBinding)
    def binding(research_id: str, identity: str, body: contracts.FrozenRead, current: CurrentUser):
        return call(lambda: service.binding(current.id, research_id, identity, body))

    @app.post(base + "/options", response_model=contracts.OwnedOptions)
    def options(
        research_id: str, identity: str, body: contracts.OptionsRequest, current: CurrentUser
    ):
        return call(lambda: service.options(current.id, research_id, identity, body))

    @app.post(base + "/source-location", response_model=contracts.OwnedSourceLocation)
    def source(
        research_id: str, identity: str, body: contracts.SourceLocationRequest, current: CurrentUser
    ):
        return call(lambda: service.source_location(current.id, research_id, identity, body))

    @app.post(
        "/api/researches/{research_id}/relationships/plans/{identity}/support-review",
        response_model=contracts.OwnedSupportReview,
    )
    def support(
        research_id: str, identity: str, body: contracts.SupportReviewRequest, current: CurrentUser
    ):
        return call(lambda: service.support_review(current.id, research_id, identity, body))
