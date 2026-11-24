"""Research ownership precedes frozen data access; readers never accept filesystem paths."""

from typing import Annotated

from fastapi import Depends

from grammosaic.app.preparations.contracts import (
    CreatePreparation,
    DataAssetStatus,
    PreparationOut,
    PrepareCurrentSelection,
    StopPreparation,
)


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]

    @app.get("/api/data-assets", response_model=DataAssetStatus)
    def assets(current: CurrentUser, retry: bool = False):
        return service.assets.status(retry=retry)

    @app.post("/api/researches/{research_id}/preparations", response_model=PreparationOut)
    def create(research_id: str, body: CreatePreparation, current: CurrentUser):
        return service.create(current.id, research_id, body)

    @app.post("/api/researches/{research_id}/preparations/current", response_model=PreparationOut)
    def create_current(research_id: str, body: PrepareCurrentSelection, current: CurrentUser):
        return service.create(current.id, research_id, body)

    @app.get("/api/researches/{research_id}/preparations", response_model=list[PreparationOut])
    def listing(research_id: str, current: CurrentUser):
        return service.list(current.id, research_id)

    @app.get("/api/researches/{research_id}/preparations/{identity}", response_model=PreparationOut)
    def get(research_id: str, identity: str, current: CurrentUser):
        return service.get(current.id, research_id, identity)

    @app.post(
        "/api/researches/{research_id}/preparations/{identity}/stop", response_model=PreparationOut
    )
    def stop(research_id: str, identity: str, body: StopPreparation, current: CurrentUser):
        return service.stop(current.id, research_id, identity, body)

    @app.get("/api/researches/{research_id}/preparations/{identity}/retained/schema")
    def retained_schema(research_id: str, identity: str, content_id: str, current: CurrentUser):
        from grammosaic.app.retained import preparation

        return preparation(service, current.id, research_id, identity, content_id, "schema")

    @app.get("/api/researches/{research_id}/preparations/{identity}/retained/rows")
    def retained_rows(
        research_id: str,
        identity: str,
        content_id: str,
        current: CurrentUser,
        offset: int = 0,
        limit: int = 50,
    ):
        from grammosaic.app.retained import preparation

        return preparation(
            service,
            current.id,
            research_id,
            identity,
            content_id,
            "page",
            offset=offset,
            limit=limit,
        )

    @app.get("/api/researches/{research_id}/preparations/{identity}/retained/wide.csv")
    def retained_csv(research_id: str, identity: str, content_id: str, current: CurrentUser):
        from grammosaic.app.retained import preparation

        return preparation(service, current.id, research_id, identity, content_id, "export_csv")
