"""The handbook and on-demand skills must expose the same published methods."""

import json
from importlib.resources import files
from pathlib import Path

from markdown_it import MarkdownIt
from research_methods.method_references import reference_by_url

from grammosaic.assistant.skills.registry import SkillRegistry


def test_curated_sources_are_readable_in_the_handbook_and_available_to_the_assistant():
    project = Path(__file__).resolve().parents[3]
    catalogue = json.loads(files("research_methods").joinpath("method_references.json").read_text())
    chapters = [
        path.read_text()
        for directory in (
            project / "research-methods/docs",
            project / "grammosaic/docs/implementation/data-modeling",
        )
        for path in directory.glob("*.md")
    ]
    registry = SkillRegistry()
    supplied = {
        source["url"]
        for skill in registry.catalogue()
        for part in skill["parts"]
        for source in registry.load(skill["id"], part)["method_references"]
    }
    assert len(supplied) == len(catalogue)
    for key, source in catalogue.items():
        url = source["url"]
        assert url in supplied and any(f"]({url})" in chapter for chapter in chapters), key
        assert reference_by_url(url) == source
        assert source["supports"] and source["citation"]

    parser = MarkdownIt("commonmark").enable("table")
    for chapter in (project / "research-methods/docs").glob("*.md"):
        # Later sections may cite the data release used for a replication.
        blocks = parser.parse(chapter.read_text())
        in_methods = False
        for i, block in enumerate(blocks):
            if block.type == "heading_open" and block.tag in {"h1", "h2"}:
                in_methods = block.tag == "h2" and blocks[i + 1].content == "Method references"
            if not in_methods:
                continue
            for inline in block.children or []:
                if inline.type == "link_open":
                    url = inline.attrGet("href")
                    if url.startswith(("http://", "https://")):
                        assert url in supplied, (chapter.name, url)
