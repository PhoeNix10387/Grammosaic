from types import SimpleNamespace

from grammosaic.assistant.tasks.source_history import project_access


def trace(kind, id, **data):
    return SimpleNamespace(
        id=id,
        task_id="task",
        generation=1,
        payload={"kind": kind, "data": {"tool": "web.fetch", **data}},
    )


def test_access_failure_preserves_ambiguous_original_events_and_recovers_after_overlap():
    failed = {"status": "error", "error": {"code": "page_unavailable"}}
    events = [
        trace("tool_started", 1, arguments={"url": "https://a.example"}),
        trace("tool_started", 2, arguments={"url": "https://b.example"}),
        trace("tool_completed", 3, **failed),
        trace("tool_completed", 4, **failed),
        trace("tool_started", 5, arguments={"url": "https://c.example"}),
        trace("tool_completed", 6, **failed),
    ]
    view, summarized = project_access(None, events)
    assert summarized == {6}
    assert [entry["url"] for entry in view["web_pages"]] == ["https://c.example"]
    assert "reads" not in view["web_pages"][0]
