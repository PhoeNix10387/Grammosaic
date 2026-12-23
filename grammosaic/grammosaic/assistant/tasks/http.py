"""Owned task and selected-source HTTP routes; no client filesystem paths."""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from research_literature.errors import LiteratureUnavailableError
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

from grammosaic import assistant
from grammosaic.app.research.contracts import Model
from grammosaic.assistant.literature import catalogue_literature
from grammosaic.assistant.tasks.store import (
    ACTIVE,
    ReplaceUserMessage,
    StartTask,
    TaskCommand,
    TaskEvent,
    TaskOut,
    TaskSummary,
)
from grammosaic.assistant.tasks.web_sources import WEB_SOURCE_EVENTS
from grammosaic.assistant.tools.contracts import ToolResult


class SourceOut(Model):
    release: str
    source: dict
    content: dict


class CatalogueOut(Model):
    release: str
    total: int
    offset: int
    items: list[dict]


class RetrievalStatus(Model):
    state: Literal["idle", "loading", "ready", "failed"]
    stage: str
    elapsed_seconds: float
    error: str | None = None
    keyword_state: Literal["not_checked", "ready", "failed"] = "not_checked"
    semantic_state: Literal["not_checked", "ready", "unavailable", "failed"] = "not_checked"


def install_routes(app, runtime, user, config):
    CurrentUser = Annotated[object, Depends(user)]
    store = runtime.store

    @app.get("/api/retrieval/status", response_model=RetrievalStatus)
    def retrieval_status(current: CurrentUser):
        return runtime.retrieval.status()

    from grammosaic.app.research.memory import HostMemoryService
    from grammosaic.app.research.memory_contracts import (
        MemoryCorrection,
        MemorySnapshot,
    )

    memory = HostMemoryService(store.service)
    store.service.memory = memory
    app.state.memory = memory

    @app.get("/api/researches/{research_id}/memory", response_model=MemorySnapshot)
    def read_memory(research_id: str, current: CurrentUser):
        return memory.read(current.id, research_id)

    @app.post("/api/researches/{research_id}/memory", response_model=MemorySnapshot)
    def correct_memory(research_id: str, body: MemoryCorrection, current: CurrentUser):
        return memory.correct(current.id, research_id, body)

    @app.get("/api/researches/{research_id}/tasks", response_model=list[TaskSummary])
    def tasks(
        research_id: str, current: CurrentUser, request: Request, response: Response,
        view: Literal["workbench"] | None = None,
    ):
        tag, values = store.poll(current.id, research_id, view, request.headers.get("if-none-match"))
        headers = {"Cache-Control": "private, no-store", "ETag": tag}
        if values is None:
            return Response(status_code=304, headers=headers)
        response.headers.update(headers)
        if view == "workbench" and not assistant.MULTI_AGENT_ENABLED:
            values = [row for row in values if not row.worker or row.status not in ACTIVE]
        return values

    @app.post("/api/researches/{research_id}/tasks", response_model=TaskOut, status_code=202)
    def start(research_id: str, body: StartTask, current: CurrentUser):
        result = store.command(current.id, research_id, "start", body)
        if result.get("delegation_id") and result.get("parent_id"):
            runtime.cancel(result["parent_id"])
        runtime.submit(current.id, research_id, result)
        return result

    @app.post("/api/researches/{research_id}/messages/replace", response_model=TaskOut, status_code=202)
    def replace_message(research_id: str, body: ReplaceUserMessage, current: CurrentUser):
        from grammosaic.assistant.tasks.replacement import replace_message as replace

        value, cancelled = replace(store, current.id, research_id, body)
        parent = value.get("interrupted_work")
        for task_id in cancelled:
            if parent and task_id == parent["task_id"]:
                runtime.cancel(task_id, generation=parent["generation"] - 1)
            else:
                runtime.cancel(task_id)
        if store.live(value["id"], value["generation"]):
            runtime.submit(current.id, research_id, value)
        return value

    @app.get("/api/researches/{research_id}/tasks/{task_id}", response_model=TaskOut)
    def task(research_id: str, task_id: str, current: CurrentUser):
        return store.get(current.id, research_id, task_id, include_products=True)

    @app.get("/api/researches/{research_id}/tasks/{task_id}/events", response_model=list[TaskEvent])
    def events(
        research_id: str, task_id: str, current: CurrentUser, after: int = Query(default=0, ge=0)
    ):
        values = store.events(current.id, research_id, task_id, after)
        for event in values:
            if event["kind"] == "model_started":
                data = event["data"]
                event["data"] = {"name": data.get("name")}
                if data.get("source") == "surrogate":
                    event["data"]["source"] = "surrogate"
            elif event["kind"] == "evidence_inherited":
                event["data"] = {"count": len(event["data"]["result_refs"])}
            elif event["kind"] == "model_progress":
                event["data"] = {key: event["data"][key] for key in ("state", "code")
                                 if key in event["data"]}
            elif event["kind"] == "tool_started" and event["data"].get("tool") in {
                "code.edit", "code.workspace",
            }:
                arguments = event["data"].get("arguments") or {}
                event["data"]["arguments"] = {key: arguments[key] for key in ("name", "action")
                                              if key in arguments}
            elif event["kind"] in WEB_SOURCE_EVENTS or event["kind"] in {
                "native_feedback",
                "model_failed",
                "late_model_completed",
                "late_model_failed",
            }:
                data = event["data"]
                # Provider narration accompanies tool execution; the accepted answer has its own event.
                event["data"] = {
                    k: v for k, v in data.items() if k in {"metrics", "code", "outcome"}
                }
                if event["kind"] in WEB_SOURCE_EVENTS and data.get("saved_web_sources"):
                    event["data"]["web_sources"] = [
                        {
                            "url": item["source"]["url"],
                            "title": item["source"]["title"],
                            "scope": item["reading"]["scope"],
                        }
                        for item in data["saved_web_sources"]
                    ]
            elif event["kind"] == "decision":
                decision = event["data"].get("decision", {}).get("step", {})
                event["data"] = {
                    "kind": decision.get("kind"),
                    "name": decision.get("name"),
                    "validation_error": "feedback" in event["data"],
                }
        return values

    @app.get(
        "/api/researches/{research_id}/tasks/{task_id}/artifacts",
        response_model=dict[str, ToolResult],
    )
    def artifacts(research_id: str, task_id: str, current: CurrentUser):
        return store.artifacts(current.id, research_id, task_id)

    @app.get(
        "/api/researches/{research_id}/tasks/{task_id}/artifacts/{reference}",
        response_model=ToolResult,
    )
    def artifact(research_id: str, task_id: str, reference: str, current: CurrentUser):
        return store.artifact(current.id, research_id, task_id, reference)

    @app.post("/api/researches/{research_id}/tasks/{task_id}/{action}", response_model=TaskOut)
    def command(
        research_id: str, task_id: str, action: str, body: TaskCommand, current: CurrentUser
    ):
        if action not in {"stop", "continue", "reply"}:
            raise HTTPException(404)
        value = store.command(current.id, research_id, action, body, task_id)
        if action == "stop":
            # A stop receipt names the generation *after* retiring the attempt.
            # Replaying that receipt must never cancel a subsequent retry.
            runtime.cancel(task_id, generation=value["generation"] - 1)
        else:
            runtime.submit(current.id, research_id, value)
        return value

    def check(owner, research_id, release=None):
        store.service.get(owner, research_id)
        current = json.loads((config.literature_root / "current.json").read_text())["sha256"]
        if release is not None and release != current:
            raise HTTPException(409, "文献证据版本已变化。")
        return current

    @app.get("/api/researches/{research_id}/literature/release")
    def release(research_id: str, current: CurrentUser):
        return {"release": check(current.id, research_id)}

    @app.get("/api/researches/{research_id}/literature/catalogue", response_model=CatalogueOut)
    def catalogue(
        research_id: str,
        release: str,
        current: CurrentUser,
        query: str = "",
        priority: str | None = None,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=30, ge=1, le=100),
    ):
        check(current.id, research_id, release)
        try:
            with LiteratureKnowledgeBase(config.literature_root) as library:
                values = catalogue_literature(library, query=query, priority=priority)
                return {
                    "release": release,
                    "total": len(values),
                    "offset": offset,
                    "items": values[offset : offset + limit],
                }
        except ValueError as exc:
            raise HTTPException(409, "文献目录校验不匹配。") from exc

    @app.get("/api/researches/{research_id}/sources/{document_id}", response_model=SourceOut)
    def source(
        research_id: str,
        document_id: str,
        release: str,
        current: CurrentUser,
        identity: str | None = None,
        chapter_id: str | None = None,
        offset: int = Query(default=0, ge=0),
        view: Literal["units", "overview"] = "units",
    ):
        store.service.get(current.id, research_id)
        try:
            with LiteratureKnowledgeBase(config.literature_root) as library:
                if not library.accepts_reading(release, document_id):
                    raise HTTPException(409, "文献证据版本已变化。")
                if identity:
                    value = library.reading_context(document_id, identity)
                    if chapter_id is not None and value["source"].get("chapter", {}).get("id") != chapter_id:
                        raise KeyError("Source identity outside chapter")
                else:
                    entry = library.contents(
                        document_id, offset=offset, limit=30, view=view, chapter_id=chapter_id
                    )
                    value = {"source": entry.pop("source"), "content": entry}
                from grammosaic.assistant.tasks.source_reading import present_book

                present_book(value, library, getattr(store.service, "evidence", None))
                value["source"].pop("pdf_path", None)
                value["source"].pop("source_path", None)
                return {"release": release, **value}
        except KeyError as exc:
            raise HTTPException(404, "未找到该来源位置。") from exc
        except LiteratureUnavailableError as exc:
            raise HTTPException(503, "该文献全文暂未安装，目录仍可查看。") from exc
        except ValueError as exc:
            raise HTTPException(409, "来源版本或校验不匹配。") from exc

    def source_file(research_id, document_id, release, current, *, pdf_only=False):
        store.service.get(current.id, research_id)
        try:
            with LiteratureKnowledgeBase(config.literature_root) as library:
                if not library.accepts_reading(release, document_id):
                    raise HTTPException(409, "文献证据版本已变化。")
                source = library.document_source(document_id)
                source_format = source.get("source_format", "pdf")
                if source_format not in {"pdf", "html"} or (pdf_only and source_format != "pdf"):
                    raise HTTPException(404, "未找到该来源文件。")
                path = Path(source.get("source_path") or source["pdf_path"])
                with path.open("rb") as f:
                    digest = hashlib.file_digest(f, "sha256").hexdigest()
                if digest != source["file_sha256"]:
                    raise HTTPException(409, "来源文件校验不匹配。")
                headers = {"ETag": '"' + digest + '"', "X-Content-Type-Options": "nosniff"}
                if source_format == "html":
                    headers["Content-Security-Policy"] = (
                        "sandbox; default-src 'none'; style-src 'unsafe-inline'; "
                        "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
                    )
                return FileResponse(
                    path,
                    media_type="text/html" if source_format == "html" else "application/pdf",
                    headers=headers,
                    content_disposition_type="inline",
                )
        except KeyError as exc:
            raise HTTPException(404, "未找到该来源文件。") from exc
        except (FileNotFoundError, OSError) as exc:
            raise HTTPException(503, "来源文件暂时不可用。") from exc
        except ValueError as exc:
            raise HTTPException(409, "来源版本或文件校验不匹配。") from exc

    @app.get("/api/researches/{research_id}/sources/{document_id}/file")
    def original_file(research_id: str, document_id: str, release: str, current: CurrentUser):
        return source_file(research_id, document_id, release, current)

    @app.get("/api/researches/{research_id}/sources/{document_id}/pdf")
    def pdf(research_id: str, document_id: str, release: str, current: CurrentUser):
        return source_file(research_id, document_id, release, current, pdf_only=True)
