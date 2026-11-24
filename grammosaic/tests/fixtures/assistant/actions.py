"""Reusable inert-queue owned action lab and deterministic production worker helpers."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.app.storage import ResearchRecord
from grammosaic.assistant.tasks.execution import DurableTools
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.assistant.tools.types import Invocation
from tests.fixtures.assistant.native import response
from tests.fixtures.assistant.relationships import install_synthetic_measurements, owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients, op


@pytest.fixture
def action_lab(owned, monkeypatch):
    o = owned
    o.runtime = o.a.app.state.assistant
    o.actions = o.a.app.state.actions
    o.measurements = install_synthetic_measurements(
        o.service.research.evidence, o.reader, monkeypatch
    )
    o.submitted = []
    monkeypatch.setattr(o.runtime, "submit", lambda *args: o.submitted.append(args[-1]))
    o.action_root = f"/api/researches/{o.research['id']}/actions"
    yield o
    o.runtime.close()


def start(o, text="Suggest a grounded next step", **extra):
    r = o.service.research.get(o.owner, o.research["id"])
    return o.runtime.store.command(
        o.owner,
        r["id"],
        "start",
        StartTask(
            **op(
                expected_version=r["version"],
                question=text,
                references=extra.pop(
                    "references",
                    [{"kind": "plan", "plan_id": o.workspace_plan["id"]}]
                    if getattr(o, "workspace_plan", None)
                    else [],
                ),
                **extra,
            )
        ),
    )


def tools(o, row):
    def emit(kind, data):
        return o.runtime.store.write(row["id"], row["generation"], kind, data)

    tool = DurableTools(o.runtime, row, row["generation"], emit)
    ctx = Invocation(
        o.owner,
        o.research["id"],
        row["input"],
        task_id=row["id"],
        task_generation=row["generation"],
        references=row.get("references", []),
    )
    return tool, ctx


def call(o, row, name, **args):
    tool, ctx = tools(o, row)
    try:
        return tool.call(ctx, name, args)
    finally:
        tool.close()


def post(o, route, body):
    response = o.a.post(o.action_root + route, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def task(o, identity):
    return o.runtime.store.get(o.owner, o.research["id"], identity)


def finish(o, row):
    assert o.runtime.store.write(row["id"], row["generation"], "result", {}, status="succeeded")


def artifact(o, row, name):
    return next(
        v
        for v in o.runtime.store.artifacts(o.owner, o.research["id"], row["id"]).values()
        if v["tool"] == name and v["status"] == "ok"
    )


def run_script(o, row, decisions, *, purpose="choose_next_step", skills=None):
    """Full production worker with checkable synthetic decisions, not a real model test."""

    class Client:
        client = None

        async def respond(self, **args):
            value = response(decisions.pop(0)())
            return value, {"source": "synthetic_strict_response"}

        async def close(self):
            pass

    o.runtime.client_factory = Client
    o.runtime._execute(o.owner, o.research["id"], row)
    assert not decisions
    return task(o, row["id"])


def step(name, **args):
    return {"step": {"kind": "tool", "name": name, "arguments": args}}


def ask_step(action, target):
    return step(
        "research.ask",
        **op(
            question="What should we do next?",
            options=[
                {
                    "id": "next",
                    "label": action,
                    "reason": "Inspect the saved existing-method specification",
                    "gaps": ["Substantive support requires review"],
                    "consequence": "Only the named action",
                    "action": action,
                    "target": target,
                }
            ],
        ),
    )


def choose(o, row, *, outcome="select", text=""):
    q = artifact(o, row, "research.ask")["data"]["value"]
    reply = post(
        o,
        "/choices",
        op(
            question_id=q["id"],
            outcome=outcome,
            option_id="next" if outcome == "select" else None,
            text=text,
        ),
    )
    assert reply["execution_authorized"] is False
    return reply


def target(o, present=True):
    from grammosaic.research.objects import WorkspacePlan
    from tests.fixtures.requested_analysis import design_from_specification

    source_ids = {
        variable.description.id: (
            variable.description.id
            if ":" in variable.description.id
            else variable.source_reference.database + ":" + variable.description.id
        )
        for variable in o.reader.source.variables
    }
    with o.service.database.session() as session:
        record = session.get(ResearchRecord, o.research["id"])
        if present:
            design = design_from_specification(o.plan["specification"])
            scope = design.pop("scope")
            plan = WorkspacePlan(
                id=op()["operation_id"],
                title="Explicit plan",
                version=1,
                variables=[
                    {
                        "id": "material-" + identity,
                        "name": identity,
                        "measurement": o.measurements[source_ids[identity]],
                        "scope": {
                            "kind": "language"
                            if source_ids[identity].startswith(("grambank:", "wals:"))
                            else "society"
                        },
                    }
                    for identity in (
                        design["y_id"],
                        *[term["variable_id"] for term in design["terms"]],
                    )
                ],
                definition=design,
                scope=scope,
                analysis_plan_id=o.plan["id"],
                preparation_job_id=o.plan["preparation"]["preparation_job_id"],
            ).model_dump(mode="json")
            from grammosaic.data.measurements.store import content_reference
            from tests.fixtures.measurements import adopt_frozen_materials

            definitions, interpretations = {}, {}
            for variable in o.reader.source.variables:
                identity = source_ids[variable.description.id]
                definition = variable.description.model_copy(update={"id": identity})
                definitions[identity] = definition
                interpretations[identity] = [
                    value.model_copy(update={"measurement": content_reference(definition)})
                    for value in variable.interpretations
                ]
            adopt_frozen_materials(
                session, record, plan["variables"], definitions, interpretations
            )
            record.payload = {
                **record.payload,
                "plans": [*record.payload["plans"], plan],
                "materials": [
                    *record.payload["materials"],
                    *(
                        material
                        for material in plan["variables"]
                        if material["id"] not in {m["id"] for m in record.payload["materials"]}
                    ),
                ],
            }
            o.workspace_plan = plan
        else:
            o.workspace_plan = None
        session.commit()
