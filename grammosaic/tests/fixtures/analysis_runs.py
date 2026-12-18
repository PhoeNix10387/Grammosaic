"""A named analysis with a stored, immutable script and a separately editable label."""

from uuid import uuid4

from grammosaic.app.storage import CodeRunRow
from grammosaic.research.code import CodeRun
from grammosaic.research.workspace import now
from tests.fixtures.workspace import op


def executed(client, root, title="冻结的计算", *, analysis=None, status="succeeded"):
    run = CodeRun(
        id=uuid4().hex,
        research_id=root.rsplit("/", 1)[1],
        operation_id=uuid4().hex,
        created_at=now(),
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
