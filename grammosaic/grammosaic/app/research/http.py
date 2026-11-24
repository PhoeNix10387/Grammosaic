from typing import Annotated

from fastapi import Depends

from grammosaic.app.research.contracts import (
    CreateResearch,
    DeletedResearch,
    DeleteResearch,
    EditResearch,
    ResearchOut,
    RevisionOut,
    SaveView,
)
from grammosaic.app.research.contracts.research import ResearchSummary
from grammosaic.app.research.discussion_contracts import (
    ResearchObjectReference,
    ResearchObjectSnapshot,
)
from grammosaic.app.research.discussions import freeze_reference
from grammosaic.research.objects import AddLiterature

COOKIE = "grammosaic_session"


def install_routes(app, auth, researches, evidence, runtime, config, user):
    CurrentUser = Annotated[object, Depends(user)]

    @app.post("/api/researches/{identity}/references/read", response_model=ResearchObjectSnapshot)
    def reference_read(identity: str, body: ResearchObjectReference, current: CurrentUser):
        return freeze_reference(researches, current.id, identity, body)

    @app.post("/api/researches/{identity}/literature", response_model=ResearchOut)
    def add_literature(identity: str, body: AddLiterature, current: CurrentUser):
        return researches.add_literature(current.id, identity, body)

    @app.delete("/api/researches/{identity}/literature/{work_id}", response_model=ResearchOut)
    def remove_literature(identity: str, work_id: str, current: CurrentUser):
        return researches.remove_literature(current.id, identity, work_id)

    @app.get("/api/researches", response_model=list[ResearchSummary])
    def listing(current: CurrentUser):
        return researches.list(current.id)

    @app.post("/api/researches", response_model=ResearchOut)
    def create(body: CreateResearch, current: CurrentUser):
        result = researches.command(current.id, "create", body)
        if body.start_discussion and result["question"].strip():
            from uuid import NAMESPACE_URL, uuid5

            from grammosaic.assistant.tasks.store import StartTask

            task = runtime.store.command(
                current.id,
                result["id"],
                "start",
                StartTask(
                    operation_id=str(
                        uuid5(NAMESPACE_URL, "initial-discussion:" + body.operation_id)
                    ),
                    expected_version=result["version"],
                    question=result["question"],
                    kind="assistant",
                    origin="initial_question",
                ),
            )
            # A retried create never replays a completed/failed paid query.
            runtime.submit(
                current.id, result["id"], runtime.store.get(current.id, result["id"], task["id"])
            )
            result = researches.get(current.id, result["id"])
        return result

    @app.get("/api/researches/{identity}", response_model=ResearchOut)
    def get(identity: str, current: CurrentUser):
        return researches.get(current.id, identity)

    @app.patch("/api/researches/{identity}", response_model=ResearchOut)
    def edit(identity: str, body: EditResearch, current: CurrentUser):
        return researches.command(current.id, "edit", body, identity)

    @app.delete("/api/researches/{identity}", response_model=DeletedResearch)
    def delete(identity: str, body: DeleteResearch, current: CurrentUser):
        result = researches.command(current.id, "delete", body, identity)
        # The database transaction is finished before removing uploaded originals.
        import shutil

        directory = config.runtime_root / "uploads" / result["id"]
        if directory.is_dir():
            from contextlib import suppress

            with suppress(FileNotFoundError):
                shutil.rmtree(directory)
        return result

    @app.put("/api/researches/{identity}/view", response_model=ResearchOut)
    def view(identity: str, body: SaveView, current: CurrentUser):
        return researches.command(current.id, "view", body, identity)

    @app.get("/api/researches/{identity}/revisions", response_model=list[RevisionOut])
    def revisions(identity: str, current: CurrentUser):
        return researches.history(current.id, identity)
