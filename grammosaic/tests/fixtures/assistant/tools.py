"""Reusable isolated tools fixtures; no test module imports."""

from functools import cache
from uuid import uuid4

import pytest

from grammosaic.app.accounts.initialization import initialize_accounts
from grammosaic.app.accounts.service import AuthService
from grammosaic.app.assets import DataAssets
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.config import ResourceConfig
from grammosaic.data.sources.foundation import FoundationData
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.platform.database import Base, Database
from grammosaic.research.workbench.state import CreateResearch, EditResearch
from grammosaic.research.workspace import ResearchService
from grammosaic.storage.workspace import TABLES


@cache
def source_read_assets():
    """Read the installed foundation used by the application's current research tools."""
    config = ResourceConfig()
    return FoundationData(config.research_data_root)


@pytest.fixture
def tools(tmp_path):
    config = ResourceConfig(runtime_root=tmp_path)
    db = Database(config.database_url)
    initialize_accounts(db)
    Base.metadata.create_all(db.engine, tables=TABLES)
    auth = AuthService(db, session_lifetime_hours=1)
    for name in ("alice", "bob"):
        auth.register(name, "isolated-password")
    service = ResearchService(db, FoundationCatalog(config.research_data_root),config=config)
    service.assets = DataAssets(service.evidence.foundation)
    tool = ResearchTools(service, config)
    yield tool
    tool.close()
    service.assets.close()
    db.dispose()


def begin(tools, template="blank"):
    r = tools.service.command(
        "alice", "create", CreateResearch(operation_id=str(uuid4()), template=template)
    )
    return tools.begin("alice", r["id"])


def call(tools, ctx, name, /, **args):
    result = tools.call(ctx, name, args)
    assert result.status != "error", result
    return result


def edit(tools, ctx):
    r = tools.service.get(ctx.owner, ctx.research_id)
    return tools.service.command(
        ctx.owner,
        "edit",
        EditResearch(
            operation_id=str(uuid4()),
            expected_version=r["version"],
            **{k: r[k] for k in ("title", "question")},
            notes="new edit",
        ),
        ctx.research_id,
    )


def create(tools, owner="alice"):
    return tools.service.command(
        owner,
        "create",
        CreateResearch(operation_id=str(uuid4()), question="代词包含式与生计方式有关系吗？"),
    )


def start(runtime, research, question):
    return runtime.store.command(
        "alice",
        research["id"],
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=research["version"],
            question=question,
        ),
    )
