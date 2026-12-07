"""One execution reads a verified skill package once; new tasks see new resources."""

import json
import shutil
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from grammosaic.assistant.skills.registry import ROOT, SkillRegistry, package_hash
from grammosaic.assistant.workflows.runner import ResearchAgent


def test_entry_and_guide_share_verified_bytes_but_new_task_checks_current_package(
    tmp_path, monkeypatch
):
    root = tmp_path / "skills"
    shutil.copytree(ROOT, root)
    manifest = json.loads((root / "registry.json").read_text())
    tools = {}
    registry = SkillRegistry(root=root)
    reads = Counter()
    original = Path.read_text

    def read(path, *args, **kwargs):
        reads[path] += 1
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    entry = registry.load("analysis", "entry")
    guide = registry.load("analysis", "binary-results")
    files = next(skill["files"] for skill in manifest["skills"] if skill["id"] == "analysis")
    assert all(reads[root / "analysis" / name] == 1 for name in files)
    assert entry["sha256"] == guide["sha256"]
    assert entry["part"] == "entry" and guide["part"] == "binary-results"
    assert guide["content"] == original(root / "analysis" / "binary-results.md")
    assert entry["content"] == original(root / "analysis" / "SKILL.md")
    assert guide["content"] != entry["content"]
    driver = ResearchAgent(
        SimpleNamespace(tools=tools), SimpleNamespace(results={}, references=[]), skills=registry
    )
    assert driver.skills is registry

    (root / "analysis" / "binary-results.md").write_text("Altered guide")
    assert registry.load("analysis", "binary-results")["content"] == guide["content"]
    with pytest.raises(ValueError, match="content changed"):
        SkillRegistry(root=root).load("analysis", "entry")


def test_unverified_package_is_not_retained(tmp_path):
    root = tmp_path / "skills"
    shutil.copytree(ROOT, root)
    registry = SkillRegistry(root=root)
    path = root / "analysis" / "binary-results.md"
    original = path.read_text()
    path.write_text("Altered guide")
    with pytest.raises(ValueError, match="content changed"):
        registry.load("analysis", "entry")
    path.write_text(original)
    assert registry.load("analysis", "binary-results")["content"] == original


def test_new_execution_uses_updated_verified_skill_without_changing_old_execution(tmp_path):
    root = tmp_path / "skills"
    shutil.copytree(ROOT, root)
    previous = SkillRegistry(root=root)
    original = previous.load("analysis", "computation")
    updated_content = original["content"] + "\nUpdated current execution guidance.\n"
    (root / "analysis" / "computation.md").write_text(updated_content)
    manifest_path = root / "registry.json"
    manifest = json.loads(manifest_path.read_text())
    item = next(item for item in manifest["skills"] if item["id"] == "analysis")
    item["sha256"] = package_hash(
        {name: (root / "analysis" / name).read_text() for name in item["files"]}
    )
    manifest_path.write_text(json.dumps(manifest))

    current = SkillRegistry(root=root)
    loaded = current.load("analysis", "computation")
    assert loaded["content"] == updated_content
    assert loaded["sha256"] != original["sha256"]
    assert previous.load("analysis", "computation") == original
    assert previous.loaded[0] == {key: original[key] for key in ("id", "version", "sha256", "part")}


def test_processing_instructions_are_verified_discoverable_materials_parts():
    registry = SkillRegistry()
    entry = registry.load("materials")
    guide = registry.load("materials", "transforms")
    item = next(item for item in registry.manifest["skills"] if item["id"] == "materials")
    assert guide["content"] == (ROOT / "materials" / item["parts"]["transforms"]).read_text()
    assert guide["sha256"] == entry["sha256"]
    assert "tools" not in entry
    assert "part_tools" not in item


def test_scientific_review_is_discoverable_and_loaded_as_a_separate_verified_part():
    registry = SkillRegistry()
    catalogue = next(item for item in registry.catalogue() if item["id"] == "analysis")
    assert "review" in catalogue["parts"]
    assert catalogue["part_summaries"]["review"]

    research = registry.load("research")
    entry = registry.load("analysis")
    review = registry.load("analysis", "review")
    assert all("analysis/review" in item["content"] for item in (research, entry))
    assert review["content"] == (ROOT / "analysis" / "review.md").read_text()
    assert review["sha256"] == entry["sha256"] == catalogue["sha256"]
    assert review["content"] not in entry["content"]
