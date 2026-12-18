"""HTTP entry points for report creation, listing and reading."""

from typing import Annotated

from fastapi import Depends

from grammosaic.app.accounts.types import User
from grammosaic.app.report_contracts import ReportPreview, ReportSummary
from grammosaic.app.report_judgments import ReportPassage
from grammosaic.app.reports import (
    generate_report,
    list_reports,
    read_report_preview,
    read_report_updates,
)
from grammosaic.research.reading_updates import ReadingUpdate, reading_updates


def install_routes(app, researches, user):
    CurrentUser = Annotated[User, Depends(user)]

    @app.get("/api/researches/{research_id}/reading-changes", response_model=list[ReadingUpdate])
    def changes(research_id: str, current: CurrentUser, report_id: str | None = None,
                run_id: str | None = None, artifact_name: str | None = None,
                detail: str | None = None):
        return reading_updates(researches, current.id, research_id, report_id=report_id,
                               run_id=run_id, artifact_name=artifact_name, detail=detail)

    @app.post("/api/researches/{research_id}/report", response_model=ReportPreview)
    def report(research_id: str, current: CurrentUser):
        return generate_report(researches, current.id, research_id)

    @app.get("/api/researches/{research_id}/reports", response_model=list[ReportSummary])
    def reports(research_id: str, current: CurrentUser):
        return list_reports(researches, current.id, research_id, include_drafts=False)

    @app.get("/api/researches/{research_id}/reports/{report_id}", response_model=ReportPreview)
    def saved_report(research_id: str, report_id: str, current: CurrentUser):
        return read_report_preview(researches, current.id, research_id, report_id)

    @app.get(
        "/api/researches/{research_id}/reports/{report_id}/judgments",
        response_model=dict[str, ReportPassage],
    )
    def judgment_updates(research_id: str, report_id: str, current: CurrentUser):
        return read_report_updates(researches, current.id, research_id, report_id)
