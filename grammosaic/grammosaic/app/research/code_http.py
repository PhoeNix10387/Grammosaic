"""Authenticated access to research code runs and sandboxed result files."""

import hashlib
from typing import Annotated

from fastapi import Depends, Response
from fastapi.responses import FileResponse
from pydantic import NonNegativeInt

from grammosaic.errors import NotFoundError
from grammosaic.research import code, code_environment, code_measurements, code_results, code_table
from grammosaic.research.code_views import (
    ResolvedCodeView,
    SaveChart,
    read_findings,
    read_view,
    save_chart,
)
from grammosaic.research.code_workspace import (
    ScriptComparison,
    ScriptRevision,
    read_file,
    read_revision,
)
from grammosaic.research.downloads import download_snapshot
from grammosaic.research.record_views import ResearchFinding
from grammosaic.research.sample_distribution import SampleDistribution, table_distribution
from grammosaic.research.workbench.state import ResearchOut


def install_routes(app, research, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/code-runs"

    @app.get(
        "/api/researches/{research_id}/script-revisions/{revision}",
        response_model=ScriptRevision | ScriptComparison,
    )
    def script_revision(
        research_id: str, revision: str, current: CurrentUser, from_revision: str | None = None,
    ):
        return read_revision(
            research, current.id, research_id, revision, from_revision=from_revision
        )

    @app.post(base + "/{run_id}/views", response_model=code.CodeArtifact)
    def author_chart(research_id: str, run_id: str, body: SaveChart, current: CurrentUser):
        return save_chart(research, current.id, research_id, run_id, body)

    @app.post(base, response_model=code.CodeRun)
    def execute(research_id: str, body: code.CodeCommand, current: CurrentUser):
        return code.execute(research, current.id, research_id, body)

    @app.get(base, response_model=list[code.CodeRunSummary])
    def runs(research_id: str, current: CurrentUser):
        return code.list_runs(research, current.id, research_id)

    @app.get(base + "/{run_id}", response_model=code.CodeRun)
    def run(research_id: str, run_id: str, current: CurrentUser):
        return code.read_run(research, current.id, research_id, run_id)

    @app.get(base + "/{run_id}/execution", response_model=code_environment.ExecutionRecord)
    def execution(research_id: str, run_id: str, current: CurrentUser):
        return code_environment.execution_record(research, current.id, research_id, run_id)

    @app.get(
        base + "/{run_id}/rebuild",
        response_class=Response,
        responses={
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        },
    )
    def rebuild(research_id: str, run_id: str, current: CurrentUser):
        from grammosaic.research.code_handover import bundle

        return Response(
            content=bundle(research, current.id, research_id, run_id),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="grammosaic-run.zip"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(base + "/{run_id}/part/{name:path}")
    def json_part(research_id: str, run_id: str, name: str, pointer: str, current: CurrentUser):
        import json

        raw, _ = code.calculation_input(research, current.id, research_id, run_id, name)
        data, _ = code_results.select_bytes(raw, name, pointer=pointer)
        return {"value": json.loads(data)}

    @app.get(base + "/{run_id}/results/{name:path}", response_model=code_results.ScientificReading)
    def results(
        research_id: str, run_id: str, name: str, current: CurrentUser, item: str | None = None
    ):
        return code_results.read_results(
            research,
            current.id,
            research_id,
            run_id,
            name,
            [item] if item is not None else None,
        )

    @app.get(base + "/{run_id}/scripts/{name:path}", response_model=str)
    def run_script(research_id: str, run_id: str, name: str, current: CurrentUser):
        snapshot = code.read_run_fields(
            research, current.id, research_id, run_id, "workspace_snapshot"
        )["workspace_snapshot"]
        if snapshot is None or name not in snapshot["files"]:
            raise NotFoundError("本次运行没有使用该脚本")
        return read_file(research, current.id, research_id, name, snapshot["files"][name])["text"]

    @app.post(base + "/{run_id}/stop", response_model=code.CodeRun)
    def stop(research_id: str, run_id: str, current: CurrentUser):
        return code.stop(research, current.id, research_id, run_id)

    @app.get(base + "/{run_id}/findings", response_model=list[ResearchFinding])
    def findings(
        research_id: str,
        run_id: str,
        current: CurrentUser,
        artifact_name: str | None = None,
        analysis_scope: bool = False,
    ):
        return read_findings(
            research,
            current.id,
            research_id,
            run_id,
            artifact_name,
            analysis_scope=analysis_scope,
        )

    @app.get(base + "/{run_id}/views/{name:path}", response_model=ResolvedCodeView)
    def native_view(research_id: str, run_id: str, name: str, current: CurrentUser):
        return read_view(research, current.id, research_id, run_id, name)

    @app.get(
        base + "/{run_id}/measurements",
        response_model=list[code_measurements.CodeMeasurementPreview],
    )
    def measurements(research_id: str, run_id: str, current: CurrentUser):
        return code_measurements.list_measurements(research, current.id, research_id, run_id)

    @app.post(base + "/{run_id}/measurements", response_model=ResearchOut)
    def save_measurement(
        research_id: str,
        run_id: str,
        body: code_measurements.SaveCodeMeasurement,
        current: CurrentUser,
    ):
        return code_measurements.save(research, current.id, research_id, run_id, body.name)

    @app.get(base + "/{run_id}/distribution/{name:path}", response_model=SampleDistribution)
    def distribution(
        research_id: str,
        run_id: str,
        name: str,
        current: CurrentUser,
        glottocode_column: str = "glottocode",
        glottolog_only: bool = False,
        language_key_column: str | None = None,
    ):
        return table_distribution(
            research,
            current.id,
            research_id,
            run_id,
            name,
            glottocode_column=glottocode_column,
            glottolog_only=glottolog_only,
            language_key_column=language_key_column,
        )

    @app.post(base + "/{run_id}/distribution/{name:path}", response_model=SampleDistribution)
    def selected_distribution(
        research_id: str,
        run_id: str,
        name: str,
        row_indices: list[NonNegativeInt],
        current: CurrentUser,
        glottocode_column: str = "glottocode",
        glottolog_only: bool = False,
        language_key_column: str | None = None,
    ):
        return table_distribution(
            research,
            current.id,
            research_id,
            run_id,
            name,
            row_indices,
            glottocode_column=glottocode_column,
            glottolog_only=glottolog_only,
            language_key_column=language_key_column,
        )

    @app.post(
        base + "/{run_id}/table/{name:path}",
        response_model=code_table.CodeTablePage,
        response_model_exclude_none=True,
    )
    def table_page(
        research_id: str, run_id: str, name: str,
        body: code_table.ReadTablePage, current: CurrentUser,
    ):
        return code_table.read_page(research, current.id, research_id, run_id, name, body)

    @app.post(
        base + "/{run_id}/columns/{name:path}",
        response_class=Response,
        responses={
            200: {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}}
        },
    )
    def project_columns(
        research_id: str, run_id: str, name: str,
        body: code_table.ProjectTable, current: CurrentUser,
    ):
        return Response(
            content=code_table.export_columns(
                research, current.id, research_id, run_id, name, body
            ),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="grammosaic-columns.csv"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(
        base + "/{run_id}/export/{name:path}",
        response_class=Response,
        responses={
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        },
    )
    def export_table(research_id: str, run_id: str, name: str, current: CurrentUser):
        from grammosaic.research.code_export import bundle

        return Response(
            content=bundle(research, current.id, research_id, run_id, name),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="grammosaic-table.zip"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def verified_download(
        research_id: str, run_id: str, name: str, current: CurrentUser, preview: bool = False,
    ):
        content, item = code.calculation_input(research, current.id, research_id, run_id, name)
        digest = item.sha256
        if preview and item.media_type == "image/svg+xml":
            from grammosaic.app.report_fonts import with_artifact_font

            content = with_artifact_font(content)
            digest = hashlib.sha256(content).hexdigest()
        with download_snapshot(content) as path:
            del content
            yield path, item, digest

    VerifiedDownload = Annotated[tuple, Depends(verified_download, scope="request")]

    @app.get(base + "/{run_id}/files/{name:path}")
    def artifact(snapshot: VerifiedDownload):
        path, item, digest = snapshot
        return FileResponse(
            path,
            media_type=item.media_type,
            headers={
                "ETag": f'"{digest}"',
                "Content-Security-Policy": (
                    "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'"
                    + ("; font-src data:" if digest != item.sha256 else "")
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )
