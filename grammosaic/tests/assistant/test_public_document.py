import pytest

from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.tool_feedback import compact


def receipt(tool, data):
    return {"result_ref": "result:test", "tool": tool, "data": data, "status": "ok"}


def test_fetch_preserves_all_passages_and_points_to_saved_text(monkeypatch):
    body = "scientific evidence. " * 250
    html = f"<h1>Document</h1><p>{body}</p><h2>Conclusion</h2><p>End.</p>"
    monkeypatch.setattr(
        public_text, "download", lambda url, **kw: (url, "text/html", html.encode())
    )
    data = public_text.acquire("https://example.org")
    assert [text.rstrip() for text in data["value"]["passages"]] == [
        "Document",
        body.strip(),
        "Conclusion",
        "End.",
    ]
    view = compact(receipt("web.fetch", data))["data"]["value"]
    assert "passages" not in view
    assert view["returned_text_ref"].endswith("/passages")


def test_short_page_displays_addressable_original_passages():
    from grammosaic.research.evidence_readings import resolve

    original = receipt(
        "web.fetch",
        {
            "value": {
                "url": "https://example.org",
                "title": "Title",
                "passages": ["First.", "Second."],
            }
        },
    )
    refs = {original["result_ref"]: original}
    shown = compact(original)["data"]["value"]["passages"]
    assert [p["text"] for p in shown] == ["First.", "Second."]
    for passage in shown:
        assert resolve(refs, passage["passage_ref"]) == passage["text"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://localhost",
        "https://user:password@example.org",
        "file:///etc/hosts",
    ],
)
def test_fetch_rejects_nonpublic_inputs(url):
    with pytest.raises(ToolFailure):
        public_text.acquire(url)


@pytest.mark.parametrize("repeat", [1, 1100])
def test_reread_preserves_web_scope_and_exact_source_without_repeating_locations(
    monkeypatch, repeat
):
    from grammosaic.research import evidence_readings as readings
    from grammosaic.research.passages import source_units

    body = "<h2>摘要</h2><p>摘要内容</p><h2>材料</h2><p>" + "具体材料" * repeat + "</p>"
    monkeypatch.setattr(
        public_text, "download", lambda url, **kw: (url, "text/html", body.encode())
    )
    page = receipt("web.fetch", public_text.acquire("https://example.org"))
    root = page["result_ref"]
    reading = readings.public_document_reading(page, "")
    alias = {
        **receipt("literature.read", {"value": reading}),
        "input": {"source_ref": root},
        "object_ref": root,
        "result_ref": "alias",
        "research_id": "study",
    }
    lookup = {root: page, "alias": alias}.get
    monkeypatch.setattr(readings, "read_saved_evidence", lambda *args: lookup(args[-1]))
    stored = readings.storable_selection(alias, {root: page})
    assert "locations" not in str(stored["data"])
    restored = readings.restore_saved_selection(None, None, "study", stored)
    assert "locations" not in str(compact(restored)["data"])
    assert "locations" not in str(compact(restored, result_lookup=lookup)["data"])
    for path in ("", "#/data", "#/data/value", "#/data/value/content"):
        target = "alias" + path
        wrapper = {
            **receipt("evidence.result", {"value": readings.resolve({"alias": restored}, target)}),
            "object_ref": target,
        }
        assert "locations" not in str(compact(wrapper, result_lookup=lookup)["data"])
    assert [u.location for u in source_units(restored)] == [u.location for u in source_units(page)]
    for index, scope in enumerate(("title_only", "abstract_only", "title_only", "page_read")):
        for span in ("", "/@0:1"):
            pointer = f"/data/value/content/passages/{index}{span}"
            original = pointer.replace("/content", "")
            expected = readings.public_document_reading(page, original)["reading"]
            observed = readings.selected_source_observation(restored, pointer)
            assert observed["scope"] == expected["scope"] == scope
            assert observed["location"] == expected["location"]
            assert readings.citation_location(restored, lookup, "alias#" + pointer) == (
                page,
                root + "#" + original,
            )
            source, selected = readings.saved_literature_context(
                None, None, "study", "alias#" + pointer
            )
            assert source == page and selected.value["reading"] == expected
            assert selected.object_ref == root + "#" + original


def test_reread_span_on_selected_passage_is_relative_and_cannot_widen():
    from grammosaic.research.evidence_readings import (
        citation_location,
        public_document_reading,
        selected_source_observation,
    )

    page = receipt(
        "web.fetch",
        {
            "value": {
                "url": "https://example.org",
                "title": "Title",
                "passages": ["First.", "Second."],
            }
        },
    )
    origin = page["result_ref"] + "#/data/value/passages/1/@1:5"
    reading = public_document_reading(page, origin.partition("#")[2])
    alias = {
        **receipt("literature.read", {"value": reading}),
        "input": {"source_ref": origin},
        "object_ref": origin,
        "result_ref": "alias",
    }
    lookup = {page["result_ref"]: page}.get
    path = "alias#/data/value/content/passages/"
    assert citation_location(alias, lookup, path + "0/@1:3") == (
        page,
        page["result_ref"] + "#/data/value/passages/1/@2:4",
    )
    location = selected_source_observation(alias, path.partition("#")[2] + "0/@1:3")["location"]
    assert (location["passage_index"], location["line_start"]) == (1, 2)
    assert (location["character_start"], location["character_end"]) == (2, 4)
    for choice in ("0/@0:5", "1"):
        with pytest.raises(ValueError):
            citation_location(alias, lookup, path + choice)
