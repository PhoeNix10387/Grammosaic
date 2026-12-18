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


def test_attempts_bind_out_of_order_rejections_to_the_right_sources():
    failed = {"status": "error", "error": {"code": "page_unavailable"}}
    events = [
        trace("tool_started", 1, web_attempt="a", arguments={"url": "https://a.example"}),
        trace("tool_started", 2, web_attempt="b", arguments={"url": "https://b.example"}),
        trace("tool_completed", 3, web_attempt="b", web_failure="http_404", **failed),
        trace("tool_completed", 4, web_attempt="a", web_failure="content_type", **failed),
    ]
    view, summarized = project_access(None, events)
    assert summarized == {3, 4}
    assert {p["url"]: p["failed_attempts"] for p in view["web_pages"]} == {
        "https://a.example": {"content_type": 1}, "https://b.example": {"http_404": 1},
    }
