"""Document boundaries and real evidence/tool entry points, without live network calls."""

import json
import socket

import httpx
import pytest

from grammosaic.assistant.tools.contracts import PassageLookup
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.handlers.code import CodeExecute
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.workflows.tool_feedback import compact, review_feedback
from grammosaic.research import code
from grammosaic.research.evidence_readings import public_document_reading, resolve
from grammosaic.research.passages import locate
from tests.fixtures.assistant.tools import begin, call, tools  # noqa: F401

URL = "https://example.org/doc"
ROOT = "result:doc"
NOTICE = (
    "A required part of this site did not load. Check your browser extension "
    "or try using a different browser."
)


def saved(**kwargs):
    return {
        "tool": "web.fetch",
        "result_ref": ROOT,
        "status": "ok",
        "data": {"value": {"title": "Title", "url": URL, **kwargs}},
    }


def find(artifact, **kwargs):
    return locate(artifact, PassageLookup(result_ref=ROOT, include_text=True, **kwargs))


def test_phrase_across_lines_preserves_offsets_and_disjoint_hits():
    body = "intro\n1.2 Section\nStraße   \n  TEST\nend\nStraße TEST\n" + "例子" * 2000
    doc = saved(passages=[body])
    first = find(doc, text="STRASSE test", limit=1)
    assert first["next_offset"] == 1
    assert first["matching_ranges"] == 2
    (ref,) = first["matched_passages"]
    assert resolve({ROOT: doc}, ref) == first["original_text"][ref] == "Straße   \n  TEST\n"
    expanded = find(doc, text="STRASSE test", before=1, after=1, offset=1)
    assert expanded["next_offset"] is None
    assert expanded["locations"][0]["hit_lines"] == [6]
    assert "end\nStraße TEST\n" in next(iter(expanded["original_text"].values()))
    assert "".join(find(doc, section="1.2 Section")["original_text"].values()) == body[6:]
    for invalid in [
        ref + "/@0:1",
        ROOT + "#/data/value/title/@0:1",
        ROOT + "#/data/value/passages/0/@1:99999",
    ]:
        with pytest.raises(ValueError):
            resolve({ROOT: doc}, invalid)


def test_ocr_spacing_is_opt_in_and_preserves_exact_ranges_and_block_boundaries():
    words = "E 1 0 7\nStra ß e  sa\n  ğ\nother\n"
    doc = saved(passages=[words, "E 10", "7", "E 1 0 7"])
    assert find(doc, text="E107")["matching_ranges"] == 0
    assert find(doc, text="STRASSE sag", ignore_spacing=True)["matching_ranges"] == 0
    proof = find(doc, text="STRASSE sağ", ignore_spacing=True)
    ref, = proof["matched_passages"]
    assert resolve({ROOT: doc}, ref) == proof["original_text"][ref] == "Stra ß e  sa\n  ğ\n"
    assert "word boundaries" in proof["matching"]
    first = find(doc, text="E 107", ignore_spacing=True, limit=1)
    assert first["matching_ranges"] == 2 and first["next_offset"] == 1
    assert list(first["original_text"].values()) == ["E 1 0 7\n"]
    assert locate(doc, PassageLookup(result_ref=ref, text="E107", ignore_spacing=True),
                  within=ref.partition("#")[2])["matching_ranges"] == 0


def test_no_paragraphs_and_no_spaces_can_be_read_without_loss():
    text = "词" * 8000 + "关键例子" + "语" * 8000
    doc = saved(passages=[text])
    hit = find(doc, text="关键例子")
    (fragment,) = hit["original_text"].values()
    assert "关键例子" in fragment and len(fragment) <= 1200
    read = find(doc, start_line=1, limit=2)
    pieces = []
    while True:
        pieces.extend(read["original_text"].values())
        if read["next_offset"] is None:
            break
        read = find(doc, start_line=1, limit=2, offset=read["next_offset"])
    assert "".join(pieces) == text


def test_disconnected_search_hits_do_not_supply_context():
    page = {
        "file": {"purpose": "literature"},
        "view": "search",
        "items": [
            {"page": 3, "passage_id": "p3", "text": "Here\noriginal"},
            {"page": 111, "passage_id": "p111", "text": "Unrelated"},
        ],
    }
    doc = {"tool": "research.files", "result_ref": ROOT, "data": {"value": page}}
    found = find(doc, text="original", after=2)
    assert list(found["original_text"].values()) == ["original"]
    assert found["locations"][0]["page"] == 3


def test_native_public_html_cache_scope_batch_and_script(tools, monkeypatch):  # noqa: F811
    requested = []

    def download(url, **kwargs):
        requested.append(url)
        body = "<h1>音系</h1><div>" + "没有空行。" * 2000 + "关键例子</div>"
        body += "<script>ignored()</script>"
        body += "<table><caption>表 2</caption><tr><td>a</td><td>5</td></tr></table>"
        return url, "text/html", body.encode()

    monkeypatch.setattr(public_text, "download", download)
    config = tools.config.model_copy(update={"web_provider": "codex"})
    host = ResearchTools(tools.service, config)
    offline = ResearchTools(tools.service, config, allow_web=False)
    try:
        assert "web.search" not in host.tools and "web.fetch" not in offline.tools
        ctx = begin(host)
        page = call(host, ctx, "web.fetch", url=URL)
        root = page.result_ref
        assert call(host, ctx, "web.fetch", url=URL).result_ref == root
        assert requested == [URL]
        assert offline.saved_read(ctx, "web.fetch", {"url": URL}) is None
        artifact = ctx.results[root]
        assert "ignored()" not in str(artifact)
        for view in [compact(artifact), review_feedback(artifact)]:
            assert "关键例子" not in str(view)
            assert view["data"]["value"]["locate_text"]["result_ref"] == root
        for scope in ["", "#/data", "#/data/value"]:
            res = call(host, ctx, "evidence.result", result_ref=root + scope)
            view = compact(res.model_dump(mode="json"), result_lookup=ctx.results.get)
            assert "关键例子" not in json.dumps(view, ensure_ascii=False)
        table = call(
            host, ctx, "evidence.find_passages", result_ref=root, table="表 2", include_text=True
        ).data["value"]
        assert list(table["original_text"].values()) == ["表 2\na\t5\n"]
        hit = call(
            host, ctx, "evidence.find_passages", result_ref=root, text="关键例子", include_text=True
        ).data["value"]
        (ref,) = hit["matched_passages"]
        text = hit["original_text"][ref]
        assert call(host, ctx, "evidence.result", result_ref=ref).data["value"] == text
        assert hit["locations"][0]["section"] == "音系"
        full_ref = compact(artifact)["data"]["value"]["returned_text_ref"]
        full = call(host, ctx, "evidence.result", result_ref=full_ref)
        assert (
            compact(full.model_dump(mode="json"), result_lookup=ctx.results.get)["data"]["value"]
            == page.data["value"]["passages"]
        )

        class Captured(Exception):
            pass

        def capture(service, owner, research_id, command, **kwargs):
            assert command.inputs == {"snippet": text, "all": page.data["value"]["passages"]}
            assert [row["reference"] for row in command.source_refs] == [ref, full_ref]
            raise Captured

        monkeypatch.setattr(code, "execute", capture)
        with pytest.raises(Captured):
            host.code_execute(
                ctx,
                CodeExecute(
                    title="Read",
                    language="python",
                    code="pass",
                    input_refs=[
                        {"name": "snippet", "reference": ref},
                        {"name": "all", "reference": full_ref},
                    ],
                ),
            )
        fresh = call(host, ctx, "web.fetch", url=URL, refresh=True)
        assert call(host, ctx, "web.fetch", url=URL).result_ref == fresh.result_ref != root
        assert requested == [URL, URL]
    finally:
        host.close()
        offline.close()


def test_pdf_location_follows_block_not_preceding_bookmark(monkeypatch):
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page()
        page = pdf.new_page()
        page.insert_text((30, 100), "Left column")
        page.insert_text((310, 180), "Other column")
        pdf.set_toc([[1, "Other paper", 1]])
        body = pdf.tobytes()
    monkeypatch.setattr(public_text, "download", lambda url, **kw: (url, "application/pdf", body))
    doc = saved(**public_text.acquire(URL)["value"])
    assert doc["data"]["value"]["missing_text_pages"] == [1]
    found = find(doc, page=2, text="Other column")
    (loc,) = found["locations"]
    assert loc["page"] == 2 and loc["bbox"][0] > 300 and "section" not in loc
    assert find(doc, page=1)["matching_ranges"] == 0
    assert "Left column" not in str(found["original_text"])
    assert "visual_gap_pages" not in doc["data"]["value"]


@pytest.mark.parametrize("rotation", [0, 90])
def test_partial_pdf_page_keeps_sourced_words_but_does_not_claim_the_table(monkeypatch, rotation):
    import pymupdf

    from grammosaic.research.web_readings import web_excerpt

    # A page number and a paragraph survive; the labels in the figure do not.
    with pymupdf.open() as pdf:
        figure = pdf.new_page(width=280, height=240)
        for y in range(20, 230, 24):
            figure.insert_text((20, y), "Group one   Group two   Group three")
        raster = figure.get_pixmap().tobytes("png")
        pdf.delete_page(0)
        mixed = pdf.new_page(width=360, height=480)
        mixed.insert_image(pymupdf.Rect(35, 30, 315, 270), stream=raster)
        mixed.insert_text((30, 405), "The pronouns in this table")
        mixed.insert_text((265, 462), "75")
        mixed.set_rotation(rotation)
        margin = pdf.new_page(width=360, height=480)
        margin.draw_line((30, 161), (320, 161))
        margin.insert_text((100, 401), "Short page")
        pdf.new_page()
        body = pdf.tobytes()
    monkeypatch.setattr(public_text, "download", lambda url, **kw: (url, "application/pdf", body))
    doc = saved(**public_text.acquire(URL)["value"])
    original = doc["data"]["value"]
    assert original["missing_text_pages"] == [3]
    assert original["visual_gap_pages"] == [1]
    assert original["passages"] == ["The pronouns in this table\n", "75\n", "Short page\n"]
    overview = compact(doc)["data"]["value"]
    assert overview["visual_gap_pages"] == [1] and "visual_gap_note" in overview
    assert "visual_gap" not in overview["passages"][-1]
    empty = find(doc, page=1, text="Group three")
    assert empty["matching_ranges"] == 0 and empty["visual_gap_pages"] == [1]
    assert find(doc, text="Group three")["visual_gap_pages"] == [1]
    found = find(doc, text="pronouns")
    assert found["locations"][0]["visual_gap"]
    pointer = found["matched_passages"][0].split("#", 1)[1]
    assert web_excerpt(doc, pointer)["location"]["visual_gap"]
    assert "visual_gap_pages" not in find(doc, page=2)


def test_unreadable_areas_are_not_declared_absent_on_empty_upload_search():
    def upload(**fields):
        doc = saved(format="pdf", file={"purpose": "literature"}, **fields)
        doc["tool"] = "research.files"
        return doc

    empty = upload(view="search", total=0, items=[], visual_gap_page_count=41)
    preview = compact(empty)["data"]["value"]
    assert preview["visual_gap_page_count"] == 41
    assert "visual_gap_note" in preview and "visual_gap_pages" not in preview
    hit = dict(page=5, passage_id="p5-b1", visual_gap=True, text="Caption")
    readings = [
        upload(view="search", items=[hit, dict(page=6, text="Text", passage_id="p6-b1")]),
        upload(view="passage", source={"page_start": 5}, text="Caption", visual_gap=True),
    ]
    for doc in readings:
        reply = find(doc, text="lost table")
        assert reply["matching_ranges"] == 0 and reply["visual_gap_pages"] == [5]
        assert find(doc, text="lost table", page=5)["visual_gap_pages"] == [5]
        assert "visual_gap_pages" not in find(doc, text="lost table", page=6)
        assert "visual_gap_note" in compact({
            "tool": "evidence.find_passages", "result_ref": "result:hit",
            "data": {"value": reply}, "status": "ok",
        })["data"]["value"]


def test_title_is_not_a_source_passage(monkeypatch):
    monkeypatch.setattr(
        public_text, "download", lambda url, **kw: (url, "text/html", b"<h1>Title</h1>")
    )
    doc = saved(**public_text.acquire(URL)["value"])
    assert public_document_reading(doc, "")["reading"]["scope"] == "title_only"


def test_scan_retains_page_identity_without_becoming_text_evidence(monkeypatch):
    import pymupdf

    from grammosaic.assistant.tasks.writing_sources import source_entries

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.draw_rect((20, 20, 200, 200), fill=(0, 1, 0))
        body = pdf.tobytes()
    monkeypatch.setattr(public_text, "download", lambda url, **kw: (url, "application/pdf", body))
    doc = saved(**public_text.acquire(URL)["value"])
    info = compact(doc)["data"]["value"]
    assert info["reading_scope"] == "citation_only"
    assert "returned_text_ref" not in info and info["missing_text_pages"] == [1]
    assert info["page_count"] == 1
    assert public_document_reading(doc, "")["reading"]["scope"] == "citation_only"
    assert not source_entries({ROOT: doc})
    assert public_text.saved_pdf_bytes(doc, allowed=lambda: True) == body
    body += b"changed edition"
    with pytest.raises(ToolFailure) as exc:
        public_text.saved_pdf_bytes(doc, allowed=lambda: True)
    assert exc.value.code == "stale_version"


def test_browser_verification_page_is_not_a_saved_reading(tools, monkeypatch):  # noqa: F811
    pages = iter([
        b'<title>Client Challenge</title><div id="loading-error">Enable scripts</div>'
        b'<script>verify()</script>',
        b'<title>Client Challenge</title><p>Short article.</p><script>index()</script>',
    ])
    monkeypatch.setattr(public_text, "download", lambda url, **kw: (url, "text/html", next(pages)))
    host = ResearchTools(tools.service, tools.config.model_copy(update={"web_provider": "codex"}))
    try:
        ctx = begin(host)
        failure = host.call(ctx, "web.fetch", {"url": URL})
        assert failure.status == "error" and failure.error.code == "page_unavailable"
        assert failure.result_ref is None and not host.saved_read(ctx, "web.fetch", {"url": URL})
        page = call(host, ctx, "web.fetch", url=URL)
        assert page.data["value"]["passages"] == ["Short article.\n"]
    finally:
        host.close()


def test_verification_notice_does_not_hide_a_real_abstract(monkeypatch):
    page = (
        b'<title>Client Challenge</title><meta name="citation_abstract" content="Actual abstract.">'
        b'<div id="loading-error">Check your browser.</div><script>verify()</script>'
    )
    monkeypatch.setattr(public_text, "download", lambda url, **kw: (url, "text/html", page))
    reading = public_text.acquire(URL)["value"]
    assert reading["reading_scope"] == "abstract_only"
    assert reading["passages"] == ["Actual abstract."]


def test_plain_verification_notice_is_not_a_page_even_if_scripts_are_missing(monkeypatch):
    html = f"<title>Client Challenge</title><p>{NOTICE}</p>"
    monkeypatch.setattr(
        public_text, "download", lambda url, **kw: (url, "text/html", html.encode())
    )
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.acquire(URL)
    assert exc.value.reason == "browser_challenge"
    html += '<meta name="citation_abstract" content="An independently readable abstract.">'
    abstract = public_text.acquire(URL)["value"]
    assert abstract["reading_scope"] == "abstract_only"
    assert abstract["passages"] == ["An independently readable abstract."]
    html += "<p>Actual source text.</p>"
    assert public_text.acquire(URL)["value"]["passages"][-1].strip() == "Actual source text."


def test_saved_verification_can_be_audited_but_not_reused(tools, monkeypatch):  # noqa: F811
    from sqlalchemy import select

    from grammosaic.assistant.tasks.source_history import project_access
    from grammosaic.assistant.tasks.store import TaskStore
    from grammosaic.assistant.tasks.writing_sources import source_entries
    from grammosaic.research.evidence_readings import read_saved_evidence
    from grammosaic.research.web_readings import web_excerpt
    from grammosaic.storage.workspace import EventRow
    from tests.fixtures.assistant.source_receipts import source, task

    calls = []

    def download(url, **kw):
        calls.append(url)
        return url, "text/html", b"<title>Client Challenge</title><p>Actual source text.</p>"

    monkeypatch.setattr(public_text, "download", download)
    config = tools.config.model_copy(update={"web_provider": "codex"})
    host = ResearchTools(tools.service, config)
    try:
        store = TaskStore(host.service, config)
        ctx = begin(host)
        task(host, ctx, store)
        page = dict(
            url=URL, title="Client Challenge", format="html",
            passages=[NOTICE], reading_scope="returned_page_text",
        )
        ref = source(ctx, store, "web.fetch", page, input={"url": URL, "refresh": False})
        original = ctx.results[ref]
        assert not source_entries({ref: original})
        assert compact(original)["data"]["value"]["reading_scope"] == "browser_challenge"
        assert web_excerpt(original, "/data/value/passages/0") is None
        assert public_document_reading(original, "") is None
        with pytest.raises(ValueError):
            find(original, text="browser", limit=1)
        assert host.saved_read(ctx, "web.fetch", {"url": URL}) is None
        assert store.write(
            ctx.task_id, ctx.task_generation, "result", {"text": "Not read."}, status="succeeded"
        )
        with host.service.database.session() as session:
            events = session.scalars(select(EventRow).where(EventRow.task_id == ctx.task_id)).all()
            history, _ = project_access(session, events)
        assert history["web_pages"] == [{"url": URL, "last_access": "browser_challenge"}]
        child = host.begin(ctx.owner, ctx.research_id)
        task(host, child, store, ctx.task_id)
        fresh = call(host, child, "web.fetch", url=URL)
        assert fresh.result_ref != ref
        assert fresh.data["value"]["passages"] == ["Actual source text.\n"]
        assert call(host, child, "web.fetch", url=URL).result_ref == fresh.result_ref
        assert calls == [URL]
        saved_page = read_saved_evidence(host.service, ctx.owner, ctx.research_id, ref)
        assert saved_page["data"]["value"] == page
    finally:
        host.close()


@pytest.mark.parametrize("source", [
    '<section role="doc-abstract"><p>Summary line.</p></section>',
    '<meta name="citation_abstract" content="Summary line."><h1>Study</h1>',
    '<h2>Abstract</h2><p>Summary line.</p>',
])
def test_abstract_is_readable_without_becoming_full_source_wording(source, monkeypatch):
    from grammosaic.app.report_narrative import report_evidence
    from grammosaic.assistant.tasks.writing_sources import located_writing_source
    from grammosaic.research.web_readings import web_excerpt

    page = "<title>Study</title>" + source
    monkeypatch.setattr(
        public_text, "download", lambda url, **kw: (url, "text/html", page.encode())
    )
    doc = saved(**public_text.acquire(URL)["value"])
    info = compact(doc)["data"]["value"]
    assert info["reading_scope"] == "abstract_only"
    ref = info["passages"][-1]["passage_ref"]
    pointer = ref.partition("#")[2]
    assert web_excerpt(doc, pointer)["location"]["part"] == "abstract"
    assert "Summary line." in resolve({ROOT: doc}, ref)
    assert report_evidence(ref, doc, None).reading_scope == "abstract_only"
    entry = located_writing_source(ref, {ROOT: doc}.get)
    assert entry["citation"]["scope"] == "abstract_only"
    assert "Abstract wording only" in entry["answers"]


def test_article_has_individual_scope_for_abstract_and_following_method(monkeypatch):
    body = "<h2>摘要</h2><p>摘要内容</p><h2>材料</h2><p>具体材料</p>"
    monkeypatch.setattr(
        public_text, "download", lambda url, **kw: (url, "text/html", body.encode())
    )
    doc = saved(**public_text.acquire(URL)["value"])
    assert doc["data"]["value"]["reading_scope"] == "returned_page_text"
    passage = public_document_reading(doc, "/data/value/passages/1")
    assert passage["reading"]["scope"] == "abstract_only"
    assert public_document_reading(doc, "/data/value/passages/3")["reading"]["scope"] == "page_read"


@pytest.mark.parametrize("status,headers,reason", [
    (404, {}, "http_404"),
    (403, {}, "http_403"),
    (429, {}, "http_429"),
    (503, {}, "http_503"),
    (200, {"Content-Length": str(51 * 1024**2)}, "transfer_limit"),
    (200, {"Content-Encoding": "br"}, "encoding"),
    (200, {"Content-Type": "application/zip"}, "content_type"),
])
def test_fetch_failure_does_not_supply_source_wording(monkeypatch, status, headers, reason):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **kw: [(None,) * 4 + (("93.184.216.34", 443),)]
    )

    async def send(client, request, **kwargs):
        return httpx.Response(
            status, headers=headers, stream=httpx.ByteStream(b"not a quotation"), request=request
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(public_text.PageUnavailable) as exc:
        public_text.acquire(URL)
    assert exc.value.reason == reason
    assert exc.value.code == "page_unavailable"


def test_web_failure_reaches_the_actual_tool_feedback_without_an_issued_reading(
    tools, monkeypatch,  # noqa: F811
):
    host = ResearchTools(tools.service, tools.config.model_copy(update={"web_provider": "codex"}))
    try:
        ctx = begin(host)
        for reason, wording in (
            ("http_403", "限制访问"), ("http_410", "地址"), ("http_503", "稍后重试"),
            ("timeout", "连接"), ("transfer_limit", "上限"), ("identity_conflict", "DOI"),
        ):
            def fail(*args, reason=reason, **kwargs):
                raise public_text.PageUnavailable(reason, "No content saved.")

            monkeypatch.setattr(public_text, "download", fail)
            result = compact(host.call(ctx, "web.fetch", {"url": URL}).model_dump())
            assert result["status"] == "error" and result["result_ref"] is None
            assert result["error"]["web_failure"] == reason
            assert wording in result["error"]["user_message"]
    finally:
        host.close()


def test_public_download_rechecks_redirects(monkeypatch):
    addresses = iter(["93.184.216.34", "127.0.0.1"])
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **kw: [(None,) * 4 + ((next(addresses), 443),)]
    )
    seen = []

    async def send(client, request, **kwargs):
        seen.append(request.url.host)
        assert request.headers["host"] == request.extensions["sni_hostname"] == "example.org"
        return httpx.Response(302, headers={"Location": "/moved"}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(ToolFailure):
        public_text.download(URL)
    assert seen == ["93.184.216.34"]


@pytest.mark.parametrize("method", ["literature.keyword", "literature.hybrid"])
def test_long_search_hit_scopes_locate_and_preserves_source(method):
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.research.evidence_readings import selected_source_observation

    text = "例" * 6000 + "词组" + "甲" * 3000
    items = [
        {
            "source": {"document_id": str(i)},
            "hit": {},
            "context": {
                "hit": {
                    "source_text": t,
                    "text": "rendering",
                    "page": i + 1,
                    "quote_mode": "Check the original unit.",
                }
            },
        }
        for i, t in enumerate([text, "other publication"])
    ]
    search = {
        "status": "ok",
        "tool": method,
        "input": {"query": "词组"},
        "result_ref": ROOT,
        "data": {"items": items},
    }
    summary = compact(search)["data"]
    assert text not in str(summary) and "词组" in summary["items"][0]["excerpt"]
    assert summary["locate_text"]["result_ref"] == ROOT
    result = find(search, text="词组", after=8)
    (ref,) = result["matched_passages"]
    assert (
        selected_source_observation(search, ref.partition("#")[2])["scope"]
        == "selected_search_passage"
    )
    assert "other publication" not in resolve({ROOT: search}, ref)
    handles = EvidenceHandles()
    handles.register(search)
    receipt = {
        "tool": "evidence.find_passages",
        "status": "ok",
        "result_ref": "result:hits",
        "data": {"value": result},
    }
    handles.register(receipt)
    view = handles.encode(compact(receipt))
    assert ROOT not in str(view)
    (hit,) = view["data"]["value"]["passages"]
    assert handles.decode(hit["source_ref"]) == ref
    assert hit["text"] == resolve({ROOT: search}, ref)
    assert hit["location"]["quote_mode"] == "Check the original unit."


def test_passages_share_only_identical_headings_and_preserve_full_locations():
    headings = ["Language structure", "Results"]
    units = [
        {"id": f"unit:{i}", "text": f"Observation {i}.", "section_path": headings,
         "page": 3 + i, "anchor": f"p{3+i}:b1"}
        for i in range(2)
    ]
    doc = {"tool": "literature.contents", "status": "ok", "result_ref": ROOT,
           "data": {"value": {"units": units}}}
    lookup = {"tool": "evidence.find_passages", "status": "ok", "result_ref": "result:hits",
              "data": {"value": find(doc, text="Observation")}}
    view = compact(lookup)["data"]["value"]
    assert view["common_section_path"] == headings
    assert str(view).count("Language structure") == 1
    originals = resolve({"result:hits": lookup}, view["full_locations_ref"])
    assert len(view["passages"]) == len(originals) == 2
    for i, hit in enumerate(view["passages"]):
        assert hit["text"] == resolve({ROOT: doc}, hit["source_ref"]) == units[i]["text"]
        assert hit["location"]["page"] == 3 + i
        assert hit["location"]["anchor"] == units[i]["anchor"]
        assert "id" not in hit["location"]
        assert originals[i]["id"] == units[i]["id"]
        assert originals[i]["section_path"] == headings
    units[1]["section_path"] = ["Language structure", "Discussion"]
    lookup["data"]["value"] = locate(
        doc, PassageLookup(result_ref=ROOT, text="Observation", include_text=False)
    )
    mixed = compact(lookup)["data"]["value"]
    assert "common_section_path" not in mixed
    assert all("text" not in row for row in mixed["passages"])
    assert [row["location"]["section_path"] for row in mixed["passages"]] == [
        unit["section_path"] for unit in units
    ]


def test_thread_receives_one_directory_and_requested_text_in_batch():
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.assistant.workflows.hosted_prompt import HostedPrompt

    record = saved(passages=["before\nmatching line\n" + "other\n" * 10000])
    lookup = {
        "tool": "evidence.find_passages",
        "result_ref": "result:hits",
        "status": "ok",
        "data": {"value": find(record, text="matching line")},
    }
    alias = {
        "tool": "literature.read",
        "result_ref": "result:reading",
        "status": "ok",
        "input": {"source_ref": ROOT},
        "object_ref": ROOT,
        "data": {"value": public_document_reading(record, "")},
    }
    handles = EvidenceHandles()
    prompt = HostedPrompt({}, [], None, {}, handles)
    prompt.render({}, "guidance", "Find the example", None)
    batch = [alias, lookup]
    handles.register(record)
    prompt.extend(
        [
            {"type": "function_call", "name": item["tool"], "call_id": str(i), "arguments": "{}"}
            for i, item in enumerate(batch)
        ]
    )
    for i, item in enumerate(batch):
        handles.register(item)
        receipt = compact(item, result_lookup={ROOT: record}.get)
        if item is alias:
            assert receipt["data"]["value"]["locate_text"]["result_ref"] == ROOT
        prompt.append_output(str(i), handles.encode(receipt))
    prompt.close_read_batch(0)
    output = str(prompt.render({}, "guidance", "Find the example", None))
    assert "matching line" in output and "other" not in output
    assert "E1#/data/value/passages/0/@" in output
    assert len(output) < 4000


def test_url_reuse_follows_only_the_current_research_branch(tools, monkeypatch):  # noqa: F811
    from grammosaic.assistant.tasks.store import TaskStore
    from tests.fixtures.assistant.source_receipts import keep, task

    calls = []

    def download(url, **kwargs):
        calls.append(url)
        return url, "text/html", f"<p>edition {len(calls)}</p>".encode()

    monkeypatch.setattr(public_text, "download", download)
    config = tools.config.model_copy(update={"web_provider": "codex"})
    host = ResearchTools(tools.service, config)
    try:
        store = TaskStore(host.service, config)
        parent = begin(host)

        def finish(ctx):
            assert store.write(
                ctx.task_id, ctx.task_generation, "result", {"text": "Done"}, status="succeeded"
            )

        def fetch(ctx):
            page = call(host, ctx, "web.fetch", url=URL)
            return keep(ctx, store, page.model_dump(mode="json"))

        task(host, parent, store)
        root = fetch(parent)
        finish(parent)
        child = host.begin(parent.owner, parent.research_id)
        task(host, child, store, parent.task_id)
        assert call(host, child, "web.fetch", url=URL).result_ref == root
        refreshed = call(host, child, "web.fetch", url=URL, refresh=True)
        keep(child, store, refreshed.model_dump(mode="json"))
        finish(child)
        sibling = host.begin(parent.owner, parent.research_id)
        task(host, sibling, store, parent.task_id)
        assert call(host, sibling, "web.fetch", url=URL).result_ref == root
        assert len(calls) == 2
        other = begin(host)
        task(host, other, store)
        assert fetch(other) != root
        assert len(calls) == 3
    finally:
        host.close()


def test_pdf_directory_keeps_blocks_lines_and_page_numbers_distinct():
    doc = saved(
        format="pdf", page_count=9, passages=["## Appendix\nfirst\n", "甲" * 3321],
        locations=[{"page": 7}, {"page": 9}],
    )
    view = compact(doc)["data"]["value"]
    assert view["headings"][0]["page"] == 7
    assert view["passage_count"] == 2
    assert view["line_count"] == find(doc, page=9)["line_count"] == 5
    assert "passages" not in view and view["page_count"] == 9


def test_large_outline_is_navigable_without_resending_it():
    paragraphs = [f"## Section {i}\n" + "body " * 50 + "\n" for i in range(41)]
    doc = saved(passages=["".join(paragraphs)])
    view = compact(doc)["data"]["value"]
    assert "headings" not in view and view["heading_count"] == 41
    page = locate(doc, PassageLookup(**view["outline"]["arguments"], offset=20))
    assert len(page["outline"]) == 20 and page["next_offset"] == 40
    assert resolve({ROOT: doc}, page["outline"][0]["read"]) == "## Section 20"
    assert find(doc, outline=True, offset=40)["next_offset"] is None


def test_saved_document_selection_keeps_one_body_and_exact_reference(tools):  # noqa: F811
    from grammosaic.assistant.tasks.store import TaskStore
    from grammosaic.research.evidence_readings import read_saved_evidence, storable_selection
    from tests.fixtures.assistant.source_receipts import keep, source, task

    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task(tools, ctx, store)
    body = "intro\nfirst example\nlast example\n" + "other words\n" * 1000
    root = source(ctx, store, "web.fetch", {"url": URL, "title": "Title", "passages": [body]})
    first = root + "#/data/value/passages/0/@6:20"
    for tool, arguments in (
        ("evidence.result", {"result_ref": root}),
        ("evidence.result", {"result_ref": root + "#/data/value/passages"}),
        ("literature.read", {"source_ref": root}),
        ("literature.read", {"source_ref": first}),
    ):
        result = call(tools, ctx, tool, **arguments).model_dump(mode="json")
        stored = storable_selection(result, ctx.results)
        assert "document_selection" in stored["data"]
        assert "first example" not in str(stored)
        ref = keep(ctx, store, stored)
        del ctx.results[ref]
        assert read_saved_evidence(tools.service, ctx.owner, ctx.research_id, ref) == result
        match = call(tools, ctx, "evidence.find_passages", result_ref=ref, text="first example")
        assert match.data["value"]["matched_passages"] == [first]
        if arguments.get("source_ref") == first:
            extra = call(
                tools, ctx, "evidence.find_passages", result_ref=ref, text="last example", before=10
            )
            assert not extra.data["value"]["matched_passages"]


@pytest.mark.parametrize("kind", ["section", "document"])
def test_source_description_locator_follows_original_and_item_scope(tools, kind):  # noqa: F811
    from grammosaic.app.report_narrative import report_evidence
    from grammosaic.research.evidence_readings import selected_source_observation

    ctx = begin(tools)
    items = [
        {
            "measurement": {"id": f"wals:{i}A"},
            "source_details": {
                "bibliography": {"title": f"Chapter {i}", "url": f"https://example.org/{i}"},
                kind: {
                    "document_id": f"chapter-{i}",
                    "heading_path": ["Definition"],
                    "text": f"Details {i}\nThe coding rule applies to {i}.\nFurther reading.",
                },
            },
        }
        for i in (1, 2)
    ]
    result = {
        "tool": "variables.source",
        "status": "ok",
        "result_ref": ROOT,
        "data": {"items": items},
    }
    ctx.results[ROOT] = result
    second = compact(result)["data"]["items"][1]["source_ref"]
    hit = call(
        tools,
        ctx,
        "evidence.find_passages",
        result_ref=second,
        text="coding rule",
        include_text=True,
    ).data["value"]
    (ref,) = hit["matched_passages"]
    assert ref.startswith(f"{second}/source_details/{kind}/text/@")
    original = resolve(ctx.results, ref)
    assert original.strip() == "The coding rule applies to 2."
    quoted = report_evidence(ref, result, original)
    assert quoted.value["source"]["title"] == "Chapter 2"
    assert quoted.value["location"]["document_id"] == "chapter-2"
    assert (
        selected_source_observation(result, ref.partition("#")[2])["scope"]
        == "published_source_text"
    )
    both = call(tools, ctx, "evidence.find_passages", result_ref=ROOT, text="coding rule").data[
        "value"
    ]
    assert len(both["matched_passages"]) == 2
    narrow = call(
        tools, ctx, "evidence.find_passages", result_ref=ref, text="further reading", before=4
    ).data["value"]
    assert not narrow["matched_passages"]
    assert (
        tools.call(
            ctx,
            "evidence.find_passages",
            {
                "result_ref": second + "/measurement/id",
                "text": "coding rule",
            },
        ).status
        == "error"
    )


@pytest.mark.parametrize("abstract", [
    '<div class="abstract">Summary.</div>',
    '<meta name="citation_abstract" content="Summary.">',
])
def test_navigation_downloads_and_copyright_do_not_upgrade_an_abstract(abstract, monkeypatch):
    body = (
        '<title>Study</title><nav>Home</nav><div role="navigation">Search</div>'
        + abstract + '<footer>Copyright</footer><a href="paper.pdf#page=3">Full text</a>'
    )
    monkeypatch.setattr(public_text, "download", lambda u, **kw: (u, "text/html", body.encode()))
    doc = saved(**public_text.acquire(URL + "#abstract")["value"])
    overview = compact(doc)["data"]["value"]
    assert overview["url"] == URL + "#abstract"
    assert overview["reading_scope"] == "abstract_only"
    assert public_document_reading(doc, "")["reading"] == {"scope": "abstract_only"}
    passage, = overview["passages"]
    assert passage["text"].strip() == "Summary."
    if abstract.startswith("<meta"):
        assert passage["metadata"] == "citation_abstract"
    assert overview["reading_links"][0]["download"] == "https://example.org/paper.pdf#page=3"


def test_inline_pdf_label_stays_in_body_but_heading_alone_is_navigation(monkeypatch):
    body = b'<h1>Title</h1><h2>Methods</h2><p>Read the <a href="a.pdf">article</a> here.</p>'
    monkeypatch.setattr(public_text, "download", lambda u, **kw: (u, "text/html", body))
    doc = saved(**public_text.acquire(URL)["value"])
    assert doc["data"]["value"]["passages"][-1] == "Read the article here.\n"
    assert public_document_reading(
        doc, "/data/value/passages/1"
    )["reading"]["scope"] == "title_only"
