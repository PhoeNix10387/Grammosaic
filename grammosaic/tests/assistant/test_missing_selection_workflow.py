"""A missing-chart attachment supplies comparisons and a direct read of the same source rows."""

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.context import reference_directory
from grammosaic.assistant.tasks.object_readings import object_readings
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.objects import ExplorationReference, ResearchExplorationQuery
from grammosaic.research.visualizations import CreateVisualization, create
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


@pytest.fixture(scope="module")
def study(foundation_app):
    client, service = foundation_app
    rid, _, owner, materials = setup_study(client, service, ["grambank:GB079", "grambank:GB080"])
    columns = [m["id"] for m in materials.values()]
    return service, rid, owner, columns


def test_reference_changes_denominator_and_macroarea_limits_actual_originals(foundation_app):
    client, service = foundation_app
    rid, _, owner, materials = setup_study(client, service, ["wals:81A", "wals:85A"])
    a, b = [m["id"] for m in materials.values()]
    request = ExplorationReference(
        query=ResearchExplorationQuery(variables=[a, b]),
        reading={"view": "map"},
        missing_pattern={b: "no_observation"},
        missing_scope={"base": "column", "column_id": a,
                       "group": {"dimension": "wals.languages.macroarea", "key": "Australia"}},
    )
    frozen = freeze_reference(service, owner, rid, request)
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, rid)
        ctx.references = [frozen]
        (receipt,) = read_discussion(tools, ctx)
        reading = compact(receipt)["data"]
        assert reading["selected_objects"] == reading["selected_missing_pattern"]["units"] == 46
        diagnosis = reading["missing_diagnosis"]
        comparison = diagnosis["displayed_comparison"]
        assert comparison["selected_in_base"] == 46
        assert comparison["denominator"] == 95
        assert comparison["pattern_in_all_groups"] == 348
        args = diagnosis["member_names_read"]["arguments"]
        members = tools.call(ctx, "exploration.missing_records", args)
        assert members.status == "ok", members.error
        assert members.data["value"]["total"] == 46
    finally:
        tools.close()


def test_saved_view_reader_retains_the_displayed_area_denominator_and_exact_site(foundation_app):
    client, service = foundation_app
    rid, _, owner, materials = setup_study(client, service, ["wals:81A", "wals:85A"])
    a, b = [m["id"] for m in materials.values()]
    view = create(
        service, owner, rid,
        CreateVisualization(operation_id="wals-area", title="语序", material_ids=[a, b]),
    )
    focus = {"kind": "visualization", "visualization_id": view.id}
    screen = {
        **focus, "reading": "missing", "missing_pattern": {b: "no_observation"},
        "missing_scope": {
            "base": "column", "column_id": a,
            "group": {"dimension": "wals.languages.macroarea", "key": "Australia"},
        },
    }
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, rid)
        [reading] = object_readings(service, ctx, screen)
        assert reading["reading"] == "missing"
        assert reading["selected_objects"] == 46
        reader = reading["read"]
        result = tools.call(ctx, reader["tool"], reader["arguments"])
        assert result.status == "ok", result.error
        members = result.data["value"]["members"]
        assert len(members["object_keys"]) == reading["selected_objects"]
        comparison = members["missing_diagnosis"]["displayed_comparison"]
        assert (comparison["selected_in_base"], comparison["denominator"]) == (46, 95)

        sites = view.data.descriptive.sample_sites
        index, site = next((i, s) for i, s in enumerate(sites) if s.common_usable)
        screen = {
            **focus, "matrix_base": "column", "selection_mode": "compare",
            "object_keys": list(site.object_keys), "site_indices": [index],
        }
        [reading] = object_readings(service, ctx, screen)
        reader = reading["read"]
        result = tools.call(ctx, reader["tool"], reader["arguments"])
        assert result.status == "ok", result.error
        value = result.data["value"]
        assert value["request"].items() >= screen.items()
        stats = value["members"]["statistics"]
        assert stats["selected"]["matrix"]["total_weight"] == 1
        assert (
            stats["full"]["matrix"]["total_weight"] - 1
            == stats["remainder"]["matrix"]["total_weight"]
        )
    finally:
        tools.close()


def test_large_selection_keeps_two_views_and_reopens_the_exact_requests(study):
    service, rid, owner, columns = study
    source = ExplorationReference(
        query=ResearchExplorationQuery(variables=columns),
        missing_pattern=dict.fromkeys(columns, "unknown"),
    )
    original = freeze_reference(service, owner, rid, source)
    keys = original["members"]["object_keys"][::-1]
    captures = [
        freeze_reference(service, owner, rid, ExplorationReference(
            query=source.query, missing_pattern=source.missing_pattern,
            object_keys=keys, reading={"view": view},
        ))
        for view in ("missing", "map")
    ]
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, rid)
        ctx.references = captures
        receipts = read_discussion(tools, ctx)
        handles = EvidenceHandles()
        for receipt in receipts:
            handles.register(receipt)
        directory = reference_directory(captures, receipts)
        frame = handles.encode({
            "references": directory, "requested_reads": [compact(r) for r in receipts],
            "delegated_request": {"references": directory},
        })
        prompt = HostedPrompt({}, [], None, {}, handles)
        messages = prompt.render(dict(frame), "guidance", "这两个选区一样吗？", None)
        context = messages[1]["content"]["research_context"]
        assert context["references"] == context["delegated_request"]["references"]
        for index, view in enumerate(("missing", "map")):
            ref = context["references"][index]
            summary = context["requested_reads"][index]["data"]
            assert summary["reading"]["view"] == ref["selection"]["reading"]["view"] == view
            assert summary["selected_objects"] == len(keys)
            assert keys[-1] not in str(ref)
            read = ref["request_read"]
            result = tools.call(ctx, read["tool"], handles.decode_inputs(read["arguments"]))
            assert result.status == "ok", result.error
            assert result.data["value"] == captures[index]["request"]
            assert frame["references"][index]["request"]["object_keys"] == keys
        # Without a delivered receipt the selection has to remain self-contained.
        other = HostedPrompt({}, [], None, {}, handles)
        raw = other.render({"references": directory}, "guidance", "请核对", None)
        assert raw[1]["content"]["research_context"]["references"] == directory
    finally:
        tools.close()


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
        selected = receipt["result_ref"] + "#/data/value/members"
        original = tools.call(ctx, "evidence.result", {"result_ref": selected})
        assert original.status == "ok", original.error
        reopened = compact(original.model_dump(mode="json"), result_lookup=ctx.results.get)
        assert "exploration.missing_records" in direct_readers(tools.tools, reopened)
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


def test_manual_comparison_receipt_preserves_three_scopes(foundation_app):
    client, service = foundation_app
    rid, _, owner, materials = setup_study(client, service, ["wals:81A"])
    query = ResearchExplorationQuery(variables=[materials["wals:81A"]["id"]])
    data = service.read_exploration(owner, rid, query, full_population=True)
    keys = [row.object_key for row in data.observations if row.society_area == "Inner Asia"]
    assert len(keys) == 98
    request = ExplorationReference(
        query=query, object_keys=keys, common_sample_ref=data.descriptive.sample_ref,
        selection_mode="compare",
    )
    frozen = freeze_reference(service, owner, rid, request)
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, rid)
        ctx.references = [frozen]
        (receipt,) = read_discussion(tools, ctx)
        view = compact(receipt, candidate_read=True)["data"]
        assert "raw_record" not in str(view)
        assert view["common_sample_ref"] == data.descriptive.sample_ref
        assert receipt["result_ref"] in view["reuse_selection"]
        for name, sov, valid, missing in (
            ("selected", 34, 44, 54),
            ("remainder", 530, 1332, 1232),
            ("full", 564, 1376, 1286),
        ):
            scope = view["statistics"][name]
            (column,) = scope["variables"]
            counts = {item["code"]: item["count"] for item in column["categories"]}
            assert counts["81A-1"] == sov
            assert sum(counts.values()) == column["valid_units"] == valid
            assert column["exclusion_reasons"] == {"no_observation": missing}
            assert scope["candidate_units"] == valid + missing
    finally:
        tools.close()
