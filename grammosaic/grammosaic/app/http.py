"""HTTP application boundary. Importing this module does not initialize storage or models."""

import asyncio
import logging
import re
from contextlib import ExitStack, asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.errors import GrammosaicError, SocietyCollectionRequiredError, diagnostic
from grammosaic.platform.database import Database
from grammosaic.platform.handover import dispatching, service_lifetime, writing_request
from grammosaic.research.workspace import ResearchService

COOKIE = "grammosaic_session"
FINGERPRINTED_ASSET = re.compile(r"[^/]+-[A-Za-z0-9_-]{8,}\.[A-Za-z0-9.]+")


class PublishedRequests:
    """Hold admission through body consumption, response and ASGI background work."""

    def __init__(self, app, root, *, ready=None):
        self.app = app
        self.root = root
        self.ready = ready

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return

        with writing_request(self.root) as admitted:
            if admitted and (self.ready is None or self.ready()):
                await self.app(scope, receive, send)
                return
        response = JSONResponse(
            {
                "detail": "工作台正在更新，本次操作尚未提交。请稍后重试。",
                "code": "service_updating",
            },
            status_code=503,
            headers={"Retry-After": "5", "Cache-Control": "no-store"},
        )
        await response(scope, receive, send)


def create_app(
    config=None, *, allowed_origins=None, assistant_client_factory=None, prewarm_retrieval=False,
    prewarm_calculations=False, release_id=None,
):
    config = config or ResourceConfig()
    database = Database(config.database_url)
    evidence = FoundationCatalog(config.research_data_root)
    auth = AuthService(database, session_lifetime_hours=config.session_lifetime_hours)
    researches = ResearchService(database, evidence, config=config)
    from grammosaic.assistant.tools.handlers.public_text import read_page_pdf
    from grammosaic.research.upload_jobs import UploadPreparation

    researches.read_page_pdf = read_page_pdf
    researches.upload_preparation = UploadPreparation(researches)
    from grammosaic.assistant.tasks.runtime import AssistantRuntime

    runtime = AssistantRuntime(researches, config, assistant_client_factory)
    from grammosaic.app.assets import DataAssets

    assets = DataAssets(evidence.foundation)
    researches.assets = assets
    from grammosaic.app.evidence.navigation import NavigationService
    from grammosaic.app.research.continuity import ContinuityService

    navigation = NavigationService(researches, runtime.store, config)
    continuity = ContinuityService(researches, navigation)
    researches.navigation = navigation
    researches.continuity = continuity
    from grammosaic.app.research.actions import ResearchActionService

    actions = ResearchActionService(researches, runtime)
    researches.actions = actions
    origins = set(allowed_origins if allowed_origins is not None else config.extra_browser_origins)
    if allowed_origins is None and not release_id:
        origins.update(("http://127.0.0.1:9019", "http://localhost:9019"))

    @asynccontextmanager
    async def lifespan(app):
        # Also release partially started services on a failed warmup or recovery.
        with (
            service_lifetime(config.runtime_root, database=database.sqlite_path),
            ExitStack() as cleanup,
        ):
            cleanup.callback(database.dispose)
            cleanup.callback(assets.close)
            if prewarm_calculations:
                from tempfile import TemporaryDirectory
                from threading import Thread

                from grammosaic.research.code_environment import warm_public_runtime

                directory = cleanup.enter_context(TemporaryDirectory(prefix="grammosaic-fonts-"))
                worker = Thread(
                    target=warm_public_runtime, args=(researches, directory),
                    name="numerical-prewarm", daemon=True,
                )
                worker.start()
                cleanup.callback(worker.join)
            cleanup.callback(researches.numerical_executor.shutdown)
            cleanup.callback(researches.upload_preparation.close)
            cleanup.callback(runtime.close)
            async with running(cleanup):
                yield

    recovering = False

    @asynccontextmanager
    async def running(cleanup):
        nonlocal recovering
        database.check()
        from sqlalchemy import select

        from grammosaic.storage.workspace import TABLES, ensure_workbench_triggers

        with database.session() as session:
            for table in TABLES:
                session.execute(select(table).limit(0))
            ensure_workbench_triggers(session.connection(), repair=False)
        from grammosaic.assistant.tasks.code_continuation import recover_deliveries
        from grammosaic.research import code
        from grammosaic.research.completion_retry import CompletionRetry
        from grammosaic.research.privacy import before_recovery, retry_during_service

        before_recovery(database, config.runtime_root)
        researches.completion_retry = CompletionRetry()
        cleanup.callback(researches.completion_retry.close)
        code.recover(researches)
        cleanup.callback(code.recover, researches, shutting_down=True)
        if prewarm_calculations:
            assets.prewarm_classification()
        else:
            assets.warmup()
        if prewarm_retrieval:
            runtime.start_retrieval_warmup()

        def resume():
            nonlocal recovering
            # Recovering an unsent request consumes its one automatic restart.
            # Do not claim it on a verification boot that cannot dispatch it.
            with dispatching(config.runtime_root) as admitted:
                if not admitted:
                    return
                researches.upload_preparation.recover(researches)
                deliveries = recover_deliveries(runtime)
                code.resume_waiting(researches)
                for owner, research_id, task_id in deliveries:
                    task = runtime.store.get(owner, research_id, task_id)
                    runtime.submit(owner, research_id, task)
                recovering = False

        async def wait_for_release():
            try:
                while recovering:
                    await asyncio.sleep(0.1)
                    resume()
            except Exception as error:
                app.state.recovery_failed = True
                logging.getLogger(__name__).error(
                    "Deferred workspace recovery failed (%s)", diagnostic(error)
                )
                raise

        # A normal boot must propagate errors before serving any requests. A
        # fenced boot can serve reads but must recover before accepting writes.
        recovering = True
        resume()
        async with retry_during_service(database, config.runtime_root):
            pending = asyncio.create_task(wait_for_release()) if recovering else None
            try:
                yield
            finally:
                if pending:
                    pending.cancel()
                    with suppress(asyncio.CancelledError):
                        await pending

    from starlette.middleware.gzip import GZipMiddleware

    app = FastAPI(title="Grammosaic", version="2.0.0", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)
    app.state.recovery_failed = False
    app.state.database = database
    app.state.assistant = runtime
    app.state.research = researches
    app.state.assets = assets
    app.state.navigation = navigation
    app.state.continuity = continuity
    app.state.actions = actions

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        if app.state.recovery_failed and request.url.path == "/openapi.json":
            return JSONResponse(
                {"detail": "工作台维护中，请稍后重试。"},
                status_code=503, headers={"Cache-Control": "no-store"},
            )
        origin = request.headers.get("origin")
        forwarded_local_origin = (
            allowed_origins is None
            and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
            and origin == str(request.base_url).rstrip("/")
        )
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and origin not in origins
            and not forwarded_local_origin
        ):
            return JSONResponse({"detail": "Untrusted request origin"}, status_code=403)
        response = await call_next(request)
        path = request.url.path
        if release_id and path == "/openapi.json":
            response.headers["X-Grammosaic-Release"] = release_id
        fingerprinted_asset = path.startswith("/assets/") and FINGERPRINTED_ASSET.fullmatch(path[8:])
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
            if fingerprinted_asset and response.status_code in {200, 206, 304}
            else "no-store"
        )
        return response

    @app.exception_handler(GrammosaicError)
    async def domain_error(request, error):
        body = {"detail": str(error) or error.user_message, "code": error.code}
        if isinstance(error, SocietyCollectionRequiredError):
            body["collections"] = error.collections
        return JSONResponse(body, status_code=error.status_code)

    def user(request: Request):
        current = auth.user_for_token(request.cookies.get(COOKIE))
        if current is None:
            raise HTTPException(401, "Authentication required")
        return current

    from grammosaic.app.assistant_http import install_routes

    install_routes(app, runtime, user, config)

    from grammosaic.app.assets import install_routes as install_assets

    install_assets(app, assets, user)

    from grammosaic.app.evidence.http import install_navigation_routes
    from grammosaic.app.research.continuity_http import install_routes as install_continuity

    install_navigation_routes(app, navigation, user)
    install_continuity(app, continuity, user)
    from grammosaic.app.report_routes import install_routes as install_reports

    install_reports(app, researches, user)

    from grammosaic.app.research.action_http import install_routes as install_actions

    install_actions(app, actions, user)

    from grammosaic.app.accounts import http as auth_routes
    from grammosaic.app.evidence import http as evidence_routes
    from grammosaic.app.research import http as research_routes

    for route in (auth_routes, research_routes, evidence_routes):
        route.install_routes(app, auth, researches, evidence, runtime, config, user)

    from grammosaic.app.research.code_http import install_routes as install_code

    install_code(app, researches, user)
    from grammosaic.app.research.files_http import install_routes as install_files

    install_files(app, researches, user)
    from grammosaic.app.research.page_images_http import install_routes as install_page_images

    install_page_images(app, researches, user)
    from grammosaic.app.research.workspace_http import install_routes as install_workspace

    install_workspace(app, researches, user)

    if release_id:
        app.add_middleware(
            PublishedRequests, root=config.runtime_root, ready=lambda: not recovering
        )

    return app
