from types import SimpleNamespace

import httpx
import pytest

from grammosaic.assistant.tools.handlers import web
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.tool_feedback import compact


def receipt(tool, data):
    return {"result_ref": "result:test", "tool": tool, "data": data, "status": "ok"}


def test_search_sends_only_public_query_and_keeps_summary_on_demand(monkeypatch):
    def search(_, operation, payload):
        assert operation == "search" and payload == {"query": "lexical tone", "need_content": False}
        return {"results": [{"title": "Title", "url": "https://example.org", "snippet": "short", "summary": "long"}]}
    monkeypatch.setattr(web, "request", search)
    result = receipt("web.search", web.search(None, web.Search(query=" lexical tone ")))
    item = compact(result)["data"]["items"][0]
    assert "summary" not in item and item["snippet"] == "short"
    assert item["summary_ref"].endswith("/data/items/0/summary")
    assert result["data"]["items"][0]["summary"] == "long"


def test_fetch_preserves_all_passages_and_points_to_saved_text(monkeypatch):
    body = "# Document\n\n" + "scientific evidence. " * 250 + "\n\n## Conclusion\n\nEnd."
    monkeypatch.setattr(web, "request", lambda *_: {"title": "Title", "content": body})
    data = web.fetch(None, web.Fetch(url="https://example.org"))
    assert "".join(data["value"]["passages"]) == body
    view = compact(receipt("web.fetch", data))["data"]["value"]
    assert "text" not in view and view["headings"][1]["read"].endswith("/passages/2")
    assert view["returned_text_ref"].endswith("/passages")


def test_short_page_displays_addressable_original_passages():
    from grammosaic.app.evidence.references import resolve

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
        web.fetch(None, web.Fetch(url=url))


@pytest.mark.parametrize("status,code,hint", [(403,"service_unavailable","account"), (429,"service_unavailable","later"), (400,"invalid_input","rejected")])
def test_provider_failures_return_actionable_feedback(monkeypatch, status, code, hint):
    fake = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status)))
    monkeypatch.setattr(web.httpx, "Client", lambda **_: fake)
    with pytest.raises(ToolFailure) as exc:
        web.request(SimpleNamespace(deepseek_api_key=SimpleNamespace(get_secret_value=lambda: "test")), "search", {"query": "test"})
    assert exc.value.code == code and hint in exc.value.message


def test_title_only_fetch_is_not_presented_as_reading_the_article(monkeypatch):
    monkeypatch.setattr(web, "request", lambda *_: {"title": "Number of Cases", "content": "# Number of Cases"})
    data = web.fetch(None, web.Fetch(url="https://wals.info/chapter/49"))
    assert compact(receipt("web.fetch", data))["data"]["value"]["reading_scope"] == "title_only"


@pytest.mark.parametrize("status", [404, 410])
def test_missing_page_has_source_specific_feedback(monkeypatch, status):
    from grammosaic.assistant.tools.contracts import ToolError

    fake = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status)))
    monkeypatch.setattr(web.httpx, "Client", lambda **_: fake)
    config = SimpleNamespace(deepseek_api_key=SimpleNamespace(get_secret_value=lambda: "test"))
    with pytest.raises(ToolFailure) as exc:
        web.fetch(config, web.Fetch(url="https://example.org/missing"))
    error = ToolError(code=exc.value.code, message=exc.value.message)
    assert error.code == "page_unavailable"
    assert "其他来源" in error.user_message


def test_no_matches_and_empty_page_remain_distinct(monkeypatch):
    monkeypatch.setattr(web, "request", lambda *_: {"results": []})
    assert web.search(None, web.Search(query="missing")) == {"items": []}
    monkeypatch.setattr(web, "request", lambda *_: {"title": "", "content": ""})
    with pytest.raises(ToolFailure) as exc:
        web.fetch(None, web.Fetch(url="https://example.org"))
    assert exc.value.code == "not_found"


def test_rereading_search_fields_preserves_their_origin():
    from grammosaic.app.evidence.references import standalone_web_reading
    from grammosaic.assistant.workflows.evidence_directory import evidence_reading

    search = receipt("web.search", {"items": [
        {"title": "Bibliography", "url": "https://example.org/work",
         "snippet": "A short excerpt", "summary": "Additional wording in the retrieval service summary"}
    ]})
    whole = standalone_web_reading(search, "/data/items/0")
    assert whole["reading"]["text_origins"] == {
        "summary": "search_service_summary", "snippet": "search_result_excerpt"
    }
    location = search["result_ref"] + "#/data/items/0/summary"
    reread = {**receipt("evidence.result", {"value": whole["content"]["summary"]}),
              "result_ref": "result:second", "input": {"result_ref": location}}
    reading = evidence_reading(reread, {search["result_ref"]: search})
    assert reading["reading"]["text_origins"] == {"summary": "search_service_summary"}
    assert reading["reading"]["scope"] == "search_snippet"
    assert reading["original_ref"] == location
    assert reading["reading_kind"] == "web_discovery"
    for tool in ("literature.read", "literature.web"):
        via_reader = receipt(tool, {"value": whole})
        description = evidence_reading(via_reader, {via_reader["result_ref"]: via_reader})
        assert description["reading_kind"] == reading["reading_kind"]
        assert description["reading"]["text_origins"] == whole["reading"]["text_origins"]

    snippet = standalone_web_reading(search, "/data/items/0/snippet")
    assert snippet["reading"]["text_origins"] == {"snippet": "search_result_excerpt"}
    assert standalone_web_reading(search, "/data/items/0/title")["content"] == {}
    page = receipt("web.fetch", {"value": {"title": "Work", "url": "https://example.org/work",
                    "passages": ["Original published text."]}})
    direct = standalone_web_reading(page, "/data/value/passages/0")
    assert direct["reading"]["scope"] == "page_read"
    assert direct["content"]["passages"] == ["Original published text."]
