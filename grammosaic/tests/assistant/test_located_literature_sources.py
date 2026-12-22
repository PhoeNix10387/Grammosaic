"""Classified original reads retain their metadata when saved as task sources."""

from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.store import StartTask, TaskOut, TaskResult, TaskStore
from tests.fixtures.assistant.tools import begin
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


@pytest.mark.parametrize(
    "classification",
    [
        {"categories": ["linguistic-concepts"], "priority": "P1", "reason": "Core definition"},
        {},
    ],
)
@pytest.mark.parametrize("nested_hit", [True, False])
@pytest.mark.parametrize("html_book", [True, False])
def test_classified_original_read_survives_durable_task_source(
    tools, monkeypatch, classification, nested_hit, html_book
):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=str(uuid4()),
            expected_version=ctx.research["version"],
            question="Read the synthetic original definition.",
        ),
    )
    hit = {"id": "chunk:definition", "page": 3, "text": "Synthetic original definition."}
    source = {
        "work_id": "work:definition",
        "document_id": "doc:definition",
        "file_sha256": "a" * 64,
        "pdf_path": "/private/source.pdf",
        "title": "Synthetic source",
        "authors": ["Synthetic author"],
        "year": 2026,
        "doi": None,
        "classification": classification,
    }
    metadata = {
        "source_format": "html" if html_book else "pdf",
        "location_kind": "chapter" if html_book else "page",
    }
    if html_book:
        metadata["chapter"] = {"id": "34", "title": "Occurrence of Nominal Plurality"}
    source.update(metadata)
    reading = {"source": source, "content": {"hit": hit} if nested_hit else hit}
    original = deepcopy(reading)
    library = SimpleNamespace(read=lambda **arguments: deepcopy(reading))
    monkeypatch.setattr(tools, "library", lambda: library)
    monkeypatch.setattr(tools, "check_source", lambda name, arguments=None: None)

    result = tools.call(
        ctx, "literature.read", {"document_id": source["document_id"], "identity": hit["id"]}
    )
    assert result.status == "ok", result.error
    assert "pdf_path" not in result.data["value"]["source"]
    assert result.data["value"]["source"]["classification"] == classification
    assert store.write(
        task["id"],
        task["generation"],
        "tool_completed",
        {"tool": "literature.read", "status": "ok", "result_ref": result.result_ref},
        artifact=result.model_dump(),
    )

    saved = TaskOut.model_validate(store.get(ctx.owner, ctx.research_id, task["id"]))
    reference = saved.partial_sources[0].model_dump()
    assert reference == {
        "result_ref": result.result_ref,
        "release": result.resource_versions["literature"],
        **{key: value for key, value in source.items() if key not in {"pdf_path", *metadata}},
        "identity": hit["id"],
        "page": None if html_book else hit["page"],
        "chapter": metadata.get("chapter"),
        "section": None,
    }
    assert TaskResult(sources=[reference]).model_dump()["sources"] == [reference]
    assert reading == original
    assert all(result.data["value"]["source"][key] == val for key, val in metadata.items())

    # Saved reads retain the original release and complete metadata. They must
    # persist successfully even when the current library cannot be opened.
    def unavailable():
        raise AssertionError("A saved source must not reopen the current library")

    monkeypatch.setattr(tools, "library", unavailable)
    monkeypatch.setattr(tools, "resource_versions", lambda: {"literature": "different-release"})
    next_ctx = tools.begin(ctx.owner, ctx.research_id)
    reread = tools.call(next_ctx, "literature.read", {"source_ref": result.result_ref})
    assert reread.status == "ok", reread.error
    assert reread.resource_versions == {}
    assert reread.data == result.data
    assert store.write(
        task["id"],
        task["generation"],
        "tool_completed",
        {"tool": "literature.read", "status": "ok", "result_ref": reread.result_ref},
        artifact=reread.model_dump(),
    )
    saved_again = TaskOut.model_validate(store.get(ctx.owner, ctx.research_id, task["id"]))
    assert saved_again.partial_sources[-1].release == reference["release"]
