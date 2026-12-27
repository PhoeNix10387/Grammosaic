from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import register_reference
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.tools.worker_scope import allowed_worker_tools
from grammosaic.research.objects import ExplorationReference
from tests.fixtures.assistant.source_receipts import task
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools


def test_keep_discussion_members_and_reuse_rule(tools):
    ctx = begin(tools)
    task(tools, ctx, TaskStore(tools.service, tools.config))

    def value(name, **kwargs):
        return call(tools, ctx, name, **kwargs).data["value"]

    assert not {"exploration.lists", "exploration.lists.save"} & set(
        allowed_worker_tools(tools.tools)
    )
    card = tools.service.evidence.cards["wals:63A"]
    bag = value("workspace.bag.add", variables=[{k: card[k] for k in ("id", "sha256")}])
    query = {"variables": [bag["materials"][0]["id"]]}
    original = value("exploration.read", query=query)["descriptive"]
    ref = original["sample_ref"]
    keys = original["sample_sites"][0]["object_keys"]
    request = ExplorationReference(common_sample_ref=ref, query=query, object_keys=keys)
    frozen = freeze_reference(tools.service, ctx.owner, ctx.research_id, request)
    attachment = register_reference(ctx, frozen)
    assert value("exploration.lists")["total"] == 0
    name = "exploration.lists.save"
    unrelated = call(tools, ctx, "exploration.lists")
    bad = tools.call(ctx, name, {"command": dict(title="Bad", source_ref=unrelated.result_ref)})
    assert bad.error.code == "invalid_reference"
    assert tools.call(ctx, name, {"command": dict(title="Empty")}).error.code == "invalid_input"
    pinned = value(name, command=dict(title="First", source_ref=attachment["result_ref"]))
    assert pinned["count"] == 1
    subset = value("exploration.read", query=dict(query, member_list_ref=pinned["ref"]))[
        "descriptive"
    ]
    assert subset["candidate_units"] == 1
    assert (
        tools.call(ctx, name, {"command": dict(ref=pinned["ref"], sample_ref=ref)}).status
        == "error"
    )
    rule = dict(sample_ref=ref, audit={"base": "joint"})
    saved = value(name, command=dict(title="Available", rule=rule))
    assert saved["count"] == original["common_units"]
    assert value(name, command=dict(ref=saved["ref"], sample_ref=ref)) == saved
    assert value("exploration.lists", limit=1)["next_offset"] == 1
    assert len(value("exploration.lists", ref=saved["ref"], limit=2)["members"]) == 2
    assert value("exploration.lists", ref=saved["ref"], view="added")["total"] == 0
    revised = value(name, command=dict(ref=saved["ref"], sample_ref=subset["sample_ref"]))
    assert revised["parent_ref"] == saved["ref"]
    assert revised["count"] == subset["common_units"]
    removed = value("exploration.lists", ref=revised["ref"], view="removed")
    assert removed["total"] == saved["count"] - revised["count"] > 0
    assert value("exploration.lists", ref=saved["ref"])["summary"] == saved


def test_member_lists_discovery_respects_read_only_authority():
    from grammosaic.assistant.workflows.runner import Decision
    from tests.fixtures.assistant.advice import driver

    for names in (["exploration.lists"], ["exploration.lists", "exploration.lists.save"]):
        agent = driver()
        agent.requirements.allowed_tools = []
        agent.requirements.discoverable_tools = names
        opened = agent.apply(Decision(step={"kind": "tools", "names": ["discover:member lists"]}))
        assert set(opened["opened_tools"]) == set(names)
        native = {fn["name"] for fn in agent.native_surface(hosted=True)[0]}
        assert {n for n in native if n.startswith("exploration__lists")} == {
            name.replace(".", "__") for name in names
        }
