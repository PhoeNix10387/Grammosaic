"""Study-scoped page viewing, with real PDF/crop and a simulated model dispatch."""

from hashlib import sha256
from unittest.mock import patch

import pymupdf
import pytest
from pydantic import ValidationError

from grammosaic.assistant.tasks.page_delivery import PageDelivery
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers.pages import ReadPage, page_read
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.errors import AssetUnavailableError
from grammosaic.platform.codex_session import _page_images
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.research import page_images
from tests.fixtures.knowledge import new_study, ok, receipt, run, upload
from tests.fixtures.knowledge import study as study


def source(f):
    with pymupdf.open() as doc:
        first = doc.new_page(width=120, height=80)
        first.draw_rect((0, 0, 60, 80), color=None, fill=(0, 1, 0))
        first.draw_rect((60, 0, 120, 80), color=None, fill=(1, 0, 0))
        first.insert_text((5, 40), "table")
        doc.new_page()
        file = upload(f, doc.tobytes(), "grammar.pdf")
    return {"kind": "upload", "id": file["id"]}, file["sha256"]


AREA = {"page": 1, "region": [0, 0, .5, 1]}


def test_opening_a_page_locally_never_entitles_other_readers(study):
    f = study
    src, version = source(f)
    url = f.root + "/page-images/"
    args = dict(source=src, version=version)
    inspected = ok(f.a.post(url + "inspect", json={"source": src}))
    assert (inspected["scope"], inspected["revision"], inspected["total_pages"]) == ("none", 0, 2)
    response = f.a.post(url + "preview", json=dict(args, page=1))
    assert response.content.startswith(b"\x89PNG")
    assert "no-store" in response.headers["cache-control"]
    assert ok(f.a.post(url + "grant", json={"source": src})) is None
    assert f.a.post(url + "preview", json=dict(args, version="a" * 64, page=1)).status_code == 409
    allow = dict(args, scope="regions", revision=0, regions=[AREA])
    assert f.b.post(url + "permission", json=allow).status_code in (403, 404)
    assert f.b.post(url + "preview", json=dict(args, page=1)).status_code in (403, 404)
    assert f.a.post(new_study(f).root + "/page-images/permission", json=allow).status_code == 404
    for invalid in ([1, 0, 0, 1], [0, 0, 1, 0], [0, 0, 1.01, 1], [0, True, 1, 1]):
        assert f.a.post(url + "permission", json=dict(
            allow, regions=[dict(AREA, region=invalid)]
        )).status_code in (400, 422)
    assert f.a.post(url + "permission", json=dict(
        allow, regions=[dict(AREA, page=3)]
    )).status_code in (400, 422)
    assert ok(f.a.post(url + "permission", json=allow))["revision"] == 1
    assert f.a.post(url + "permission", json=allow).status_code == 409
    # A user may retract access even after losing access to the physical original.
    with patch.object(page_images, "_resolve", side_effect=AssertionError):
        revoked = ok(f.a.post(url + "permission", json=dict(args, revision=1, scope="none")))
        assert revoked["scope"] == "none"


def live(f):
    t = ResearchTools(f.service, f.config)
    ctx = t.begin(f.owner, f.id)
    ctx.task_id = receipt(f, status="running")
    ctx.task_generation = 1
    delivery = PageDelivery(f.service, ctx, None, encode=lambda x: "E7")

    def page(source, **kwargs):
        result = t.call(ctx, "evidence.page", dict(source=source, **kwargs))
        assert result.status == "ok", result.error
        return result
    return delivery, page


def allow(f, src, version, revision, scope="regions", regions=None):
    return ok(f.a.post(f.root + "/page-images/permission", json={
        "source": src, "scope": scope, "revision": revision, "version": version,
        "regions": regions or ([AREA] if scope == "regions" else []),
    }))


def test_web_pdf_page_reuses_the_issued_address_after_resume(study):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((35, 35), "Table 1")
        pdf = doc.tobytes()
    version = sha256(pdf).hexdigest()
    web = {
        "tool": "web.fetch", "status": "ok", "result_ref": "result:" + "1" * 64,
        "data": {"value": {"format": "pdf", "sha256": version, "page_count": 1}},
    }
    receipt(study, web)
    handles = EvidenceHandles()
    handles.register(web)
    action = handles.encode(page_read(web))
    assert action["arguments"]["source"] == {"kind": "web", "id": "E1"}

    resumed = EvidenceHandles()
    resumed.restore_addresses(handles.thread_addresses())
    step = {"kind": "tool", "name": action["tool"], "arguments": dict(action["arguments"], page=1)}
    args = resumed.decode_inputs({"step": step})["step"]["arguments"]
    assert args["source"]["id"] == web["result_ref"]
    partial = dict(args, source={"kind": "web", "id": "E1#/data/value/passages/0"})
    with pytest.raises(ValidationError, match="full web.fetch"):
        ReadPage.model_validate(resumed.decode_inputs(partial))
    delivery, page = live(study)
    with patch.object(study.service, "read_page_pdf", return_value=pdf) as load:
        denied = page(**args)
        assert denied.data["value"]["delivery"] == "not_authorized"
        load.assert_not_called()
        allow(study, args["source"], version, 0)
        directory = resumed.encode(delivery.locations(allow_web=True))
        assert resumed.decode_inputs(directory["locations"][0])["source"] == args["source"]
        granted = page(**args)
        assert granted.data["value"]["delivery"] == "requested"
        assert granted.data["value"]["page_image"]["region"] == AREA["region"]
        delivery.web_allowed = lambda: True
        delivery.request(granted)
        image, = delivery.loader({})()
        assert image.png.startswith(b"\x89PNG")
        assert load.call_args.args[0]["result_ref"] == web["result_ref"]

    for kind in ("library", "upload", "artifact"):
        original = {"source": {"kind": kind, "id": "E1"}}
        assert resumed.decode_inputs(original) == original


def test_real_tool_is_a_locator_and_crop_only_travels_in_next_step(study):
    f = study
    src, version = source(f)
    delivery, page = live(f)
    denied = page(src, page=1)
    assert denied.data["value"]["delivery"] == "not_authorized"
    delivery.request(denied)
    assert delivery.loader({}) is None
    allow(f, src, version, 0)
    for selection in (dict(page=2), dict(page=1, region=[.2, 0, .6, .5])):
        assert page(src, **selection).data["value"]["delivery"] == "not_authorized"
    assert page(src, page=1, region=[.1, 0, .45, 1]).data["value"]["delivery"] == "requested"
    request = page(src, page=1)
    assert request.data["value"]["page_image"]["region"] == AREA["region"]
    assert "iVBOR" not in request.model_dump_json()
    delivery.request(request)
    one, = delivery.loader({})()
    assert one.label.startswith("E7 ") and request.result_ref not in one.label
    pixmap = pymupdf.Pixmap(one.png)
    assert pixmap.width < pixmap.height
    assert pixmap.pixel(pixmap.width - 5, 8) == (0, 255, 0)
    metrics = {"codex_image_count": 1}
    used = delivery.delivered(metrics)
    assert metrics["codex_image_refs"] == [request.result_ref]
    assert delivery.loader(used)() is None
    assert page_images.current(f.service.database, f.id, used)
    allow(f, src, version, 1, "document")
    assert page_images.current(f.service.database, f.id, used)
    allow(f, src, version, 2, "none")
    allow(f, src, version, 3, "document")
    assert not page_images.current(f.service.database, f.id, used)
    # A new code read on the same file must not hide a prior withdrawal.
    delivery.include_documents([{"file_id": src["id"], "revision": 4}])
    with pytest.raises(ModelResponseError) as caught:
        delivery.loader(used)()
    assert caught.value.code == "conversation_not_found"
    assert caught.value.metrics["codex_not_sent"]


def test_no_late_send_after_render_or_on_stale_task(study):
    f = study
    src, version = source(f)
    delivery, page = live(f)
    allow(f, src, version, 0)
    request = page(src, page=1)
    delivery.request(request)
    dispatch = delivery.loader({})
    delivery.ctx.task_generation += 1
    assert dispatch() == ()
    delivery.ctx.task_generation -= 1
    render = delivery._render

    def during_render(*args):
        png = render(*args)
        allow(f, src, version, 1, "none")
        return png

    with patch.object(delivery, "_render", side_effect=during_render):
        assert dispatch() == ()
    assert not delivery.delivered({"codex_image_count": 0})
    assert dispatch() is None


def test_partial_batch_tracks_only_sent_images_and_retry_rechecks_sources(study):
    f = study
    a, va = source(f)
    b, vb = source(f)
    for src, version in ((a, va), (b, vb)):
        allow(f, src, version, 0)
    delivery, page = live(f)
    first, second = page(a, page=1), page(b, page=1)
    labels = {first.result_ref: "E1", second.result_ref: "E2"}
    delivery.encode = labels.__getitem__
    delivery.request(first)
    delivery.request(first)
    delivery.request(second)
    render = delivery._render

    def unavailable(image, *args):
        if image["source"] == b:
            raise AssetUnavailableError("private decoder details")
        return render(image, *args)

    with patch.object(delivery, "_render", side_effect=unavailable):
        message, images = _page_images(delivery.loader({}))
    assert len(images) == 1 and "E1 physical page 1" in message and "E2" in message
    assert "temporarily unavailable" in message and "private" not in message
    metrics = {"codex_image_count": 1}
    used = delivery.delivered(metrics)
    assert used == {page_images.PageSource.model_validate(a).key: 1}
    assert metrics["codex_image_refs"] == [first.result_ref]
    assert list(metrics["codex_image_omissions"]) == [second.result_ref]
    assert delivery.loader(used)() is None

    # A failed transport may retry the same loader. Replay no previous bytes.
    delivery.request(second)
    retry = delivery.loader(used)
    assert len(_page_images(retry)[1]) == 1
    allow(f, b, vb, 1, "none")
    message, images = _page_images(retry)
    assert not images and "E2" in message and "Do not claim" in message
    assert delivery.delivered({"codex_image_count": 0}) == {}
    assert delivery.loader(used)() is None


def test_derived_figure_keeps_its_upload_grant_through_render_and_resume(study):
    f = study
    src, version = source(f)
    allow(f, src, version, 0, "document")
    report = run(
        f,
        "import pymupdf\n"
        "with pymupdf.open('files/source.pdf') as doc:\n"
        "    doc[0].get_pixmap().save('outputs/figure.png')\n",
        [{"kind": "upload", "file_id": src["id"], "name": "source.pdf"}],
    )
    assert report.status == "succeeded"
    figure = {"kind": "artifact", "id": report.id, "artifact_name": "figure.png"}
    inspected = ok(f.a.post(f.root + "/page-images/inspect", json={"source": figure}))
    allow(f, figure, inspected["version"], 0)
    delivery, page = live(f)
    delivery.request(page(figure, page=1))
    assert len(_page_images(delivery.loader({}))[1]) == 1
    used = delivery.delivered({"codex_image_count": 1})
    assert used == {page_images.PageSource.model_validate(x).key: 1 for x in (src, figure)}
    assert not page_images.current(f.service.database, new_study(f).id, used)

    # Another thread has not yet seen any pixels. Withdraw only the raw file
    # between a successful render and dispatch, leaving the figure grant intact.
    pending, request = live(f)
    pending.request(request(figure, page=1))
    render = pending._render

    def withdraw_source(*args):
        rendered = render(*args)
        assert rendered
        allow(f, src, version, 1, "none")
        return rendered

    with patch.object(pending, "_render", side_effect=withdraw_source):
        assert not _page_images(pending.loader({}))[1]
    assert pending.delivered({"codex_image_count": 0}) == {}
    assert not page_images.current(f.service.database, f.id, used)
    with pytest.raises(ModelResponseError) as failure:
        delivery.loader(used)()
    assert failure.value.metrics["codex_not_sent"]
