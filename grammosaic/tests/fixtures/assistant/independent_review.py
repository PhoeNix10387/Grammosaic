"""Inert reviewer with real scoped inputs, calculation, journals and accounting."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from grammosaic.storage.workspace import EventRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.assistant.actions import start, tools
from tests.fixtures.knowledge import upload

OUTCOME = {
    "kind": "assessment", "support": [{"text": "Both records agree.", "sources": ["S1"]}],
    "counterexamples": [], "undetermined": [], "limitations": [],
}
SCRIPT = {
    "kind": "calculation", "language": "python",
    "script": "import csv\nprint(len(list(csv.reader(open('/work/files/S1.csv')))) - 1)",
}


def _model(requests, responses, closed):
    class Reader:
        metered = True
        activity_source = "surrogate"

        async def respond(self, **kwargs):
            requests.append(kwargs)
            answer = next(responses)
            if isinstance(answer, Exception):
                raise answer
            text = json.dumps({"review": answer})
            return {
                "status": "completed", "output": [{
                    "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": text}],
                }],
            }, {
                "codex_thread_id": str(uuid4()),
                "codex_thread_usage": {
                    "input_tokens": 14, "cached_input_tokens": 2, "output_tokens": 1,
                },
            }

        async def close(self):
            closed.append(True)

    return Reader


@pytest.fixture
def lab(action_lab):
    box = action_lab
    item = upload(box, "key,x\na,1\nb,1\n", "private.csv")
    row = start(box, "核对两行是否相同。原任务的猜测只保留在这里。")
    assert box.runtime.store.write(row["id"], 1, "progress", {}, status="running")
    host, ctx = tools(box, row)
    record = host.call(ctx, "research.files", {"file_id": item["id"]})
    assert record.status == "ok"
    args = {
        "mode": "independent", "question": "Are both values identical?",
        "sources": [{"result_ref": record.result_ref, "whole_file": True}],
    }
    host.review_parent = SimpleNamespace(
        client=object(), active_native_call=None, receipt_deadline=None,
    )
    requests, closed = [], []
    try:
        yield SimpleNamespace(
            host=host, ctx=ctx, args=args, requests=requests, closed=closed,
            bind=lambda mode: host.bind_scope(
                ctx, dict(mode=mode, target="表", products=[], forbid=[]),
            ),
        )
    finally:
        host.close()


def run_review(lab, *responses, args=None):
    async def call():
        lab.host.review_factory = _model(lab.requests, iter(responses), lab.closed)
        lab.host.review_loop = asyncio.get_running_loop()
        return await asyncio.wait_for(
            asyncio.to_thread(lab.host.call, lab.ctx, "research.review", args or lab.args), 20
        )

    return asyncio.run(call())


def review_events(lab, kind):
    with lab.host.service.database.session() as session:
        return [
            event.payload["data"] for event in session.scalars(
                select(EventRow).where(EventRow.task_id == lab.ctx.task_id).order_by(EventRow.id)
            ) if event.payload["kind"] == kind
        ]
