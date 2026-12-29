"""Keep raw page access scoped to the researcher's grant across code inputs.

A program can transcribe an image to text or numbers. Its outputs inherit the
grants for the bytes actually available to it, independently of file names,
extensions and self-declared scientific links. A single frozen input inherits
only its own provenance. Human readers use the ordinary study access rules.
"""

import re
import zlib
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile, is_zipfile

from sqlalchemy import select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research import code_basis
from grammosaic.storage.workspace import CodeRunRow

_SIGNATURES = {
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".pdf": b"%PDF-",
}
_OFFICE = {".xlsx", ".docx"}
_OTHER_IMAGES = {".gif", ".bmp", ".tif", ".tiff", ".webp", ".svg", ".emf", ".wmf"}
_EMBEDDED = _OTHER_IMAGES | set(_SIGNATURES) | {".jpeg", ".zip"} | _OFFICE
_TEXT_PATH = "可用 research.files 读取文字或单元格，再通过 code.execute 的 input_refs 交给脚本。"


def _check_office(data):
    # An Office file can include binary printer settings as well as actual
    # illustrations. Check package locations and bounded member headers.
    try:
        with ZipFile(BytesIO(data)) as archive:
            for item in archive.infolist():
                if item.is_dir():
                    continue
                path = PurePosixPath(item.filename.replace("\\", "/").lower())
                if path.suffix in _EMBEDDED or {"media", "embeddings"}.intersection(path.parts):
                    raise InvalidInputError("含嵌入图像或附件的文档不能作为原件挂载。" + _TEXT_PATH)
                with archive.open(item) as part:
                    header = part.read(64).removeprefix(b"\xef\xbb\xbf").lstrip()
                if header.startswith((*_SIGNATURES.values(), b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
                    raise InvalidInputError("含嵌入图像或附件的文档不能作为原件挂载。" + _TEXT_PATH)
    except (BadZipFile, RuntimeError, EOFError, OSError, ValueError, zlib.error) as exc:
        raise InvalidInputError("无法核查这份文档的内嵌文件。" + _TEXT_PATH) from exc


def classify_upload(data: bytes, filename: str, *, for_script=True) -> bool:
    """Recognize an original that needs permission, before any local alias is used."""
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix == ".jpeg":
        suffix = ".jpg"
    prefix = data[:1024].removeprefix(b"\xef\xbb\xbf").lstrip()
    fmt = next((key for key, sig in _SIGNATURES.items() if prefix.startswith(sig)), None)
    if fmt is None and re.search(rb"%PDF-\d\.\d\b", prefix) and b"%%EOF" in data:
        fmt = ".pdf"
    if fmt or suffix in _SIGNATURES:
        if fmt != suffix:
            raise InvalidInputError("原件格式与后缀不符，请选用正确格式的原件。")
        return True
    if suffix in _OFFICE:
        if for_script:
            _check_office(data)
        return False
    if (
        prefix.startswith((b"GIF87a", b"GIF89a", b"II*\0", b"MM\0*", b"PK\x03\x04"))
        or (prefix.startswith(b"RIFF") and prefix[8:12] == b"WEBP")
        or (prefix.startswith(b"BM") and prefix[6:10] == b"\0" * 4)
        or re.search(rb"<svg(?:\s|>)", prefix, re.I)
        or re.search(rb"data:(?:image/[\w+.-]+|application/pdf);base64,", data, re.I)
        or is_zipfile(BytesIO(data))
    ):
        raise InvalidInputError("这份资料含图像或压缩包，不能按纯文字文件读取。")
    return False


def upload_dependencies(service, owner, study, original, data):
    if not classify_upload(data, original["filename"]):
        return []
    from grammosaic.research.page_images import require_document

    file_id, version = original["id"], original["sha256"]
    revision = require_document(service, owner, study, file_id, version)
    return [{"file_id": file_id, "version": version, "revision": revision}]


def _unique(sets):
    return list(
        {
            (dep["file_id"], dep["version"], dep["revision"]): dep
            for group in sets
            for dep in group or ()
        }.values()
    )


def check(service, owner, study, dependencies, *, session=None):
    if not dependencies:
        return
    from grammosaic.research.page_images import require_document

    for dep in dependencies:
        if (
            not isinstance(dep, dict)
            or not isinstance(dep.get("file_id"), str)
            or not isinstance(dep.get("version"), str)
            or type(dep.get("revision")) is not int
        ):
            raise InvalidInputError("图文原件的授权记录不完整，请重新选择原件。")
        revision = require_document(
            service, owner, study, dep["file_id"], dep["version"], session=session
        )
        if revision != dep["revision"]:
            raise InvalidInputError("图文原件的授权已变更，请按当前授权重新选择原件。")


def run_dependencies(run):
    files = (item.provenance for item in getattr(run, "resolved_files", ()))
    sources = getattr(run, "source_refs", ())
    return _unique(item.get("image_dependencies") for item in (*files, *sources))


def check_run(service, owner, run, *, session):
    try:
        check(service, owner, run.research_id, run_dependencies(run), session=session)
    except (InvalidInputError, NotFoundError) as exc:
        raise ConflictError("图文原件的授权已变化，本次计算已停止。") from exc


def _allowed(service, owner, study, run_ids, *, directory=False):
    """Read just the grant records, once, even when listing a complete study."""
    if not run_ids:
        return {}
    rows = select(
        CodeRunRow.id,
        code_basis.array_fields(
            CodeRunRow, "resolved_files", {"deps": "provenance.image_dependencies"}
        ),
        code_basis.array_fields(CodeRunRow, "source_refs", {"deps": "image_dependencies"}),
    ).where(CodeRunRow.research_id == study, CodeRunRow.id.in_(set(run_ids)))
    allowed = {}
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        for run_id, files, refs in session.execute(rows):
            deps = _unique(item["deps"] for item in (*files, *refs))
            try:
                check(service, owner, study, deps, session=session)
            except InvalidInputError:
                if directory:
                    continue
                raise
            allowed[run_id] = deps
    if not directory and set(run_ids) - allowed.keys():
        raise NotFoundError("本研究中没有该代码运行")
    return allowed


def directory(service, owner, study, items, key):
    allowed = _allowed(service, owner, study, {item[key] for item in items}, directory=True)
    return {"items": [_tag(item, allowed[item[key]]) for item in items if item[key] in allowed]}


def dependencies(service, owner, study, run_ids):
    return _unique(_allowed(service, owner, study, run_ids).values())


def selection_runs(run_id, selection):
    ids = {run_id, selection.encoding["source"].get("run_id") or run_id}
    for item in selection.items:
        for source in item.sources:
            if isinstance(key := source.table_key(), tuple):
                ids.add(key[0] or run_id)
    return ids


def reading_runs(reading):
    ids = {reading.run_id}
    issues = list(reading.unassigned)
    for item in reading.items:
        ids.add(item.source.run_id)
        ids.update(r.run_id for r in item.relations)
        issues.extend(item.diagnostics)
    ids.update(issue.source.run_id for issue in issues if issue.source)
    return ids


def _tag(item, deps):
    return {**item, "image_dependencies": deps} if deps else item


def receipt(data, *dependencies):
    """Tag host-generated metadata, never mutate a scientific table or its rows."""
    deps = _unique(dependencies)
    if not deps:
        return data
    if "value" in data:
        return {"value": _tag(data["value"], deps)}
    return {"items": [_tag(item, deps) for item in data["items"]]}


def evidence_dependencies(service, owner, study, upstream):
    """Validate the *original* host receipt, including an indirect evidence read."""
    tool = upstream.get("tool", "")
    if not tool.startswith("code."):
        return []
    data = upstream.get("data") or {}
    value = data.get("value") or {}
    deps = value.get("image_dependencies") or _unique(
        item.get("image_dependencies") for item in data.get("items", ())
    )
    if not deps and tool in {"code.execute", "code.read"} and "resolved_files" in value:
        files = [f.get("provenance", {}) for f in value["resolved_files"]]
        deps = _unique(
            item.get("image_dependencies") for item in (*files, *value.get("source_refs", ()))
        )
    check(service, owner, study, deps)
    return deps or []
