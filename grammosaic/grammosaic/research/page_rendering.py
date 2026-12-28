"""Resolve an owned original and render only a visible PDF page or image selection."""

import hashlib
import json
import math
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Run this file by absolute path under isolated Python. The decoder gets the verified
# bytes on stdin, no application imports, configuration, credentials or source path.
if __name__ != "__main__":
    from concurrent.futures import ThreadPoolExecutor

    from grammosaic.errors import (
        AssetUnavailableError,
        ConflictError,
        InvalidAuthorizationError,
        InvalidInputError,
        NotFoundError,
        StaleVersionError,
    )
    from grammosaic.platform.model_requests import MAX_MODEL_IMAGE_BYTES

_MAX_SOURCE = 256 * 1024 * 1024
_MAX_PIXELS = 48_000_000
_MAX_EDGE = 2600
_LIMIT_SECONDS = 15
_PNG = b"\x89PNG\r\n\x1a\n"
_MEDIA = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}


def _library(service, owner, study, source):
    from research_literature.search.knowledge_base import LiteratureKnowledgeBase

    with service.database.session() as session:
        service.require_owner(session, owner, study)
    try:
        with LiteratureKnowledgeBase(service.config.literature_root) as library:
            if not source.release or not library.accepts_reading(source.release, source.id):
                raise StaleVersionError("文献版本已变化，请从当前题录重新选取原件。")
            record = library.document_source(source.id)
            if record["source_format"] != "pdf":
                raise InvalidInputError("这份文献没有可查看的 PDF 页面。")
            with Path(record["source_path"]).open("rb") as stream:
                data = stream.read(_MAX_SOURCE + 1)
            if len(data) > _MAX_SOURCE:
                raise InvalidInputError("原件过大，请选择较小的文件。")
            if hashlib.sha256(data).hexdigest() != record["file_sha256"]:
                raise StaleVersionError("文献原件已变化，无法确认所选版本。")
            library.check()
            return data, record["file_sha256"], record["title"] or "文献原件", "pdf"
    except KeyError as exc:
        raise NotFoundError("未找到所选文献原件。") from exc
    except OSError as exc:
        raise AssetUnavailableError("暂时无法打开文献原件。") from exc
    except ValueError as exc:
        raise StaleVersionError("无法确认文献版本，请重新选取原件。") from exc


def _web(service, owner, study, source, allowed, cancelled):
    from grammosaic.research.evidence_readings import read_saved_evidence

    if "#" in source.id:
        raise InvalidInputError("请选择网页原件的完整读取记录。")
    artifact = read_saved_evidence(service, owner, study, source.id)
    read = getattr(service, "read_page_pdf", None)
    if not read:
        raise InvalidAuthorizationError("当前未开启网页原件读取。")
    data = read(artifact, allowed=allowed, cancelled=cancelled)
    page = artifact["data"]["value"]
    return data, page["sha256"], page.get("title") or "网页 PDF", "pdf"


def _original(service, owner, study, source, allowed, cancelled):
    if source.kind == "library":
        return _library(service, owner, study, source)
    if source.kind == "web":
        return _web(service, owner, study, source, allowed, cancelled)
    if source.kind == "upload":
        from grammosaic.research.files import verified_original

        item, data = verified_original(service, owner, study, source.id)
        return data, item["sha256"], item["filename"], _MEDIA.get(item["media_type"])
    if source.kind == "artifact" and source.artifact_name:
        from grammosaic.research.code import calculation_input

        data, product = calculation_input(service, owner, study, source.id, source.artifact_name)
        if product.origin == "execution":
            return data, product.sha256, product.name, _MEDIA.get(product.media_type)
    raise InvalidInputError("请选择该研究已登记的 PDF 或图片原件。")


def _ensure_active(allowed, cancelled):
    if cancelled is not None and cancelled.is_set():
        raise ConflictError("已停止读取该页。")
    if allowed is not None and not allowed():
        raise InvalidAuthorizationError("当前未获准访问该网页。")


def _decode(data, fmt, page, region, allowed, cancelled):
    _ensure_active(allowed, cancelled)
    deadline = time.monotonic() + _LIMIT_SECONDS
    args = [
        sys.executable, "-I", "-B", str(Path(__file__).resolve()), fmt, str(page),
        json.dumps(region), str(MAX_MODEL_IMAGE_BYTES),
    ]
    with subprocess.Popen(
        args, cwd="/", env={"LC_ALL": "C.UTF-8"}, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as child, ThreadPoolExecutor(max_workers=1, thread_name_prefix="page-stream") as stream:
        # Keep one uninterrupted writer. A second communicate(None) after a
        # short timeout can stop pumping a partly filled stdin pipe forever.
        transfer = stream.submit(child.communicate, input=data)
        try:
            while True:
                try:
                    output, _ = transfer.result(timeout=0.25)
                    break
                except TimeoutError:
                    _ensure_active(None, cancelled)
                    if time.monotonic() > deadline:
                        raise AssetUnavailableError(
                            "原页处理超时，请稍后重试或缩小选区。"
                        ) from None
        finally:
            if child.poll() is None:
                child.kill()
    _ensure_active(allowed, cancelled)
    if child.returncode == 3:
        raise InvalidInputError("所选区域太小，请扩大选区。")
    if child.returncode == 4:
        raise InvalidInputError("图片过大，请选择较小的原件或缩小选区。")
    if child.returncode == 5:
        raise InvalidInputError("文档受密码保护，无法读取该页。")
    if child.returncode != 0:
        raise InvalidInputError("无法读取该页，请检查文件格式和原件是否完整。")
    if page == 0 and output.isdigit() and int(output) > 0:
        return int(output)
    if page and output.startswith(_PNG) and len(output) <= MAX_MODEL_IMAGE_BYTES:
        return output
    raise InvalidInputError("未能生成所选页面。")


@dataclass(frozen=True, slots=True)
class PageDocument:
    version: str
    title: str
    total_pages: int
    _data: bytes = field(repr=False)
    _fmt: str
    _allowed: object = field(repr=False)
    _cancelled: object = field(repr=False)

    def render(self, page: int, region=None) -> bytes:
        if type(page) is not int or not 1 <= page <= self.total_pages:
            raise InvalidInputError(f"请选择第 1 到 {self.total_pages} 页。")
        if region is not None and not (
            isinstance(region, (list, tuple)) and len(region) == 4
            and all(type(n) in (float, int) and 0 <= n <= 1 for n in region)
            and region[0] < region[2] and region[1] < region[3]
        ):
            raise InvalidInputError("请在可见页面内选取有效区域。")
        return _decode(self._data, self._fmt, page, region, self._allowed, self._cancelled)


def resolve(service, owner, study, source, *, allowed=None, cancelled=None) -> PageDocument:
    """Use the checked bytes in memory. Only a saved web PDF requires renewed web access."""
    _ensure_active(None, cancelled)
    data, version, title, fmt = _original(service, owner, study, source, allowed, cancelled)
    if not fmt:
        raise InvalidInputError("目前只支持 PDF、PNG 和 JPEG 原件。")
    if len(data) > _MAX_SOURCE:
        raise InvalidInputError("原件过大，请选择较小的文件。")
    grant = allowed if source.kind == "web" else None
    count = _decode(data, fmt, 0, None, grant, cancelled)
    return PageDocument(version, title, count, data, fmt, grant, cancelled)


def _pixels(fitz, page, fmt, region, budget):
    # page.rect is the displayed CropBox after rotation. Use the original image
    # grid for PNG/JPEG so resampling cannot mix in pixels outside the selection.
    rect = page.rect
    left, top, right, bottom = region or (0, 0, 1, 1)
    if fmt == "pdf":
        extent = max(rect.width * (right - left), rect.height * (bottom - top))
        scale = min(6, _MAX_EDGE / extent)
        width, height = rect.width * scale, rect.height * scale
    else:
        info, = page.get_image_info()
        width, height = info["width"], info["height"]
        if width * height > _MAX_PIXELS:
            raise SystemExit(4)
        if info["transform"][1]:  # EXIF axis swap
            width, height = height, width
    matrix = fitz.Matrix(width / rect.width, height / rect.height)
    target = fitz.IRect(
        math.ceil(left * width), math.ceil(top * height),
        math.floor(right * width), math.floor(bottom * height),
    )
    if target.is_empty:
        raise SystemExit(3)
    clip = fitz.Rect(target) * ~matrix
    pix = page.get_pixmap(matrix=matrix, clip=clip, alpha=False)
    # MuPDF expands some fractional clip boxes to the enclosing pixel. Remove
    # that margin before doing any resizing or returning bytes to the caller.
    visible = target & pix.irect
    if visible.is_empty:
        raise SystemExit(3)
    if visible != pix.irect:
        exact = fitz.Pixmap(fitz.csRGB, visible, False)
        exact.copy(pix, visible)
        pix = exact
    pix.set_origin(0, 0)
    longest = max(pix.width, pix.height)
    if longest > _MAX_EDGE:
        ratio = _MAX_EDGE / longest
        pix = fitz.Pixmap(pix, max(1, int(pix.width * ratio)), max(1, int(pix.height * ratio)))
    while True:
        result = pix.tobytes("png")
        if len(result) <= budget:
            return result
        if min(pix.width, pix.height) <= 1:
            raise SystemExit(4)
        pix.shrink(1)


def _worker():
    import resource

    for name, cap in (
        (resource.RLIMIT_AS, 1536 * 1024**2), (resource.RLIMIT_CPU, 12),
        (resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_NOFILE, 64),
    ):
        _, hard = resource.getrlimit(name)
        bound = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
        resource.setrlimit(name, (bound, bound))
    import pymupdf as fitz

    fmt, page, region, budget = sys.argv[1:]
    data = sys.stdin.buffer.read(_MAX_SOURCE + 1)
    if len(data) > _MAX_SOURCE or not {
        "pdf": b"%PDF-" in data[:1024],
        "png": data.startswith(_PNG),
        "jpg": data.startswith(b"\xff\xd8\xff"),
    }[fmt]:
        raise SystemExit(2)
    with fitz.open(stream=data, filetype=fmt) as doc:
        if doc.needs_pass:
            raise SystemExit(5)
        if doc.is_pdf != (fmt == "pdf"):
            raise SystemExit(2)
        if int(page) == 0:
            if fmt != "pdf":
                info, = doc[0].get_image_info()
                if info["width"] * info["height"] > _MAX_PIXELS:
                    raise SystemExit(4)
            sys.stdout.buffer.write(str(len(doc)).encode())
        else:
            result = _pixels(fitz, doc[int(page) - 1], fmt, json.loads(region), int(budget))
            sys.stdout.buffer.write(result)


if __name__ == "__main__":
    _worker()
