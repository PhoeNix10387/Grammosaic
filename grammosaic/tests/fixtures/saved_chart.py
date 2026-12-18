"""Saved two-row CSV and a reproducible native chart, with no live code execution."""

import hashlib

import pytest

from grammosaic.app.storage import CodeRunRow
from grammosaic.research.code import CodeArtifact, CodeRun, _root
from grammosaic.research.code_views import SaveChart
from grammosaic.research.workspace import now
from tests.fixtures.workspace import create


def record_invocation(service, run):
    import sys

    from grammosaic.research.code_environment import freeze_invocation, record

    root = _root(service, run.research_id, run.id)
    (root / "files.json").write_text("[]")
    run.environment = freeze_invocation(root, run, {}, "{}")
    run.environment = record(root, run, sys.executable)


@pytest.fixture
def saved_csv(clients, request):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    raw = getattr(request, "param", b"category,value,group\nB,2,g1\nA,3,g2\n")
    run = CodeRun(
        id="saved-synthetic",
        research_id=research["id"],
        operation_id="fixture",
        title="Saved synthetic data",
        language="python",
        code="# saved fixture",
        status="succeeded",
        created_at=now(),
        artifacts=[
            CodeArtifact(
                name="data.csv",
                media_type="text/csv",
                size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                url="/fixture",
            )
        ],
    )
    path = _root(service, run.research_id, run.id) / "work" / "outputs"
    path.mkdir(parents=True)
    (path / "data.csv").write_bytes(raw)
    record_invocation(service, run)
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=run.id,
                operation_id=run.operation_id,
                research_id=research["id"],
                payload=run.model_dump(mode="json"),
            )
        )
        session.commit()
    return client, service, owner, research["id"], run, raw


def command(**patch):
    return SaveChart(
        operation_id=patch.pop("operation_id", "author-one"),
        title="New chart",
        chart=dict(
            kind="bar",
            source=dict(artifact_name="data.csv"),
            x="category",
            y="value",
            category_order=["A", "B"],
            category_labels={"A": "甲"},
            group="group",
            group_order=["g2", "g1"],
            group_labels={"g2": "第二组"},
            show_legend=False,
        ),
        selections=[
            dict(
                id="row-0",
                label="B",
                unit="CSV record",
                sources=[dict(artifact_name="data.csv", row_indices=[0])],
            )
        ],
        **patch,
    )
