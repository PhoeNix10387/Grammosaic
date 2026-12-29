"""Page coordinates, exact sources, study boundaries and external decoder limits."""

import hashlib
import struct
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pymupdf
import pytest
from research_literature.search import knowledge_base

from grammosaic.assistant.tools.handlers import public_text
from grammosaic.errors import (
    ConflictError,
    InvalidAuthorizationError,
    InvalidInputError,
    NotFoundError,
    StaleVersionError,
)
from grammosaic.research import code, files, page_rendering
from grammosaic.research.page_rendering import resolve
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.source_receipts import source, task
from tests.fixtures.assistant.tools import begin, tools  # noqa: F401
from tests.fixtures.workspace import clients, create  # noqa: F401


def original(fmt="pdf"):
    with pymupdf.open() as doc:
        page = doc.new_page(width=240, height=180)
        page.draw_rect(page.rect, fill=(0, 0, 1), color=None)
        page.draw_rect((20, 40, 120, 140), fill=(1, 0, 0), color=None)
        page.draw_rect((120, 40, 220, 140), fill=(0, 1, 0), color=None)
        if fmt != "pdf":
            return page.get_pixmap(clip=(20, 40, 220, 140)).tobytes(fmt)
        page.set_cropbox((20, 40, 220, 140))
        page.set_rotation(90)
        doc.new_page().insert_text((10, 60), "PRIVATE_SECOND_PAGE")
        return doc.tobytes()


def test_rotated_cropped_pdf_is_pinned_to_checked_upload_and_one_page(tools):  # noqa: F811
    ctx = begin(tools)
    state = tools.service, ctx.owner, ctx.research_id
    body = original()
    item = files.save_upload(*state, BytesIO(body), "语法.pdf", "data", uuid4().hex)
    ref = SimpleNamespace(kind="upload", id=item["id"])
    cancelled = Event()
    pdf = resolve(*state, ref, cancelled=cancelled)
    assert pdf.version == item["sha256"] and pdf.title == item["filename"]
    assert pdf.total_pages == 2 and body[:100] not in repr(pdf).encode()
    png = pdf.render(1, [0.25, 0.5, 0.75, 1.0])
    assert b"PRIVATE_SECOND_PAGE" not in png
    pix = pymupdf.Pixmap(png)
    assert 2 * pix.width == pix.height
    assert pix.samples == b"\x00\xff\x00" * (pix.width * pix.height)
    for page in (0, False, 3, 1.5):
        with pytest.raises(InvalidInputError):
            pdf.render(page)
    for region in ([0, 0, 1.01, 1], [0, 0, 0, 1], [0, 0, float("nan"), 1], [True, 0, 1, 1]):
        with pytest.raises(InvalidInputError):
            pdf.render(1, region)
    with pytest.raises(InvalidInputError, match="太小"):
        pdf.render(1, (0, 0, 0.0001, 0.0001))
    with pytest.raises(NotFoundError):
        resolve(tools.service, "bob", ctx.research_id, ref)
    with pytest.raises(NotFoundError):
        resolve(tools.service, ctx.owner, begin(tools).research_id, ref)
    cancelled.set()
    with pytest.raises(ConflictError, match="停止"):
        pdf.render(2)
    _, path = files.original_file(*state, item["id"])
    other = path.with_name("replacement")
    other.write_bytes(b"X" + body[1:])
    other.replace(path)
    with pytest.raises(ConflictError, match="不一致"):
        resolve(*state, ref)


def test_saved_web_pdf_needs_current_access_and_same_bytes(clients, monkeypatch):  # noqa: F811
    client, _, _ = clients
    study = create(client)
    ctx = SimpleNamespace(
        owner=client.get("/api/auth/me").json()["id"], research_id=study["id"],
        research=study, results={},
    )
    state = client.app.state.research, ctx.owner, ctx.research_id
    store = client.app.state.assistant.store
    task(client, ctx, store)
    body = original()
    value = {
        "url": "https://example.org/paper.pdf",
        "sha256": hashlib.sha256(body).hexdigest(),
        "title": "Grammar",
        "format": "pdf",
    }
    ref = SimpleNamespace(kind="web", id=source(ctx, store, "web.fetch", value))
    downloads = []

    def download(address, *, allowed, cancelled):
        downloads.append(address)
        return address, "application/pdf", body

    monkeypatch.setattr(public_text, "download", download)
    with pytest.raises(InvalidAuthorizationError):
        resolve(*state, ref)
    with pytest.raises(InvalidAuthorizationError):
        resolve(*state, ref, allowed=lambda: False)
    with pytest.raises(InvalidInputError):
        resolve(*state, SimpleNamespace(kind="web", id=ref.id + "#/data"), allowed=lambda: True)
    with pytest.raises(NotFoundError):
        resolve(state[0], "bob", ctx.research_id, ref, allowed=lambda: True)
    assert downloads == []
    permitted = True
    doc = resolve(*state, ref, allowed=lambda: permitted)
    assert doc.version == value["sha256"] and doc.total_pages == 2
    assert doc.render(1).startswith(b"\x89PNG")
    assert downloads == [value["url"]]
    permitted = False
    with pytest.raises(InvalidAuthorizationError):
        doc.render(2)
    body = original() + b" "
    with pytest.raises(StaleVersionError):
        resolve(*state, ref, allowed=lambda: True)


def test_library_checks_edition_and_file_digest(tools, monkeypatch, tmp_path):  # noqa: F811
    ctx = begin(tools)
    state = tools.service, ctx.owner, ctx.research_id
    body = original()
    path = tmp_path / "grammar.pdf"
    path.write_bytes(body)
    record = {
        "file_sha256": hashlib.sha256(body).hexdigest(), "source_format": "pdf",
        "title": "The selected edition", "source_path": str(path),
    }

    class Library:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def accepts_reading(self, release, document_id):
            return release == "installed" and document_id == "selected"

        def document_source(self, _):
            return record

        def check(self):
            pass

    monkeypatch.setattr(knowledge_base, "LiteratureKnowledgeBase", lambda _: Library())
    ref = SimpleNamespace(kind="library", id="selected", release="old")
    with pytest.raises(StaleVersionError):
        resolve(*state, ref)
    ref.release = "installed"
    with pytest.raises(NotFoundError):
        resolve(tools.service, "bob", ctx.research_id, ref)
    doc = resolve(*state, ref)
    assert doc.version == record["file_sha256"] and doc.title == record["title"]
    path.write_bytes(body + b" ")
    with pytest.raises(StaleVersionError):
        resolve(*state, ref)
    record["source_format"] = "html"
    with pytest.raises(InvalidInputError):
        resolve(*state, ref)


@pytest.mark.parametrize("fmt", ["png", "jpg"])
def test_only_claimed_intact_execution_products_can_be_read(tools, fmt):  # noqa: F811
    ctx = begin(tools)
    state = tools.service, ctx.owner, ctx.research_id
    body = original(fmt)
    if fmt == "jpg":
        # A JPEG rotated 90 degrees by EXIF, but not by a pixel-level rewrite.
        exif = b"Exif\0\0II*\0\x08\0\0\0" + struct.pack("<HHHIHIH", 1, 274, 3, 1, 6, 0, 0)
        body = body[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + body[2:]
    name = "table." + fmt
    run_id = uuid4().hex
    row = code.CodeArtifact(
        name=name, size=len(body), sha256=hashlib.sha256(body).hexdigest(),
        media_type="image/jpeg" if fmt == "jpg" else "image/png", url="/fixture",
    )
    folder = code._root(tools.service, ctx.research_id, run_id) / "work" / "outputs"
    folder.mkdir(parents=True)
    (folder / name).write_bytes(body)
    (folder / "private.png").write_bytes(body)
    with tools.service.database.session() as session:
        session.add(CodeRunRow(
            id=run_id, operation_id=uuid4().hex, research_id=ctx.research_id,
            payload={"status": "succeeded", "artifacts": [row.model_dump(mode="json")]},
        ))
        session.commit()
    ref = SimpleNamespace(kind="artifact", id=run_id, artifact_name="private.png")
    with pytest.raises(NotFoundError):
        resolve(*state, ref)
    ref.artifact_name = name
    doc = resolve(*state, ref)
    assert doc.version == row.sha256 and doc.total_pages == 1
    selection = (0, 0.5, 1, 1) if fmt == "jpg" else (0.5, 0, 1, 1)
    pix = pymupdf.Pixmap(doc.render(1, selection))
    assert pix.width == pix.height == 100
    if fmt == "png":
        assert pix.samples == b"\x00\xff\x00" * 10_000
    else:
        assert pix.pixel(40, 40)[1] > 245
    (folder / name).write_bytes(body + b" ")
    with pytest.raises(ConflictError):
        resolve(*state, ref)


def test_external_decoder_rejects_wrong_format_and_honours_output_budget(monkeypatch):
    from grammosaic.research.page_rendering import _decode

    for data, fmt in ((b"malformed", "pdf"), (original("png"), "jpg"), (original(), "png")):
        with pytest.raises(InvalidInputError):
            _decode(data, fmt, 0, None, None, None)
    monkeypatch.setattr(page_rendering, "MAX_MODEL_IMAGE_BYTES", 1024)
    png = _decode(original(), "pdf", 1, None, None, None)
    assert 0 < len(png) <= 1024
    assert pymupdf.Pixmap(png).pixel(0, 0)[0] > 240


def test_slow_decoder_does_not_lose_its_input_after_the_first_cancel_check(monkeypatch):
    import subprocess
    import sys

    start = subprocess.Popen
    slow_reader = "import time,sys;time.sleep(.4);print(len(sys.stdin.buffer.read()),end='')"

    def spawn(_cmd, **kwargs):
        return start([sys.executable, "-I", "-B", "-c", slow_reader], **kwargs)

    monkeypatch.setattr(page_rendering.subprocess, "Popen", spawn)
    monkeypatch.setattr(page_rendering, "_LIMIT_SECONDS", 4)
    data = b"x" * (2 * 1024 * 1024)
    assert page_rendering._decode(data, "pdf", 0, None, None, None) == len(data)


def test_decoder_still_stops_an_unresponsive_process(monkeypatch):
    import subprocess
    import sys

    from grammosaic.errors import AssetUnavailableError

    start = subprocess.Popen
    processes = []

    def spawn(_cmd, **kwargs):
        processes.append(
            start([sys.executable, "-I", "-c", "import time;time.sleep(20)"], **kwargs)
        )
        return processes[-1]

    monkeypatch.setattr(page_rendering.subprocess, "Popen", spawn)
    monkeypatch.setattr(page_rendering, "_LIMIT_SECONDS", .1)
    with pytest.raises(AssetUnavailableError):
        page_rendering._decode(b"x" * 500_000, "pdf", 0, None, None, None)
    assert processes[0].poll() is not None
