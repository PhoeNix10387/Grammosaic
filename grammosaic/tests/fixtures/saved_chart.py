"""Saved two-row CSV and a reproducible native chart, with no live code execution."""

import hashlib

import pytest

from grammosaic.platform.time import utc_now_iso
from grammosaic.research.code import CodeArtifact, CodeRun, _root
from grammosaic.research.code_views import SaveChart
from grammosaic.storage.workspace import CodeRunRow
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
        created_at=utc_now_iso(),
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


def add_csv(service, run, name, raw):
    outputs = _root(service, run.research_id, run.id) / "work" / "outputs"
    outputs.mkdir(parents=True, exist_ok=True)
    (outputs / name).write_bytes(raw)
    artifact = CodeArtifact(
        name=name,
        media_type="text/csv",
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        url="/fixture",
    )
    run.artifacts.append(artifact)
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        if row is None:
            record_invocation(service, run)
            row = CodeRunRow(id=run.id, operation_id=run.operation_id, research_id=run.research_id)
            session.add(row)
        row.payload = run.model_dump(mode="json")
        session.commit()


def weighted_chart(fixture, extra=b""):
    _, service, owner, research, run, _ = fixture
    raw = (
        b"design,id,lang,group,outcome,wt\n"
        b"A,1,shared,a,z,1\nA,1,shared,b,z,1\nA,2,other,a,y,3\n"
        b"B,2,other,b,y,1\nB,1,shared,a,z,1\n" + extra
    )
    name = "members.csv"
    add_csv(service, run, name, raw)
    command = SaveChart(
        operation_id="weighted",
        title="任意标题",
        chart=dict(
            kind="bar",
            source=dict(artifact_name="data.csv"),
            x="key",
            y="answer",
            contributions=dict(
                artifact_name=name,
                scenario="design",
                key="id",
                label="lang",
                group="group",
                groups={"b": "对照", "a": "比较"},
                focal="a",
                category="outcome",
                target="y",
                weight="wt",
                scale="percent",
            ),
        ),
        selections=[
            dict(
                id="a",
                label="A",
                unit="差值",
                sources=[dict(artifact_name="data.csv", row_indices=[0])],
            )
        ],
    )
    return (service, owner, research, run.id), command
