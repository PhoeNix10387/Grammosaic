"""HTTP entry points for report creation, listing and reading."""

from typing import Annotated

from fastapi import Depends, Response
from fastapi.responses import PlainTextResponse

from grammosaic.app.accounts.types import User
from grammosaic.app.report_edits import EditableText, ReplaceText, replace_text, saved_text
from grammosaic.app.report_revisions import (
    RevisionComparison,
    RevisionDecision,
    decide_revision,
    read_revision,
)
from grammosaic.app.reports import (
    generate_report,
    list_reports,
    read_report_preview,
    read_report_updates,
)
from grammosaic.research.reading_updates import ReadingUpdate, reading_updates
from grammosaic.research.report_contracts import ReportPreview, ReportSummary
from grammosaic.research.report_editions import ReportPreference, SelectReport, select_primary
from grammosaic.research.report_handover import ReportExport, ReportHandover
from grammosaic.research.report_judgments import ReportPassage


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

    @app.put(
        "/api/researches/{research_id}/reports/primary", response_model=ReportPreference | None
    )
    def primary(research_id: str, command: SelectReport, current: CurrentUser):
        return select_primary(researches, current.id, research_id, command)

    @app.get("/api/researches/{research_id}/reports/{report_id}/text",
             response_model=list[EditableText])
    def editable(research_id: str, report_id: str, current: CurrentUser):
        return saved_text(researches, current.id, research_id, report_id)

    @app.post("/api/researches/{research_id}/reports/{report_id}/text", response_model=str)
    def edit(research_id: str, report_id: str, command: ReplaceText, current: CurrentUser):
        return replace_text(researches, current.id, research_id, report_id, command)

    @app.get("/api/researches/{research_id}/reports/{report_id}/changes/{revision_id}",
             response_model=RevisionComparison)
    def compare(research_id: str, report_id: str, revision_id: str, current: CurrentUser):
        return read_revision(researches, current.id, research_id, report_id, revision_id)

    @app.post("/api/researches/{research_id}/reports/{report_id}/decision", response_model=str)
    def decide(research_id: str, report_id: str, command: RevisionDecision, current: CurrentUser):
        return decide_revision(researches, current.id, research_id, report_id, command)

    @app.get("/api/researches/{research_id}/reports/{report_id}", response_model=ReportPreview)
    def saved_report(research_id: str, report_id: str, current: CurrentUser):
        return read_report_preview(researches, current.id, research_id, report_id)

    handover = "/api/researches/{research_id}/reports/{report_id}/handover"

    @app.get(handover, response_model=ReportHandover)
    def report_handover(research_id: str, report_id: str, current: CurrentUser, response: Response):
        from grammosaic.research.report_handover import prepare

        response.headers["Cache-Control"] = "private, no-store"
        return prepare(researches, current.id, research_id, report_id).plan

    @app.get(handover + "/{key}", response_class=PlainTextResponse)
    def review_file(
        research_id: str, report_id: str, key: str, fingerprint: str, current: CurrentUser,
    ):
        from grammosaic.research.report_handover import prepare

        delivery = prepare(researches, current.id, research_id, report_id)
        return PlainTextResponse(
            content=delivery.review(fingerprint, key),
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    @app.post(
        handover, response_class=Response,
        responses={200: {
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
        }},
    )
    def report_export(
        research_id: str, report_id: str, command: ReportExport, current: CurrentUser,
    ):
        from grammosaic.research.report_handover import prepare

        delivery = prepare(researches, current.id, research_id, report_id)
        return Response(
            content=delivery.bundle(researches, command),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="grammosaic-{command.kind}.zip"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(
        "/api/researches/{research_id}/reports/{report_id}/judgments",
        response_model=dict[str, ReportPassage],
    )
    def judgment_updates(research_id: str, report_id: str, current: CurrentUser):
        return read_report_updates(researches, current.id, research_id, report_id)
