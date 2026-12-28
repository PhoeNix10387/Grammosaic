"""Run a real script with explicit mappings between output rows and original records."""

from uuid import uuid4

from tests.fixtures.inquiry import ok
from tests.fixtures.workspace import op


def upload(client, root, data, name="observations.tsv"):
    return ok(
        client.post(
            root + "/files",
            params={"filename": name, "purpose": "data", "operation_id": uuid4().hex},
            content=data,
            headers={"Content-Type": "application/octet-stream"},
        )
    )


def choices(*uses):
    return dict(
        estimand="每个对象有多少条异形记录",
        sample_selection="有编号的记录",
        method="按对象计数",
        weighting="按记录等权",
        rationale="每行保留一个对象的记录数，词形区别可回到原记录核查。",
        calculation_inputs=list(uses),
    )


def run(client, root, files, code, *uses):
    result = ok(
        client.post(
            root + "/code-runs",
            json=op(
                title="归并记录",
                language="python",
                files=files,
                code=code,
                science_choices=choices(*uses),
            ),
        )
    )
    assert result["status"] == "succeeded", result.get("error")
    return result


def trace(client, root, target):
    return ok(client.post(root + "/evidence/trace", json=target))
