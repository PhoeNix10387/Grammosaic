"""Purpose navigation opens scoped contracts and supports a separate full directory."""

from grammosaic.assistant.tools.capability_routes import DOMAINS, route_requests
from grammosaic.assistant.tools.registry import capability_navigation, register_tools
from tests.fixtures.assistant.advice import driver


def test_concept_search_opens_the_real_control_and_definition_reader_together():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.reference_kinds = {"material"}
    assert "search_variables" not in agent.native_surface()[2]
    opened = agent.apply(Decision(step={"kind": "tools", "names": ["discover:variable search"]}))
    assert set(opened["opened_tools"]) == {"search_variables", "variables.read"}
    group, = opened["catalogue"]["results"][0]["groups"]
    assert group["controls"] == ["search_variables"]
    assert [t["name"] for t in group["tools"]] == ["variables.read"]
    assert {"search_variables", "variables__read"} <= agent.native_surface()[2].keys()
    assert not {"variables.keyword", "variables.semantic"} & set(agent.requirements.allowed_tools)


def test_read_only_follow_through_does_not_offer_a_fresh_computation_or_publication():
    from grammosaic.assistant.tools.discovery import discovery_instructions, optional_routes

    agent = driver()
    agent.requirements.allowed_tools = ["code.workspace", "workspace.report.read"]
    agent.requirements.discoverable_tools = ["variables.read"]
    agent.requirements.background_delivery = True
    permitted, controls = agent.permitted_routes(), optional_routes(agent)
    index = capability_navigation(agent.tools.tools, permitted, controls=controls)
    assert "revise or publish report" not in str(index)
    assert "variable search" not in str(index)
    exposed = {f["name"]: f["description"] for f in agent.native_surface(hosted=True)[0]}
    guidance = discovery_instructions(permitted, controls) + str(exposed)
    for name in ("search_variables", "code.execute", "code.edit", "workspace.report.generate"):
        assert name not in guidance


def test_directory_and_open_contract_follow_the_same_workspace_permissions():
    from grammosaic.assistant.workflows.research_guidance import research_instructions
    from grammosaic.assistant.workflows.runner import Decision

    assert "finish.direction" not in research_instructions()
    for background in (True, False):
        agent = driver()
        agent.requirements.background_delivery = background
        agent.requirements.allowed_tools = []
        permitted = ["code.workspace", "code.read", "research.files"]
        if not background:
            permitted += ["code.execute", "code.edit", "workspace.inquiry.save"]
        agent.requirements.discoverable_tools = permitted
        original = agent.tools.tools["code.workspace"]
        index = agent.apply(Decision(step={"kind": "tools", "names": ["discover:functions"]}))
        entries = index["catalogue"]["results"][0]["tools"]
        summary = next(t["description"] for t in entries if t["name"] == "code.workspace")
        agent.apply(Decision(step={
            "kind": "tools", "names": ["code.workspace", "code.read", "research.files"],
        }))
        surface = {fn["name"]: fn for fn in agent.native_surface(hosted=True)[0]}
        workspace = surface["code__workspace"]
        actions = workspace["parameters"]["properties"]["action"]["enum"]
        for verb in ("fork", "create"):
            assert (verb in summary.lower()) == (verb in actions) == (not background)
        assert ("fork" in str(workspace).lower()) == (not background)
        assert ("workspace_import" in surface["code__read"]["description"]) == (not background)
        assert "from_name" in workspace["parameters"]["properties"]
        assert ("code.execute" in surface["research__files"]["description"]) == (not background)
        assert ("finish.direction" in surface["finish"]["description"]) == (not background)
        assert agent.tools.tools["code.workspace"] is original
        assert "fork" in original.discovery_summary


def test_partial_delivery_menu_names_only_the_available_action():
    agent = driver()
    for operation, present, absent in [
        ("chart.save", "create charts", "generate"),
        ("workspace.report.generate", "report", "chart"),
    ]:
        routes = {operation, "workspace.report.read"}
        index = capability_navigation(agent.tools.tools, routes)
        delivery = next(d for d in index["domains"] if d["name"] == "delivery")
        assert present in delivery["description"].lower()
        assert absent not in delivery["description"].lower()


def test_only_a_repeated_unchanged_directory_stops_and_never_a_research_read():
    import pytest

    from grammosaic.assistant.tools.discovery import DiscoveryProgress

    progress = DiscoveryProgress()
    def observe(version=1, work=None, **extra):
        receipt = {"opened_tools": [], "already_available": ["research.history"], **extra}
        progress.observe(["research.history"], receipt, version=version, work=work)
        return receipt

    assert "instruction" not in observe()
    assert "instruction" in observe()
    assert "instruction" not in observe(2)
    assert "instruction" not in observe(2, work={"available": ["a"]})
    assert "instruction" not in observe(2, opened_tools=["research.history"])
    assert "instruction" not in observe(2)
    assert "instruction" not in observe(2, catalogue=["different result"])
    assert "instruction" not in observe(2, kept_readings=["result"])
    progress.reset()
    assert "instruction" not in observe()
    assert "instruction" in observe()
    with pytest.raises(RuntimeError, match="no_progress"):
        observe()


def test_study_discovery_distinguishes_question_readings_originals_and_decisions():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.requirements.allowed_tools = []
    agent.requirements.discoverable_tools = list(agent.tools.tools)

    def discover(*purposes):
        return agent.apply(Decision(step={
            "kind": "tools", "names": ["discover:" + p for p in purposes],
        }))

    def workspace_fields():
        return next(
            f["parameters"]["properties"] for f in agent.native_surface(hosted=True)[0]
            if f["name"] == "workspace__read"
        )

    receipt = discover("research graph", "audit", "failed runs", "current judgments",
                       "judgment history", "read evidence roles")
    assert receipt["opened_tools"] == ["workspace.read"]
    for result in receipt["catalogue"]["results"]:
        group, = result["groups"]
        assert [t["name"] for t in group["tools"]] == ["workspace.read"]
    assert {"inquiry", "judgments", "audit"} <= set(workspace_fields()["part"]["enum"])
    assert "target" not in workspace_fields()
    assert discover("source dependencies")["opened_tools"] == ["workspace.read"]
    assert "target" in workspace_fields()
    assert discover("read finding")["opened_tools"] == ["research.memory", "research.record.read"]
    assert discover("assign evidence roles")["opened_tools"] == ["workspace.judgment.save"]


def test_evidence_roles_can_be_read_without_offering_a_decision_outside_scope():
    reader, writer = "workspace.read", "workspace.judgment.save"
    permitted = set(driver().tools.tools)
    assert route_requests(["discover:evidence roles"], permitted)[0] == []
    assert route_requests(["discover:evidence roles"], permitted - {writer})[0] == [reader]
    assert route_requests(["discover:evidence uses"], permitted)[0] == [reader]
    assert route_requests(["discover:read original observations"], permitted)[0] == [
        "variables.read", "data.connections",
    ]


def test_registered_tools_are_reachable_from_domains():
    dispatcher = driver().tools
    dispatcher.web_provider = "codex"
    register_tools(dispatcher)
    covered = {name for domain in DOMAINS for group in domain.capabilities for name in group.tools}
    assert covered == set(dispatcher.tools)
    assert all(len(group.tools) <= 3 for domain in DOMAINS for group in domain.capabilities)


def test_native_names_open_the_same_tools_as_exact_registry_names():
    from grammosaic.assistant.workflows.runner import Decision

    def configured_agent():
        agent = driver()
        agent.tools.web_provider = "codex"
        register_tools(agent.tools)
        agent.requirements.allowed_tools = []
        agent.requirements.discoverable_tools = list(agent.tools.tools)
        return agent

    def open_name(name):
        return configured_agent().apply(Decision(step={"kind": "tools", "names": [name]}))

    for name in configured_agent().tools.tools:
        expected = open_name(name)
        assert name in expected["opened_tools"]
        assert open_name(name.replace(".", "__")) == expected, name


def test_restricted_native_name_is_rejected_alongside_explicit_group():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.requirements.allowed_tools = []
    agent.requirements.discoverable_tools = ["exploration.read"]
    receipt = agent.apply(Decision(step={
        "kind": "tools", "names": ["exploration__sample", "open:sample exploration"],
    }))
    assert receipt["opened_tools"] == ["exploration.read"]
    assert receipt["unavailable_tools"] == ["exploration.sample"]


def test_discovery_finds_scientific_operations_by_their_published_meaning():
    permitted = set(driver().tools.tools)
    for query, tool in [
        ("auxiliary coverage", "exploration.imputation"),
        ("paired bootstrap", "exploration.sensitivity"),
        ("record hypothesis", "research.record.save"),
    ]:
        for objects in ((), ("common_sample",)):
            opened, _ = route_requests(["discover:" + query], permitted, objects)
            assert opened == [tool]
            restricted, _ = route_requests(["discover:" + query], permitted - {tool}, objects)
            assert tool not in restricted


def test_combined_purposes_open_starters_alongside_exact_names():
    permitted = set(driver().tools.tools)
    names, selection = route_requests(["samples", "literature", "exploration.read", "unknown.tool"], permitted)
    assert names == [
        "exploration.read", "literature.keyword", "literature.hybrid", "unknown.tool",
    ]
    assert selection is None
    assert route_requests(["open:compare samples", "open:language society matching"], permitted)[0] == [
        "exploration.compare", "data.connections",
    ]


def test_free_text_opens_a_group_and_preserves_other_purpose_results():
    tools = driver().tools.tools
    names, selection = route_requests(
        ["discover:read a private PDF", "discover:predictive checks"], set(tools),
    )
    assert names == ["research.files", "code.execute"]
    result = capability_navigation(tools, set(tools), selection=selection)
    assert [item["query"] for item in result["results"]] == [
        "read a private PDF", "predictive checks",
    ]
    assert result["results"][0]["groups"][0]["open"] == "open:uploads"


def test_directory_and_routing_are_filtered_by_current_permissions():
    tools = driver().tools.tools
    permitted = {"workspace.path.read", "exploration.read", "literature.keyword"}
    names, selection = route_requests(
        ["samples", "discover:literature", "research.history", "discover:all", "discover:functions"], permitted,
    )
    assert names == ["exploration.read", "literature.keyword", "research.history"]
    navigation = capability_navigation(tools, permitted)
    assert set(navigation) == {"domains"}
    assert {domain["name"] for domain in navigation["domains"]} == {
        "sources", "samples", "collaboration",
    }
    result = capability_navigation(
        tools,
        permitted,
        [{"type": "function", "name": "literature__keyword"}],
        selection=selection,
    )
    assert set(result) == {"results"}
    scoped, grouped, full = result["results"]
    assert grouped["groups_by_domain"]["samples"] == ["sample exploration"]
    assert grouped["full_directory"] == "discover:functions"
    assert "tools" not in grouped
    assert scoped["groups"] == [{
        "domain": "sources", "open": "open:literature search",
        "tools": [{"name": "literature.keyword"}],
    }]
    assert {entry["name"] for entry in full["tools"]} == permitted


def test_unavailable_exact_groups_do_not_route_to_a_different_capability():
    permitted = {"research.files"}
    assert route_requests(["open:code artifacts"], permitted) == (
        ["open:code artifacts"],
        None,
    )
    assert route_requests(["discover:code artifacts"], permitted) == (
        [],
        {"queries": ["code artifacts"]},
    )


def test_ambiguous_operations_expose_choices_and_use_the_actual_target():
    tools = driver().tools.tools
    permitted = {"exploration.compare", "code.artifact"}
    route = ["discover:compare"]
    names, selection = route_requests(route, permitted)
    assert not names
    result, = capability_navigation(tools, permitted, selection=selection)["results"]
    assert set(result["choose"]) == {"open:compare samples", "open:code artifacts"}
    assert route_requests(route, permitted, {"code"})[0] == ["code.artifact"]
    assert route_requests(route, permitted, {"exploration"})[0] == ["exploration.compare"]
    assert not route_requests(route, permitted, {"exploration", "code"})[0]
    assert route_requests(["discover:read uploaded paper"], tools, {"upload"})[0] == ["research.files"]
    assert "chart.save" in route_requests(["discover:draw a chart from a saved table"], tools, {"csv"})[0]
    assert route_requests(["discover:method for an ordinal outcome"], tools)[0] == ["code.execute"]
    assert route_requests(["discover:results"], set(tools))[0] == [
        "code.artifact",
        "code.artifact.replace",
    ]


def test_opening_an_attached_table_keeps_chart_creation_discoverable():
    from grammosaic.assistant.tools.native_bindings import opening_tools

    ref = {"kind": "code", "request": {"artifact_name": "table.CSV", "run_id": "r"},
           "value": {"status": "succeeded", "artifacts": [{"name": "table.CSV"}]}}
    assert opening_tools({"chart.save"}, [ref]) == []
    assert route_requests(["visualization"], {"chart.save"}, {"csv"})[0] == ["chart.save"]
    assert opening_tools({"code.artifact"}, [ref]) == ["code.artifact"]
    assert opening_tools({"chart.save"}, [{**ref, "value": {"status": "running"}}]) == []
    assert opening_tools({"chart.save"}, [{**ref, "request": {"artifact_name": "other.csv"}}]) == []


def test_reading_a_sample_or_report_does_not_select_a_method_or_a_progress_snapshot():
    from grammosaic.assistant.tools.native_bindings import direct_readers, opening_tools

    readers = {"exploration.sample", "exploration.diagnose"}
    methods = {"exploration.imputation", "exploration.sensitivity", "exploration.masked_prediction"}
    assert set(direct_readers(readers | methods, {"sample_ref": "sample:a"})) == readers
    assert opening_tools(readers | methods, [{"kind": "common_sample"}]) == ["exploration.sample"]
    report = {"workspace.report.read", "workspace.report.generate", "workspace.report.progress"}
    assert opening_tools(report, [{"kind": "report"}]) == ["workspace.report.read"]
    assert set(route_requests(["report"], report)[0]) == report - {"workspace.report.progress"}
    assert route_requests(["progress snapshot"], report)[0] == ["workspace.report.progress"]
    both = {"variables.read", "data.connections", "literature.catalogue"}
    assert set(route_requests(["original observations", "library catalogue"], both)[0]) == both


def test_operational_status_keeps_fallback_and_does_not_revoke_an_exact_retry():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.tools.known_unavailable = lambda ctx: {"literature.hybrid": "Use literature.keyword."}
    def open_names(*names):
        return agent.apply(Decision(step={"kind": "tools", "names": names}))
    grouped = open_names("literature", "samples")
    assert set(grouped["opened_tools"]) == {"literature.keyword", "exploration.read"}
    assert "literature.hybrid" in grouped["currently_unavailable"]
    assert open_names("literature.hybrid")["opened_tools"] == ["literature.hybrid"]
    agent.close_stage_contracts()
    agent.tools.known_unavailable = lambda ctx: {}
    assert set(open_names("literature")["opened_tools"]) == {"literature.keyword", "literature.hybrid"}


def test_stage_releases_incidental_actions_but_preserves_a_named_pending_action():
    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    names = ["workspace.visualize", "workspace.visualization.read", "chart.save"]
    agent.requirements.discoverable_tools.extend(names)
    agent.apply(Decision(step={"kind": "tools", "names": ["open:visualization"]}))
    assert set(names) <= set(agent.requirements.allowed_tools)
    agent.apply(Decision(step={"kind": "tools", "names": ["chart.save"]}))
    agent.close_stage_contracts()
    assert set(agent.requirements.allowed_tools).intersection(names) == {"chart.save"}


def test_focused_read_can_open_execution_and_search_without_executing():
    from types import SimpleNamespace

    from grammosaic.assistant.workflows.runner import Decision

    agent = driver()
    agent.reference_kinds = {"code"}
    agent.requirements.discoverable_tools.append("code.execute")
    agent.start_request = SimpleNamespace(references=[])
    assert not {"code__execute", "search_variables"} & agent.native_surface()[2].keys()
    receipt = agent.apply(
        Decision(step={"kind": "tools", "names": ["code.execute", "search_variables"]})
    )
    assert set(receipt["opened_tools"]) == {
        "code.execute",
        "search_variables",
    }
    assert {"code__execute", "search_variables"} <= agent.native_surface()[2].keys()
    repeat = agent.apply(
        Decision(step={"kind": "tools", "names": ["code.execute", "search_variables"]})
    )
    assert repeat["opened_tools"] == []
    assert set(repeat["already_available"]) == {"code.execute", "search_variables"}
    agent.close_stage_contracts()
    # A specifically requested operation remains open until it is used.
    assert "code__execute" in agent.native_surface()[2]
    assert not agent.ctx.research.get("code_runs")


def test_opening_group_labels_can_be_used_together_without_listing_functions():
    tools = driver().tools.tools
    permitted = {"literature.keyword", "exploration.read", "code.execute", "data.source_schema"}
    menu = capability_navigation(tools, permitted)
    groups = [g for domain in menu["domains"] for g in domain["groups"]]
    opened, catalogue = route_requests(groups, permitted)
    assert set(opened) == permitted and catalogue is None
    assert route_requests(["open:computation"], permitted) == (["code.execute"], None)
    opened, catalogue = route_requests(["open:source tables"], permitted)
    assert opened == []
    result = capability_navigation(tools, permitted, selection=catalogue)["results"][0]
    assert any(g["open"] == "open:source data" for g in result["groups"])


def test_attached_material_reads_sent_counts_after_current_material_changes():
    from types import SimpleNamespace

    from grammosaic.assistant.tasks.object_readings import object_readings
    from grammosaic.assistant.tools.native_bindings import direct_readers

    ref = {"kind": "material", "material_id": "m"}
    sent = {"id": "m", "adoption": {"id": "m", "digest": "original"}}
    ctx = SimpleNamespace(
        references=[{"request": ref, "value": sent}], research={"materials": [{"id": "m"}]}
    )
    reading, = object_readings(None, ctx, None)
    assert reading["distribution_read"]["arguments"] == {
        "query": {"variables": ["m"], "input_materials": [sent]}
    }
    assert direct_readers({"exploration.read"}, reading) == ["exploration.read"]
    assert direct_readers({"measurement.read"}, reading) == []
    ctx.research["materials"] = []
    assert object_readings(None, ctx, None) == [reading]


def test_domain_starts_from_identified_object_and_preserves_other_purposes():
    tools = set(driver().tools.tools)
    grouped = ["samples", "literature"]
    assert route_requests(grouped, tools, {"common_sample", "literature"})[0] == [
        "exploration.sample", "literature.contents", "literature.read",
    ]
    assert route_requests(["open:literature search"], tools, {"literature"})[0] == [
        "literature.keyword", "literature.hybrid",
    ]


def test_sources_route_offers_the_permitted_entry_points_without_preselecting_a_library():
    permitted = {"evidence.sources", "literature.keyword", "literature.hybrid", "web.fetch",
                 "research.files", "workspace.literature.add"}
    opened, _ = route_requests(["sources"], permitted, unavailable={"literature.hybrid"})
    assert set(opened) == {"evidence.sources", "research.files", "literature.keyword", "web.fetch"}
    offline, _ = route_requests(["sources"], permitted - {"web.fetch"})
    assert "web.fetch" not in offline and "evidence.sources" in offline
    _, selection = route_requests(["discover:sources"], permitted)
    groups = capability_navigation(dict.fromkeys(permitted), permitted, selection=selection,
                                   native_tools=[{"name": k.replace(".", "__"), "type": "function"}
                                                 for k in permitted])
    assert len(groups["results"][0]["groups"]) >= 4
