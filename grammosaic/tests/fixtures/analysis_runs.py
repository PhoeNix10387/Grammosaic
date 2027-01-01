"""A named analysis with a stored, immutable script and a separately editable label."""

import time
from uuid import uuid4

import pytest

from grammosaic.platform.time import utc_now_iso
from grammosaic.research import code
from grammosaic.research.code import CodeRun
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.workspace import op


def executed(client, root, title="冻结的计算", *, analysis=None, status="succeeded"):
    run = CodeRun(
        id=uuid4().hex,
        research_id=root.rsplit("/", 1)[1],
        operation_id=uuid4().hex,
        created_at=utc_now_iso(),
        title=title,
        language="python",
        code="print(7)",
        status=status,
    ).model_dump(mode="json")
    with client.app.state.database.session() as session:
        session.add(
            CodeRunRow(
                id=run["id"],
                research_id=run["research_id"],
                operation_id=run["operation_id"],
                payload=run,
            )
        )
        session.commit()
    target = root + "/analyses"
    command = op(title="原分析", code_run_ids=[run["id"]])
    response = (
        client.patch(target + "/" + analysis["id"], json=command)
        if analysis
        else client.post(target, json=command)
    )
    assert response.status_code == 200, response.text
    return response.json(), run


def wait_for_code(state, run, *, timeout=12):
    run_id = run if isinstance(run, str) else run.id
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        run = code.read_run(*state, run_id)
        if run.status not in {"queued", "running"}:
            return run
        time.sleep(0.02)
    pytest.fail(f"stuck in {run.status} ({run.error})")
