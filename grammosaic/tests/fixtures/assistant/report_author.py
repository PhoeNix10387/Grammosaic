"""Start a durable writing task and construct a minimal cited report."""

from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.workspace import op


def writing_task(client, config, research, question="Write a brief report.", **options):
    actions = client.app.state.actions
    tools = ResearchTools(actions.research, config)
    owner = client.get("/api/auth/me").json()["id"]
    ctx = tools.begin(owner, research["id"])
    store = actions.tasks
    task = store.command(
        owner,
        ctx.research_id,
        "start",
        StartTask(**op(expected_version=research["version"], question=question, **options)),
    )
    assert store.write(task["id"], task["generation"], "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], task["generation"]
    return tools, ctx, store


def draft(reference):
    return {
        "title": "Evidence brief",
        "answer": {
            "text": "The saved source describes the scope of this study.",
            "basis": "inference",
            "qualification": "The relationship remains open.",
            "evidence_refs": [reference],
        },
    }
