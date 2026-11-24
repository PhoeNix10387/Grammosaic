"""Incorrect read arguments can be repaired; changed preparations remain stale."""

import pytest

from grammosaic.app.storage import PreparationRow
from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.assistant.frozen_reviews import frozen as frozen  # noqa: F401
from tests.fixtures.assistant.frozen_reviews import save_plan, specification
from tests.fixtures.workspace import clients as clients  # noqa: F401


@pytest.fixture
def support(frozen):
    f = frozen
    plan = save_plan(f, specification(f.source.id))
    tools = ResearchTools(f.a.app.state.relationships.research, f.config)
    try:
        yield (
            f,
            tools,
            tools.begin(f.owner, f.research["id"]),
            {
                "plan_id": plan["id"],
                "revision": plan["revision"],
                "preparation_job_id": f.payload["id"],
                **f.ref,
            },
        )
    finally:
        tools.close()


@pytest.mark.parametrize(
    "incorrect",
    [
        {"preparation_id": None},
        {"preparation_id": "another-content"},
        {"source_preparation_id": "saved-preparation"},
    ],
)
def test_mixed_content_arguments_can_be_corrected_in_the_same_context(support, incorrect):
    f, tools, ctx, arguments = support
    rejected = tools.call(ctx, "analysis.support", {**arguments, **incorrect})
    assert rejected.status == "error", rejected
    assert rejected.error.code == "invalid_input"
    assert f"source_preparation_id={f.source.id}" in rejected.error.message
    assert f"preparation_id={f.payload['preparation_id']}" in rejected.error.message
    assert not ctx.results

    corrected = tools.call(ctx, "analysis.support", arguments)
    assert corrected.status == "ok", corrected
    assert corrected.data["value"]["preparation_job_id"] == f.payload["id"]
    assert corrected.data["value"]["plan"]["id"] == arguments["plan_id"]
    assert corrected.data["value"]["generation"] == arguments["expected_generation"]


@pytest.mark.parametrize("incorrect_content", [False, True])
def test_changed_saved_preparation_generation_remains_stale(support, incorrect_content):
    f, tools, ctx, arguments = support
    with f.a.app.state.database.session() as session:
        row = session.get(PreparationRow, f.payload["id"])
        row.generation += 1
        row.payload = {**row.payload, "generation": row.generation}
        session.commit()
    if incorrect_content:
        arguments = {**arguments, "preparation_id": None}
    rejected = tools.call(ctx, "analysis.support", arguments)
    assert rejected.status == "error", rejected
    assert rejected.error.code == "stale_version"
    assert not ctx.results


def test_host_returning_a_different_generation_remains_stale(support, monkeypatch):
    f, tools, ctx, arguments = support
    original = f.service.support_review

    def changed_generation(*args):
        result = original(*args)
        return result.model_copy(update={"generation": result.generation + 1})

    monkeypatch.setattr(f.service, "support_review", changed_generation)
    rejected = tools.call(ctx, "analysis.support", arguments)
    assert rejected.status == "error", rejected
    assert rejected.error.code == "stale_version"
    assert not ctx.results
