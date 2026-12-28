from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import register_reference
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.tools.worker_scope import allowed_worker_tools
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import ExplorationReference, RecordTarget
from tests.fixtures.assistant.source_receipts import keep, task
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


def test_member_reply_retains_exact_page_and_edition_after_reapplying_rule(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task(tools, ctx, store)
    card = tools.service.evidence.cards["wals:63A"]
    bag = call(tools, ctx, "workspace.bag.add", variables=[{
        k: card[k] for k in ("id", "sha256")
    }]).data["value"]
    query = {"variables": [bag["materials"][0]["id"]]}
    sample = call(tools, ctx, "exploration.read", query=query).data["value"]["descriptive"]
    ref = sample["sample_ref"]

    def saved(name, **args):
        result = call(tools, ctx, name, **args)
        keep(ctx, store, result.model_dump(mode="json"))
        return result

    version = saved("exploration.lists.save", command={
        "title": "可比语言", "rule": {"sample_ref": ref, "audit": {"base": "joint"}},
    })
    original = version.data["value"]
    page = saved("exploration.lists", ref=original["ref"], offset=1, limit=2)
    assert len(page.data["value"]["members"]) == 2 < original["count"]
    selection = ExplorationReference(
        common_sample_ref=ref, query=query, object_keys=sample["sample_sites"][0]["object_keys"],
    )
    frozen = freeze_reference(tools.service, ctx.owner, ctx.research_id, selection)
    attachment = register_reference(ctx, frozen)
    one = call(tools, ctx, "exploration.lists.save", command={
        "title": "仅一项", "source_ref": attachment["result_ref"],
    }).data["value"]
    subset = call(tools, ctx, "exploration.read", query={
        **query, "member_list_ref": one["ref"],
    }).data["value"]["descriptive"]
    newer = saved("exploration.lists.save", command={
        "ref": original["ref"], "sample_ref": subset["sample_ref"],
    }).data["value"]
    assert newer["parent_ref"] == original["ref"]
    assert newer["count"] == subset["common_units"] < original["count"]
    removed = saved("exploration.lists", ref=newer["ref"], view="removed", limit=1)
    added = saved("exploration.lists", ref=newer["ref"], view="added")
    directory = saved("exploration.lists", limit=1)
    agent = ResearchAgent(tools, ctx)
    first, second, summary, index, empty = [
        agent.handles.references[item.result_ref]
        for item in (page, removed, version, directory, added)
    ]
    item = first + "#/data/value/members/1"
    bad = first + "#/data/value/members/2"
    result = agent.apply(Decision(step={
        "kind": "answer",
        "text": f"[原名单]({first}) [其中一项]({item}) [移除]({second}) "
                f"[原版摘要]({summary}) [目录]({index}) [未读]({bad}) [新增]({empty})",
    }))
    assert store.write(ctx.task_id, ctx.task_generation, "result", result, status="succeeded")
    agent.handles.locations.clear()
    scope = ctx.owner, ctx.research_id
    links = store.get(*scope, ctx.task_id, include_products=True)["reply_links"]
    assert set(links) == {first, second, summary, index, item, empty}

    def open_link(alias):
        target = RecordTarget.model_validate(links[alias]["location"])
        return read_trace(tools.service, *scope, target)

    first_page = open_link(first)
    assert first_page.original["value"] == page.data["value"]
    assert "第 1 版" in first_page.title and "2–3" in first_page.title
    member = open_link(item)
    assert "第 3 项" in member.title
    assert member.original["value"] == page.data["value"]["members"][1]
    edition = open_link(summary)
    assert edition.original["value"] == original and "摘要" in edition.title
    assert open_link(index).original["value"] == directory.data["value"]
    unchanged = open_link(empty)
    assert "新增共 0 项" in unchanged.title and unchanged.original["value"]["added"] == []
    changes = open_link(second)
    assert "第 2 版" in changes.title and "移除" in changes.title
    assert changes.original["value"] == removed.data["value"]
