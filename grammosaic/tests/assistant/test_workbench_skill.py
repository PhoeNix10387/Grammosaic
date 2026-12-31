"""Interface instructions load only as an explicit skill part, without execution tools."""

from uuid import uuid4

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.autoresearch import permitted
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.research.workbench.state import CreateResearch
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.mark.parametrize("part", ["operations", "history"])
def test_workbench_part_is_verified_discoverable_and_loaded_on_demand(tools, part):
    registry = SkillRegistry()
    catalogue = registry.catalogue()
    workbench = next(item for item in catalogue if item["id"] == "workbench")
    assert {"operations", "visualization", "chart-format"} <= set(workbench["parts"])
    assert registry.loaded == []
    entry = registry.load("workbench")
    guide = registry.load("workbench", part)
    assert guide["sha256"] == entry["sha256"]
    assert guide["content"] and guide["content"] != entry["content"]
    assert "tools" not in guide


@pytest.mark.parametrize("part", ["operations", "history"])
def test_workbench_knowledge_does_not_open_tools_and_tool_discovery_is_independent(tools, part):
    study = tools.service.command("alice", "create", CreateResearch(operation_id=str(uuid4())))
    ctx = tools.begin("alice", study["id"])
    agent = ResearchAgent(
        tools,
        ctx,
        TaskRequirements(discoverable_tools=sorted(permitted(tools.tools, None)), allowed_tools=[]),
    )
    assert agent.requirements.allowed_tools == []
    loaded = agent.activate("workbench", part)
    assert loaded["available_tools"] == []
    functions, _, _ = agent.native_surface()
    assert "workspace__read" not in {item["name"] for item in functions}
    agent.open_tools(["workspace.read"])
    functions, _, _ = agent.native_surface()
    native_names = {item["name"] for item in functions}
    assert "workspace__read" in native_names
    assert "analysis__start" not in native_names
    assert "workspace__plan__start" not in native_names
    assert "workspace__report__progress" not in native_names
    assert agent.active_skills[0]["part"] == part


def test_workbench_directions_distinguish_graph_and_record_search():
    directions = SkillRegistry().load("workbench", "operations")["content"]
    assert all(
        label in directions
        for label in ("研究图", "成果目录", "加工草稿", "研究记录", "返回研究记录")
    )
    assert "研究历程" not in directions and "已有工作" not in directions


def test_workbench_directions_locate_resources_and_distinguish_material_actions():
    directions = SkillRegistry().load("workbench", "operations")["content"]
    for labels in (
        (
            "先进入工作台", "查找与导入", "查找变量", "上传文件", "附文件",
            "已收藏文献", "浏览文献目录", "研究笔记", "全部材料",
        ),
        ("加入研究", "不再固定", "固定所选", "不考虑这份范围材料", "不考虑整个测量", "解除排除"),
        ("问题材料", "整理用途", "关联材料", "采用", "备选", "候选", "一起探索"),
    ):
        for label in labels:
            assert label in directions
    assert "打开材料架" not in directions and "寻找与添加变量" not in directions
