from typing import Annotated

from fastapi import BackgroundTasks, Depends

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.research.discussion_contracts import (
    ResearchObjectReference,
    ResearchObjectSnapshot,
)
from grammosaic.research.objects import AddLiterature
from grammosaic.research.variable_references import (
    VariableDefinitionComparison,
    VariableDefinitionRequest,
    compare_variable,
)
from grammosaic.research.workbench.processing_drafts import save_processing_draft
from grammosaic.research.workbench.state import (
    CreateResearch,
    DeletedResearch,
    DeleteResearch,
    EditResearch,
    ResearchOut,
    ResearchSummary,
    RevisionOut,
)
from grammosaic.research.workbench.views import ProcessingDraftOut, SaveProcessingDraft, SaveView

COOKIE = "grammosaic_session"


def install_routes(app, auth, researches, evidence, runtime, config, user):
    CurrentUser = Annotated[object, Depends(user)]

    @app.post("/api/researches/{identity}/references/read", response_model=ResearchObjectSnapshot)
    def reference_read(identity: str, body: ResearchObjectReference, current: CurrentUser):
        return freeze_reference(researches, current.id, identity, body)

    @app.post(
        "/api/researches/{identity}/references/variable",
        response_model=VariableDefinitionComparison,
    )
    def variable_definition(identity: str, body: VariableDefinitionRequest, current: CurrentUser):
        return compare_variable(researches, current.id, identity, body)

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
            if runtime.store.live(task["id"], task["generation"]):
                runtime.submit(current.id, result["id"], task)
            return researches.get(current.id, result["id"], include_processing=True)
        # A newly opened study has an authoritative (initially empty) draft list.
        # Keep that browser field out of the creation receipt and first revision.
        return {**result, "processing_drafts": []}

    @app.get("/api/researches/{identity}", response_model=ResearchOut)
    def get(identity: str, current: CurrentUser):
        return researches.get(current.id, identity, include_processing=True)

    @app.patch("/api/researches/{identity}", response_model=ResearchOut)
    def edit(identity: str, body: EditResearch, current: CurrentUser):
        return researches.command(current.id, "edit", body, identity)

    @app.delete("/api/researches/{identity}", response_model=DeletedResearch)
    def delete(identity: str, body: DeleteResearch, current: CurrentUser, tasks: BackgroundTasks):
        return researches.command(
            current.id, "delete", body, identity, defer_cleanup=tasks.add_task
        )

    @app.put("/api/researches/{identity}/view", response_model=ResearchOut)
    def view(identity: str, body: SaveView, current: CurrentUser):
        return researches.command(current.id, "view", body, identity)

    @app.put("/api/researches/{identity}/processing-drafts", response_model=ProcessingDraftOut)
    def processing_draft(identity: str, body: SaveProcessingDraft, current: CurrentUser):
        return save_processing_draft(researches, current.id, identity, body)

    @app.get("/api/researches/{identity}/revisions", response_model=list[RevisionOut])
    def revisions(identity: str, current: CurrentUser):
        return researches.history(current.id, identity)
