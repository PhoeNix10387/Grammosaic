"""P1 local HTTP boundary. Importing this module does not initialize storage or models."""

import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from grammosaic.app.accounts.service import AuthService
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.errors import GrammosaicError, SocietyCollectionRequiredError
from grammosaic.platform.database import Database
from grammosaic.research.workspace import ResearchService

COOKIE = "grammosaic_session"
FINGERPRINTED_ASSET = re.compile(r"[^/]+-[A-Za-z0-9_-]{8,}\.[A-Za-z0-9.]+")


def create_app(
    config=None, *, allowed_origins=None, assistant_client_factory=None, prewarm_retrieval=False
):
    config = config or ResourceConfig()
    database = Database(config.database_url)
    evidence = FoundationCatalog(config.research_data_root)
    auth = AuthService(database, session_lifetime_hours=config.session_lifetime_hours)
    researches = ResearchService(database, evidence, config=config)
    from grammosaic.research.upload_jobs import UploadPreparation

    researches.upload_preparation = UploadPreparation(researches)
    from grammosaic.assistant.tasks.runtime import AssistantRuntime

    runtime = AssistantRuntime(researches, config, assistant_client_factory)
    numerical_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="numerical")
    researches.numerical_executor = numerical_pool
    from grammosaic.app.preparations.assets import DataAssets
    from grammosaic.app.preparations.service import PreparationService

    preparations = PreparationService(researches, config, DataAssets(config))
    from grammosaic.app.relationships.service import RelationshipService

    relationships = RelationshipService(researches, config, preparations, numerical_pool)
    researches.relationships = relationships
    from grammosaic.app.relationships.inclusion import InclusionService

    inclusions = InclusionService(relationships)
    relationships.inclusions = inclusions
    researches.inclusions = inclusions
    from grammosaic.app.preparations.review import FrozenReviewService

    frozen_reviews = FrozenReviewService(preparations, relationships)
    researches.frozen_reviews = frozen_reviews
    from grammosaic.app.evidence.navigation import NavigationService
    from grammosaic.app.research.continuity import ContinuityService

    navigation = NavigationService(researches, runtime.store, relationships, config)
    continuity = ContinuityService(researches, relationships, navigation)
    researches.navigation = navigation
    researches.continuity = continuity
    researches.preparations = preparations
    runtime.preparations = preparations
    from grammosaic.app.research.actions import ResearchActionService

    actions = ResearchActionService(researches, relationships, runtime)
    researches.actions = actions
    origins = set(
        allowed_origins
        if allowed_origins is not None
        else ("http://127.0.0.1:9019", "http://localhost:9019", *config.extra_browser_origins)
    )

    @asynccontextmanager
    async def lifespan(app):
        database.check()
        from sqlalchemy import select

        from grammosaic.app.storage import TABLES

        with database.session() as session:
            for table in TABLES:
                session.execute(select(table).limit(0))
        from grammosaic.assistant.tasks.code_continuation import recover_notices
        from grammosaic.research import code

        code.recover(researches)
        recover_notices(runtime)
        runtime.store.recover()
        researches.upload_preparation.recover(researches)
        preparations.recover()
        relationships.recover()
        preparations.assets.warmup()
        if prewarm_retrieval:
            runtime.start_retrieval_warmup()
        yield
        code.recover(researches)
        runtime.close()
        researches.upload_preparation.close()
        relationships.recover()
        numerical_pool.shutdown(wait=True, cancel_futures=True)
        preparations.close()
        database.dispose()

    from starlette.middleware.gzip import GZipMiddleware

    app = FastAPI(title="Grammosaic", version="2.0.0", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)
    app.state.database = database
    app.state.assistant = runtime
    app.state.preparations = preparations
    app.state.relationships = relationships
    app.state.inclusions = inclusions
    app.state.frozen_reviews = frozen_reviews
    app.state.navigation = navigation
    app.state.continuity = continuity
    app.state.actions = actions

    @app.middleware("http")
    async def boundary(request: Request, call_next):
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

    from grammosaic.assistant.tasks.http import install_routes

    install_routes(app, runtime, user, config)

    from grammosaic.app.preparations.http import install_routes as install_preparations

    install_preparations(app, preparations, user)

    from grammosaic.app.relationships.http import install_routes as install_relationships

    install_relationships(app, relationships, user)

    from grammosaic.app.preparations.review_http import install_routes as install_frozen_reviews

    install_frozen_reviews(app, frozen_reviews, user)
    from grammosaic.app.preparations.wide import install_routes as install_wide
    from grammosaic.app.relationships.inclusion_http import install_routes as install_inclusions

    install_wide(app, frozen_reviews, user)
    install_inclusions(app, inclusions, user)

    from grammosaic.app.evidence.http import install_navigation_routes
    from grammosaic.app.research.continuity_http import install_routes as install_continuity

    install_navigation_routes(app, navigation, user)
    install_continuity(app, continuity, user)
    from grammosaic.app.report_routes import install_routes as install_reports

    install_reports(app, researches, relationships, user)

    from grammosaic.app.research.action_http import install_routes as install_actions

    install_actions(app, actions, user)

    from grammosaic.app.accounts import http as auth_routes
    from grammosaic.app.evidence import http as evidence_routes
    from grammosaic.app.research import http as research_routes

    for route in (auth_routes, research_routes, evidence_routes):
        route.install_routes(app, auth, researches, evidence, runtime, config, user)

    from grammosaic.research.code_http import install_routes as install_code

    install_code(app, researches, user)
    from grammosaic.research.files_http import install_routes as install_files

    install_files(app, researches, user)
    from grammosaic.research.http import install_routes as install_workspace

    install_workspace(app, researches, user)

    return app
