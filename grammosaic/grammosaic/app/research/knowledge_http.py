"""The UI and the research assistant use the same versioned readings."""

from typing import Annotated

from fastapi import Depends, Response

from grammosaic.research import judgment_decisions
from grammosaic.research.judgment_state import DecideKnowledge
from grammosaic.research.knowledge import adoption, assets, personal, review, store, tables
from grammosaic.research.knowledge.compare import CompareReadings, compare
from grammosaic.research.knowledge.contrast import Contrast, calculate
from grammosaic.research.knowledge.models import (
    ConfirmKnowledge,
    CopyReading,
    EditNote,
    ExportEdition,
    FindReadings,
    InspectRecipe,
    Reading,
    ReadingPage,
    Retain,
    ReviewReadings,
    SaveReadings,
    Summary,
    TablePage,
    Withdraw,
)


def install(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/knowledge"

    @app.post(
        base + "/export",
        response_class=Response,
        responses={
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        },
    )
    def export_knowledge(research_id: str, body: ExportEdition, current: CurrentUser):
        from grammosaic.research.knowledge.export import bundle

        data = bundle(service, current.id, research_id, body)
        return Response(
            content=data,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="grammosaic-edition.zip"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.post(base + "/contrast")
    def contrast_knowledge(research_id: str, body: Contrast, current: CurrentUser):
        return calculate(service, current.id, research_id, body)

    @app.get(base + "/editions/{edition_id}/public/{index}")
    def public_record(
        research_id: str, edition_id: str, index: int, current: CurrentUser, compare: bool = False
    ):
        return store.public_source(
            service, current.id, research_id, edition_id, index, compare=compare
        )

    @app.post(base + "/compare")
    def compare_knowledge(research_id: str, body: CompareReadings, current: CurrentUser):
        return compare(service, current.id, research_id, body)

    @app.get(base + "/choices")
    def choices_knowledge(research_id: str, current: CurrentUser, question_id: str | None = None):
        return adoption.choices(service, current.id, research_id, question_id)

    @app.post(base + "/adopt")
    def adopt_knowledge(research_id: str, body: DecideKnowledge, current: CurrentUser):
        return adoption.compact(judgment_decisions.save(service, current.id, research_id, body))

    @app.post(base + "/find", response_model=ReadingPage, response_model_exclude_none=True)
    def find_knowledge(research_id: str, body: FindReadings, current: CurrentUser):
        return store.find(service, current.id, research_id, body)

    @app.get(
        base + "/editions/{edition_id}", response_model=Reading, response_model_exclude_none=True
    )
    def read_knowledge(research_id: str, edition_id: str, current: CurrentUser):
        return store.read(service, current.id, research_id, edition_id, include_personal=True)

    @app.post(base + "/retain", response_model=list[Summary], response_model_exclude_none=True)
    def retain_knowledge(research_id: str, body: Retain, current: CurrentUser):
        return personal.retain(service, current.id, research_id, body)

    @app.post(base + "/confirm")
    def confirm_knowledge(
        research_id: str, body: ConfirmKnowledge, current: CurrentUser
    ) -> dict[str, bool]:
        from grammosaic.research.knowledge.confirmations import confirm

        return confirm(service, current.id, research_id, body)

    @app.post(base + "/rows")
    def coding_rows(research_id: str, body: TablePage, current: CurrentUser):
        return tables.page(service, current.id, research_id, body)

    @app.post(base + "/recipe")
    def coding_recipe(research_id: str, body: InspectRecipe, current: CurrentUser):
        return assets.replay_plan(service, current.id, research_id, body)

    @app.post(base + "/review")
    def review_knowledge(research_id: str, body: ReviewReadings, current: CurrentUser):
        return review.record(service, current.id, research_id, body)

    @app.post(base + "/withdraw")
    def withdraw_knowledge(research_id: str, body: Withdraw, current: CurrentUser):
        return personal.withdraw(service, current.id, research_id, body)

    @app.post(base + "/copy", response_model=Summary, response_model_exclude_none=True)
    def copy_knowledge(research_id: str, body: CopyReading, current: CurrentUser):
        return personal.copy_to_study(service, current.id, research_id, body)

    @app.post(base + "/edit", response_model=Summary, response_model_exclude_none=True)
    def edit_knowledge(research_id: str, body: EditNote, current: CurrentUser):
        return personal.copy_to_study(service, current.id, research_id, body)

    @app.post(base, response_model=list[Summary], response_model_exclude_none=True)
    def save_knowledge(research_id: str, body: SaveReadings, current: CurrentUser):
        return store.save(service, current.id, research_id, body)
