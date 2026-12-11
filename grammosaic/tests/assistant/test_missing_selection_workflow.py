"""A missing-chart attachment supplies comparisons and a direct read of the same source rows."""

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.objects import ExplorationReference, ResearchExplorationQuery
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


@pytest.fixture(scope="module")
def study(foundation_app):
    client, service = foundation_app
    rid, _, owner, materials = setup_study(client, service, ["grambank:GB079", "grambank:GB080"])
    columns = [m["id"] for m in materials.values()]
    return service, rid, owner, columns


@pytest.mark.parametrize("reason,count", [("unknown", 60), ("no_observation", 95)])
def test_real_chart_to_exact_originals(study, reason, count):
    service, rid, owner, columns = study
    request = ExplorationReference(
        query=ResearchExplorationQuery(variables=columns),
        reading={"view": "missing"},
        missing_pattern=dict.fromkeys(columns, reason),
    )
    frozen = freeze_reference(service, owner, rid, request)
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, rid)
        ctx.references = [frozen]
        (receipt,) = read_discussion(tools, ctx)
        reading = compact(receipt)["data"]
        assert reading["selected_missing_pattern"]["units"] == count
        diag = reading["missing_diagnosis"]
        assert diag["counts"]["language"]["selected_not_included"] == count
        assert sum(row["candidates"] for row in diag["cause_overlap"]) == count
        assert len(diag["causes"]) == 2 and all(
            row["candidates"] == count for row in diag["causes"]
        )
        assert len(diag["groups_with_most_selected_members"]) < diag["total_group_rows"]
        assert "exploration.missing_records" in direct_readers(tools.tools, reading)
        read = diag["original_records_read"]
        args = read["arguments"]
        page = tools.call(ctx, read["tool"], args)
        assert page.status == "ok", page.error
        page = page.data["value"]
        assert page["total"] == count and page["has_more"]
        (member,) = page["members"]
        assert member["site"]["name"] == reading["member_examples"][0]["name"]
        rows = member["columns"]
        assert [r["column_id"] for r in rows] == columns
        assert all(r["reason"] == reason for r in rows)
        if reason == "no_observation":
            assert not any(r["observations"] for r in rows)
        else:
            assert all(r["observations"][0]["observation"]["raw_record"] for r in rows)
            assert all(r["observations"][0]["observation"]["source"] == "grambank" for r in rows)
            projection = compact(tools.call(ctx, read["tool"], args).model_dump(mode="json"))
            address = projection["data"]["value"]["members"][0]["columns"][0]["examples"][0][
                "original_read"
            ]
            exact = tools.call(ctx, address["tool"], address["arguments"])
            assert exact.status == "ok"
            assert (
                exact.data["value"]["observation"]["raw_record"]
                == rows[0]["observations"][0]["observation"]["raw_record"]
            )
        names = tools.call(ctx, read["tool"], {**args, "view": "members", "limit": 100})
        assert len(names.data["value"]["rows"]) == count
        assert "columns" not in names.data["value"]["rows"][0]
        for dim in ("area", "family"):
            args2 = dict(args, view="groups", dimension=dim, unit="language", order="loss_fraction")
            offset, groups = 0, []
            while offset is not None:
                # A page break must not change the denominator or double-count selected languages.
                r = tools.call(ctx, read["tool"], {**args2, "limit": 100, "offset": offset})
                assert r.status == "ok", r.error
                groups.extend(r.data["value"]["rows"])
                offset = r.data["value"]["next_offset"]
            fractions = [
                g["selected_not_included"] / g["eligible"] for g in groups if g["eligible"]
            ]
            assert fractions == sorted(fractions, reverse=True)
            assert sum(g["selected_not_included"] for g in groups) == count
            assert sum(g["eligible"] for g in groups) == diag["counts"]["language"]["eligible"]
    finally:
        tools.close()
