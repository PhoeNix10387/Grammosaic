"""Actual-message start context around an explicit editable workspace plan."""

import json

import pytest

from grammosaic.app.research import action_contracts as c
from grammosaic.app.storage import PreparationRow, ResearchRecord
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.modeling.methods.additive_service import read_input
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.measurements import bind_frozen_preparation
from tests.fixtures.workspace import op


def design_from_specification(spec):
    design = {
        key: spec[key]
        for key in (
            "y_id",
            "y_codes",
            "society_collection_id",
            "intercept_prior",
            "scope",
            "parameters",
        )
    }
    design["terms"] = []
    for term in spec["terms"]:
        value = {
            key: term[key] for key in ("kind", "variable_id", "prior", "representation_reason")
        }
        if term["kind"] in {"nominal", "ordinal"}:
            value.update(
                code_ids=[level["code_id"] for level in term["levels"]],
                ordered_code_ids=term.get("ordered_code_ids"),
            )
        else:
            value.update({key: term[key] for key in ("transform", "unit", "scale")})
        design["terms"].append(value)
    return design


@pytest.fixture
def requested(owned, monkeypatch):
    o = owned
    o.actions = o.a.app.state.actions
    o.runtime = o.a.app.state.assistant
    o.submitted = []
    monkeypatch.setattr(o.runtime, "submit", lambda *args: o.submitted.append(args[-1]))
    # This fixture uses synthetic Y/X definitions from the saved scientific fixture.
    monkeypatch.setattr(o.actions.research.evidence, "measurements", lambda values: None)
    return o


def context(task):
    return c.ActionContext(task_id=task["id"], generation=task["generation"])


def task(o, *, has_plan=True, attach=True, question="请按当前保存方案开始分析。"):
    with o.service.database.session() as session:
        research = session.get(ResearchRecord, o.research["id"])
        definition = design_from_specification(o.plan["specification"])
        scope = definition.pop("scope")
        plan = WorkspacePlan(
            id=op()["operation_id"],
            title="Explicit saved plan",
            version=1,
            variables=[
                {
                    "id": "material-" + identity,
                    "name": identity,
                    "measurement": {"id": identity, "sha256": "synthetic"},
                    "scope": {"kind": "language" if identity == definition["y_id"] else "society"},
                }
                for identity in (
                    design_from_specification(o.plan["specification"])["y_id"],
                    *[
                        t["variable_id"]
                        for t in design_from_specification(o.plan["specification"])["terms"]
                    ],
                )
            ],
            definition=definition,
            scope=scope,
            preparation_job_id=o.plan["preparation"]["preparation_job_id"] if has_plan else None,
            analysis_plan_id=o.plan["id"] if has_plan else None,
        ).model_dump(mode="json")
        frozen = read_input(o.input_dir, expected_input_id=o.input_id)
        definitions = {
            value["id"]: value for value in json.loads((o.input_dir / "codebooks.json").read_text())
        }
        bind_frozen_preparation(
            session,
            research,
            session.get(PreparationRow, o.plan["preparation"]["preparation_job_id"]),
            plan["variables"],
            definitions,
            {
                identity: reading["interpretations"]
                for identity, reading in frozen["measurement_readings"].items()
            },
        )
        research.payload = {
            **research.payload,
            "plans": [*research.payload["plans"], plan],
            "materials": [*research.payload["materials"], *plan["variables"]],
        }
        session.commit()
        o.workspace_plan = plan
        request = StartTask(
            **op(
                expected_version=research.version,
                question=question,
                references=[{"kind": "plan", "plan_id": plan["id"]}] if attach else [],
            )
        )
    return o.runtime.store.command(o.owner, o.research["id"], "start", request)
