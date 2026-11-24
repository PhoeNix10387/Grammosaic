"""The common native turn must retain the original preparation identity."""

# ruff: noqa: F811
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.assistant.tasks.preparation_overview import validate_overview
from grammosaic.errors import ConflictError
from tests.fixtures.assistant.frozen_reviews import frozen  # noqa: F401
from tests.fixtures.workspace import clients  # noqa: F401


@pytest.mark.parametrize(
    "field,value",
    [
        ("generation", 2),
        ("status", "stopped"),
        ("preparation_id", "another-preparation"),
        ("source_preparation_id", "another-source"),
    ],
)
def test_late_overview_rejects_changed_original(frozen, field, value):
    original = PreparationOut.model_validate(frozen.payload)
    changed = deepcopy(frozen.payload)
    changed[field] = value
    tools = SimpleNamespace(
        check=lambda ctx: None,
        service=SimpleNamespace(frozen_reviews=None),
        preparations=SimpleNamespace(get=lambda *args: changed),
    )
    ctx = SimpleNamespace(owner="alice", research_id=original.research_id)
    with pytest.raises(ConflictError):
        validate_overview(tools, ctx, SimpleNamespace(preparation=original))


def test_overview_projection_keeps_conditions_errors_and_readable_details():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.tasks.preparation_overview import overview_context

    original = {
        "tool": "data.availability",
        "result_ref": "result:availability",
        "status": "ok",
        "input": {"preparation_job_id": "p"},
        "data": {
            "value": {
                "preparation_job_id": "p",
                "value": {
                    "conditions": ["All selected X must be valid in the same society"],
                    "known_eligible_languages": 2,
                    "pairs": [{"id": "pair"}],
                    "languages": [{"id": "language"}],
                },
            }
        },
    }
    error = {
        "tool": "data.wide_schema",
        "result_ref": "result:error",
        "status": "error",
        "data": None,
        "error": {
            "code": "unavailable",
            "user_message": "Frozen measurement references unavailable",
        },
    }
    raw = dict(
        wide_schema=error,
        wide_summary=None,
        availability=original,
        data_gaps=["Frozen measurement references unavailable"],
    )
    view = overview_context(SimpleNamespace(model_dump=lambda **kw: deepcopy(raw)))
    assert view["wide_schema"] == error
    assert view["data_gaps"] == raw["data_gaps"]
    assert (
        view["availability"]["data"]["value"]["conditions"]
        == original["data"]["value"]["value"]["conditions"]
    )
    for read in view["availability"]["additional_reads"]:
        if read["tool"] == "evidence.result":
            value = resolve({original["result_ref"]: original}, read["arguments"]["result_ref"])
            assert value == original["data"]["value"]["value"][read["content"]]
    assert "pairs" in original["data"]["value"]["value"]
