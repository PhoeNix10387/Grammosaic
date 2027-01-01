"""Authenticated binary uploads, original downloads and explicit content previews."""

import tempfile
from datetime import datetime
from email.utils import format_datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, Query, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from grammosaic.errors import InvalidInputError
from grammosaic.research import code_table, files, projects
from grammosaic.research.downloads import download_snapshot


def install_routes(app, research, user):
    CurrentUser = Annotated[object, Depends(user)]
    base = "/api/researches/{research_id}/files"
    directory = "/api/researches/{research_id}/projects"

    @app.get(directory + "/{project_id}", response_model=projects.ProjectTree)
    def project_tree(
        research_id: str, project_id: str, current: CurrentUser, revision: str | None = None,
    ):
        return projects.tree(research, current.id, research_id, project_id, revision)

    @app.get(directory + "/{project_id}/content", response_model=projects.ProjectContent)
    def project_content(
        research_id: str, project_id: str, current: CurrentUser, revision: str, path: str,
        offset: int = Query(default=0, ge=0), limit: int = Query(default=4000, ge=1, le=20000),
    ):
        return projects.content(
            research, current.id, research_id, project_id, revision, path, offset, limit
        )

    @app.get(
        directory + "/{project_id}/download", response_class=Response,
        responses={
            200: {"content": {"application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}
            }}}
        },
    )
    def project_download(
        research_id: str, project_id: str, current: CurrentUser, revision: str, path: str,
    ):
        _, member, data = projects.read_member(
            research, current.id, research_id, project_id, revision, path
        )
        name = quote(member.path.rsplit("/", 1)[-1], safe="")
        return Response(
            data, media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "X-Content-Type-Options": "nosniff",
                "ETag": f'"{member.sha256}"',
            },
        )

    @app.post(directory + "/{project_id}", response_model=projects.ProjectSummary)
    def change_project(
        research_id: str, project_id: str, body: projects.ProjectChange, current: CurrentUser,
    ):
        return projects.change(research, current.id, research_id, project_id, body)

    @app.post(directory, response_model=projects.ProjectSummary)
    def copy_project_file(research_id: str, body: projects.ProjectCopy, current: CurrentUser):
        return projects.copy_file(research, current.id, research_id, body)

    binary = {
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    }

    @app.post(base, response_model=files.ResearchFile, openapi_extra=binary)
    async def upload(
        research_id: str,
        request: Request,
        current: CurrentUser,
        filename: str,
        purpose: Literal["data", "literature"],
        operation_id: str,
    ):
        return await receive(research_id, request, current, filename, purpose, operation_id)

    @app.post(base + "/archive", response_model=files.ArchiveImport, openapi_extra=binary)
    async def upload_archive(
        research_id: str,
        request: Request,
        current: CurrentUser,
        filename: str,
        operation_id: str,
        purpose: Literal["auto", "data", "literature"] = "auto",
    ):
        return await receive(
            research_id, request, current, filename, purpose, operation_id, archive=True
        )

    async def receive(
        research_id, request, current, filename, purpose, operation_id, *, archive=False
    ):
        files.validate_upload(filename, purpose, operation_id, archive=archive)
        await run_in_threadpool(research.get, current.id, research_id)
        staging = research.config.runtime_root / "uploads"
        staging.mkdir(mode=0o700, parents=True, exist_ok=True)
        # No named copy survives a cancelled stream or process crash.
        with tempfile.TemporaryFile(dir=staging) as temporary:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > files.MAX_FILE_SIZE:
                    raise InvalidInputError("文件不能超过50 MiB。")
                await run_in_threadpool(temporary.write, chunk)
            temporary.flush()
            return await run_in_threadpool(
                files.save_upload,
                research,
                current.id,
                research_id,
                temporary,
                filename,
                purpose,
                operation_id,
                archive=archive,
            )

    @app.get(base, response_model=list[files.ResearchFile])
    def listing(research_id: str, current: CurrentUser):
        return files.list_files(research, current.id, research_id)

    @app.get(base + "/archive/skipped", response_model=list[files.SkippedFile])
    def skipped(research_id: str, archive_id: str, current: CurrentUser):
        return files.skipped_members(research, current.id, research_id, archive_id)

    @app.get(base + "/{file_id}", response_model=files.ResearchFile)
    def detail(research_id: str, file_id: str, current: CurrentUser):
        return files.read_file(research, current.id, research_id, file_id)

    @app.post(
        base + "/{file_id}/table",
        response_model=code_table.CodeTablePage,
        response_model_exclude_none=True,
    )
    def upload_table_page(
        research_id: str, file_id: str, body: code_table.ReadTablePage, current: CurrentUser,
    ):
        return code_table.read_upload_page(research, current.id, research_id, file_id, body)

    @app.post(
        base + "/{file_id}/columns", response_class=Response,
        responses={
            200: {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}}
        },
    )
    def project_upload_columns(
        research_id: str, file_id: str, body: code_table.ProjectTable, current: CurrentUser,
    ):
        return Response(
            content=code_table.export_upload_columns(
                research, current.id, research_id, file_id, body
            ),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="grammosaic-columns.csv"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(base + "/{file_id}/content", response_model=files.FileContent)
    def content(
        research_id: str,
        file_id: str,
        current: CurrentUser,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=30, ge=1, le=200),
        page: int = Query(default=1, ge=1),
        sheet: str | None = None,
        match_row: int | None = Query(default=None, ge=2),
        match_column: int | None = Query(default=None, ge=0),
    ):
        return files.read_content(
            research, current.id, research_id, file_id, offset, limit, page, sheet,
            match_row=match_row, match_column=match_column,
        )

    @app.get(base + "/{file_id}/prepared")
    def prepared(
        research_id: str,
        file_id: str,
        current: CurrentUser,
        view: Literal["status", "contents", "search", "passage"] = "status",
        query: str | None = Query(default=None, min_length=1, max_length=500),
        passage_id: str | None = Query(default=None, min_length=1, max_length=80),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=30, ge=1, le=200),
    ):
        if (view == "search") != (query is not None):
            raise InvalidInputError("请仅在搜索视图中提供搜索词。")
        if (view == "passage") != (passage_id is not None):
            raise InvalidInputError("请仅在段落视图中提供段落标识。")
        return files.prepared_file(
            research,
            current.id,
            research_id,
            file_id,
            view,
            query=query,
            passage_id=passage_id,
            offset=offset,
            limit=limit,
        )

    def verified_download(research_id: str, file_id: str, current: CurrentUser):
        item, data = files.verified_original(
            research, current.id, research_id, file_id, include_archive=True
        )
        with download_snapshot(data) as path:
            del data
            yield (
                item,
                path,
                {
                    "ETag": f'"{item["sha256"]}"',
                    "Last-Modified": format_datetime(
                        datetime.fromisoformat(item["created_at"]), usegmt=True
                    ),
                    "X-Content-Type-Options": "nosniff",
                },
            )

    VerifiedDownload = Annotated[tuple, Depends(verified_download, scope="request")]

    @app.get(base + "/{file_id}/original")
    def original(snapshot: VerifiedDownload):
        item, path, headers = snapshot
        if item["media_type"] != "application/pdf":
            raise InvalidInputError("仅支持在浏览器中打开 PDF 原文件。")
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=item["filename"],
            content_disposition_type="inline",
            headers={
                **headers,
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            },
        )

    @app.get(base + "/{file_id}/download")
    def download(snapshot: VerifiedDownload):
        item, path, headers = snapshot
        return FileResponse(
            path,
            media_type=item["media_type"],
            filename=item["filename"],
            content_disposition_type="attachment",
            headers={
                **headers,
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )
