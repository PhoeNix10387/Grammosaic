"""Existing knowledge stays readable without a mandatory literature phase."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tasks.memory import directory
from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.assistant.tools.contracts import ReadInput
from grammosaic.assistant.tools.handlers.literature import LiteratureTools
from grammosaic.assistant.workflows.literature_feedback import source_directory_view
from grammosaic.assistant.workflows.research_guidance import research_instructions
from grammosaic.assistant.workflows.tool_feedback import evidence_reading
from grammosaic.research.reading import research_overview
from tests.fixtures.assistant.native import current_frame


@pytest.mark.parametrize("scope", ["search_snippet", "page_read", "citation_only"])
def test_web_source_directory_keeps_scope_and_supplies_saved_read(scope):
    source = {
        "work_id": "web:example",
        "title": "Original source",
        "origin": "web",
        "source_ref": "web-result:original",
        "reading_scope": scope,
        "url": "https://example.org/source",
        "readable": False,
        "document_id": None,
    }
    research = {"literature": [source]}
    before = deepcopy(research)
    directory = research_overview(None, "owner", "research", research)["literature"][0]
    assert research == before
    assert directory["reading_scope"] == scope
    assert directory["read"] == {
        "tool": "literature.read",
        "arguments": {"source_ref": source["source_ref"]},
    }
    assert directory["body_read"] is False
    assert "Bibliography only" not in directory["reading_note"]


def test_knowledge_guidance_remains_discoverable_without_preloading_or_overriding_request():
    registry = SkillRegistry()
    frame = {
        "current_request": {
            "source": "actual_user_message",
            "text": "不要再查文献，按已经确认的测量继续解释现有结果。",
        },
        "research_state": {"question": "Original research question", "literature": []},
        "research_memory": {
            "entries": [
                {
                    "id": "expert-correction",
                    "summary": "Keep possession contrasts distinct",
                    "basis": "researcher_decision",
                    "evidence_refs": ["saved-expert-input"],
                }
            ]
        },
    }
    before = deepcopy(frame)
    prompt = SessionPrompt(frame, [], registry)
    messages = prompt.messages(research_instructions(), [], [])
    supplied = current_frame(messages)
    assert frame == before
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"] == before["current_request"]["text"]
    assert supplied["research_state"] == before["research_state"]
    assert supplied["research_memory"] == before["research_memory"]
    assert supplied["active_skills"] == []
    assert "skills" not in supplied  # Discovery lives on the native skill functions.
    literature = registry.load("literature")
    prompt.messages(research_instructions(), [literature], [])
    updated = prompt.messages(research_instructions(), [literature], [])
    assert len(current_frame(updated)["active_skills"]) == 1
    serialized = json.dumps(literature["content"], ensure_ascii=False)
    assert sum(serialized in str(item.get("content", "")) for item in updated) == 1


@pytest.mark.parametrize("native_chapter", [False, True], ids=["pdf", "native-chapter"])
def test_saved_source_directory_has_identity_and_location_without_copying_text(native_chapter):
    chapter = {"id": "2", "title": "Methods", "authors": "Chapter author"}
    path = ["Source title", "Methods", "Scope"]
    source = {
        "work_id": "book",
        "document_id": "document",
        "title": "Source title",
        "authors": ["Author"],
        "year": 2020,
        "file_sha256": "original-hash",
        "source_path": "/private/local/file",
        "classification": {"reason": "Long curation"},
        "location_kind": "chapter" if native_chapter else "page",
        **({"chapter": chapter} if native_chapter else {}),
    }
    # In a library chunk, section identifies the heading block. Its title is in the path.
    hit = {
        "id": "chunk:1",
        "section": "p3:b1",
        "section_path": path,
        "source_text": "Source prose",
        **({"chapter": chapter} if native_chapter else {"pages": [3]}),
    }
    content = {"hit": hit, "adjacent_blocks": [{"source_text": "Adjacent prose"}]}
    library = SimpleNamespace(read=lambda **kwargs: {"source": source, "content": content})
    tools = LiteratureTools()
    tools.library = lambda: library
    tools.resource_versions = lambda: {"literature": "edition"}
    request = ReadInput(document_id=source["document_id"], identity=hit["id"])
    original = {
        "tool": "literature.read",
        "status": "ok",
        "result_ref": "result:original",
        "data": tools.read(None, request),
    }
    before = deepcopy(original)
    view = evidence_reading(original, {original["result_ref"]: original})
    assert view["source"]["title"] == "Source title"
    assert view["reading"] == original["data"]["value"]["reading"]
    assert view["reading"] == {
        "scope": "located_source_text",
        "location": {
            "id": "chunk:1",
            "section_path": path,
            **({"chapter": chapter, "section": "Scope"} if native_chapter else {"pages": [3]}),
        },
    }
    assert view["read"] == {
        "tool": "evidence.result",
        "arguments": {"result_ref": "result:original"},
    }
    (section,) = source_directory_view([{**view, "result_ref": original["result_ref"]}])
    assert section["reading"]["section_path"] == path
    wrapper = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "result:wrapper",
        "input": {"result_ref": "result:original#/data/value/content/hit"},
        "data": {"value": original["data"]["value"]["content"]["hit"]},
    }
    wrapped = evidence_reading(wrapper, {original["result_ref"]: original})
    assert wrapped["source"] == view["source"]
    assert wrapped["reading"] == view["reading"]
    assert wrapped["read"]["arguments"]["result_ref"] == wrapper["input"]["result_ref"]
    for entry in (view, section, wrapped):
        assert "Source prose" not in str(entry) and "Adjacent prose" not in str(entry)
        assert "private" not in str(entry) and "curation" not in str(entry)
    assert original == before


def test_knowledge_memory_delta_keeps_sources_and_retires_old_interpretation():
    old = {
        "id": "knowledge:1",
        "record_type": "finding",
        "basis": "source",
        "summary": "Original scoped reading",
        "qualification": "Excerpt only",
        "evidence_refs": ["result:reading"],
        "status": "active",
    }
    prompt = SessionPrompt({"research_memory": {"entries": directory([old])}}, [], SkillRegistry())
    first = prompt.messages(research_instructions(), [], [])
    assert current_frame(first)["research_memory"]["entries"][0]["evidence_refs"] == [
        "result:reading"
    ]
    revised = {
        **old,
        "id": "knowledge:2",
        "summary": "Expert correction narrows applicability",
        "supersedes": old["id"],
        "related_record_ids": ["expert-guidance"],
        "qualification": "Applies only to the stated construction",
    }
    withdrawn = {**old, "status": "superseded", "superseded_by": revised["id"]}
    prompt.frame["research_memory"] = {"entries": directory([withdrawn, revised])}
    messages = prompt.messages(research_instructions(), [], [])
    entries = current_frame(messages)["research_memory"]["entries"]
    assert "summary" not in entries[0]
    assert entries[0]["reading_role"] == "history"
    assert entries[1]["evidence_refs"] == ["result:reading"]
    assert entries[1]["qualification"] == revised["qualification"]
    assert prompt.messages(research_instructions(), [], []) == messages


def test_current_capabilities_replace_old_discovery_without_altering_observations():
    registry = SkillRegistry()
    frame = {
        "tools": [{"name": "variables.read", "description": "Original discovery guidance"}],
        "research_state": {"question": "Original scope"},
    }
    prompt = SessionPrompt(frame, [], registry)
    prompt.messages(research_instructions(), [], [])
    native = [
        {"type": "function_call", "name": "variables__read", "call_id": "read", "arguments": "{}"},
        {
            "type": "function_call_output",
            "call_id": "read",
            "output": '{"status":"error","error":"Retain scientific failure"}',
        },
    ]
    prompt.extend(deepcopy(native))
    frame["tools"] = [{"name": "variables.read"}]
    frame["research_state"]["question"] = "Expert corrected scope"
    skill = registry.load("literature")
    messages = prompt.messages(research_instructions(), [skill], [])
    supplied = current_frame(messages)
    assert supplied["tools"] == frame["tools"]
    assert supplied["active_skills"][0]["content"] == skill["content"]
    assert supplied["research_state"]["question"] == "Expert corrected scope"
    assert "Original discovery guidance" not in str(supplied["tools"])
    assert "Original discovery guidance" in str(messages)
    assert "Original scope" in str(messages)
    assert "Expert corrected scope" in str(messages)
    assert [item for item in messages if item.get("type")] == native
    serialized = json.dumps(skill["content"], ensure_ascii=False)
    assert sum(serialized in item.get("content", "") for item in messages) == 1
