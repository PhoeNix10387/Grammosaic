import pytest

from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.tool_feedback import compact


def receipt(tool, data):
    return {"result_ref": "result:test", "tool": tool, "data": data, "status": "ok"}


def test_fetch_preserves_all_passages_and_points_to_saved_text(monkeypatch):
    body = "scientific evidence. " * 250
    html = f"<h1>Document</h1><p>{body}</p><h2>Conclusion</h2><p>End.</p>"
    monkeypatch.setattr(public_text, "download", lambda url, **kw: (url, "text/html", html.encode()))
    data = public_text.acquire("https://example.org")
    assert [text.rstrip() for text in data["value"]["passages"]] == ["Document", body.strip(), "Conclusion", "End."]
    view = compact(receipt("web.fetch", data))["data"]["value"]
    assert "passages" not in view
    assert view["returned_text_ref"].endswith("/passages")


def test_short_page_displays_addressable_original_passages():
    from grammosaic.research.evidence_readings import resolve

    original = receipt("web.fetch", {"value": {
        "url": "https://example.org", "title": "Title", "passages": ["First.", "Second."],
    }})
    refs = {original["result_ref"]: original}
    shown = compact(original)["data"]["value"]["passages"]
    assert [p["text"] for p in shown] == ["First.", "Second."]
    for passage in shown:
        assert resolve(refs, passage["passage_ref"]) == passage["text"]


@pytest.mark.parametrize("url", ["http://127.0.0.1", "http://localhost", "https://user:password@example.org", "file:///etc/hosts"])
def test_fetch_rejects_nonpublic_inputs(url):
    with pytest.raises(ToolFailure):
        public_text.acquire(url)
