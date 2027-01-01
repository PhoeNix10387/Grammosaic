"""Shared project intake and real research tool execution in isolated client studies."""

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import create, op


def intake(client, *entries):
    rid = create(client)["id"]
    scope = (client.app.state.research, client.get("/api/auth/me").json()["id"], rid)
    response = send(client, rid, packed(*entries))
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    return scope, dict(project_id=project["id"], revision=project["revision"])


def command(project, argv, *, language="python", cwd=".", paths=None, **kw):
    return op(
        title="Replication", language=language,
        project=dict(**project, argv=argv, cwd=cwd, paths=paths), **kw,
    )


@pytest.fixture
def exercise(clients):
    client = clients[0]
    app = client.app.state
    service = app.research
    scope = (service, client.get("/api/auth/me").json()["id"], create(client)["id"])
    tools = ResearchTools(service, app.assistant.config)
    ctx = tools.begin(*scope[1:])

    def call(name="code.execute", /, **body):
        receipt = tools.call(ctx, name, body)
        assert receipt.status == "ok", receipt
        return receipt.data["value"]

    try:
        yield scope, call, client
    finally:
        tools.close()
