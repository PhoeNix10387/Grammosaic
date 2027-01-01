"""Two real assistant turns over the same native synthetic dataset, without a model fit."""

import pytest

from tests.fixtures.assistant.actions import artifact, no_runs, start, step
from tests.fixtures.autoresearch import run_observed
from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.research_journey import journey as journey


def answer(text):
    return {"step": {"kind": "answer", "text": text}}


def test_propose_then_adopt_and_compare_transformed_values(journey):
    f = journey
    f.runtime = f.a.app.state.assistant
    ids = ["grambank:Y1", "dplace:X1"]
    proposal = start(f, "Suggest candidate sources. Do not adopt or run.")
    run_observed(
        f,
        proposal,
        [
            lambda: step("variables.read", ids=ids),
            lambda: step(
                "workspace.proposal.create",
                measurements=ids,
                rationale="A language property and a society measurement",
            ),
            lambda: answer("There are two candidate measurements; none are adopted yet."),
        ],
        automatic=False,
        scope=dict(
            mode="research", target="Save candidate measurements as a pending proposal",
            products=[], forbid=["compute", "adopt", "external"],
        ),
    )

    def study():
        return f.service.get(f.owner, f.research["id"])

    assert not study()["bag"] and no_runs(f)
    offered = artifact(f, proposal, "workspace.proposal.create")["data"]["value"]
    assert offered["status"] == "pending"
    row = start(f, "Adopt both, use the three language groups and log X. Compare coverage only.")

    def material(i):
        return next(m for m in study()["materials"] if m["measurement"]["id"] == ids[i])["id"]

    def value(tool):
        return artifact(f, row, tool)["data"]["value"]

    def form():
        scoped = value("materials.scope")["materials"][0]
        product = value("materials.transform")["material"]
        return step(
            "exploration.form",
            mode="freeze",
            uses=[
                {"label": "Without transform", "material_ids": [scoped["id"], material(1)]},
                {"label": "Log X", "material_ids": [scoped["id"], product["id"]]},
            ],
        )

    run_observed(
        f,
        row,
        [
            lambda: step("workspace.proposals.read"),
            lambda: step("workspace.proposal.resolve", proposal_id=offered["id"], outcome="adopt"),
            lambda: step(
                "materials.scope",
                material_ids=[material(0)],
                scope={"kind": "language", "family_roots": ["lang0001", "lang0003", "lang0004"]},
            ),
            lambda: step(
                "materials.transform",
                input_variable_ids=[material(1)],
                method={"kind": "numeric", "function": "ln"},
            ),
            form,
            lambda: step(
                "exploration.sample",
                sample_ref=value("exploration.form")["joint"]["sample_ref"],
                view="members",
            ),
            lambda: answer("The same languages remain available under both readings."),
        ],
        automatic=False,
        scope=dict(
            mode="research", target="Adopt both and compare coverage before and after log X",
            products=[], forbid=["external"],
        ),
    )
    paired = value("exploration.form")
    assert paired["joint"]["members"] == 3
    assert [u["members"] for u in paired["uses"]] == [3, 3]
    original = material(1)
    derived = value("materials.transform")["material"]["id"]
    assert derived != original
    import math

    rows = value("exploration.sample")["members"]
    assert len(rows) == 3
    for member in rows:
        assert member["values"][derived] == pytest.approx(math.log(member["values"][original]))
    assert no_runs(f)
