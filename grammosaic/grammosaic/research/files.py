"""Research-owned original uploads and explicit, paged content reads."""

import csv
import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path
from typing import Literal
from uuid import uuid4
from xml.etree import ElementTree

from pydantic import Field
from pymupdf import FileDataError
from sqlalchemy import text

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model

MAX_FILE_SIZE = 50 * 1024 * 1024
MEDIA_TYPES = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
PREVIEW_ERRORS = (
    ValueError,
    OSError,
    KeyError,
    FileDataError,
    zipfile.BadZipFile,
    ElementTree.ParseError,
    csv.Error,
)


class ResearchFile(Model):
    id: str
    filename: str
    purpose: Literal["data", "literature"]
    media_type: str
    size: int
    sha256: str
    created_at: str
    readable: bool
    read_error: str | None = None


class FileContent(Model):
    file: ResearchFile
    source: dict = Field(default_factory=dict)
    format: str
    offset: int = 0
    next_offset: int | None = None
    columns: list[str] | None = None
    rows: list[list[str]] | None = None
    total_rows: int | None = None
    text: str | None = None
    page: int | None = None
    page_count: int | None = None
    sheets: list[str] | None = None
    sheet: str | None = None


def validate_upload(filename, purpose, operation_id):
    if (
        not filename
        or filename in {".", ".."}
        or len(filename) > 240
        or any(c in filename for c in ("/", "\\", "\x00", "\r", "\n"))
    ):
        raise InvalidInputError("文件名无效，请使用不含路径的文件名。")
    if Path(filename).suffix.lower() not in MEDIA_TYPES:
        raise InvalidInputError("支持 CSV、TSV、XLSX、JSON、TXT、Markdown、PDF 和 DOCX 文件。")
    if purpose not in {"data", "literature"}:
        raise InvalidInputError("请选择数据或参考文献。")
    if not 8 <= len(operation_id) <= 80:
        raise InvalidInputError("上传操作标识无效，请重试。")


def list_files(service, owner, research_id):
    with service.database.session() as session:
        return list(service.owned(session, owner, research_id).payload.get("files", []))


def read_file(service, owner, research_id, file_id):
    for item in list_files(service, owner, research_id):
        if item["id"] == file_id:
            return item
    raise NotFoundError


def original_file(service, owner, research_id, file_id):
    item = read_file(service, owner, research_id, file_id)
    # IDs come from the owned registry; user filenames never enter a host path.
    path = service.config.runtime_root / "uploads" / research_id / item["id"] / "original"
    if not path.is_file():
        raise ConflictError("原上传文件暂时无法读取。")
    return item, path


def verified_original(service, owner, research_id, file_id):
    item, path = original_file(service, owner, research_id, file_id)
    try:
        with path.open("rb") as original:
            data = original.read(item["size"] + 1)
    except OSError as error:
        raise ConflictError("原上传文件暂时无法读取。") from error
    if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ConflictError("原上传文件与登记内容不一致，无法确认来源。")
    return item, data


def _decode(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        kind = "对象" if isinstance(value, dict) else "数组"
        return f"[{kind}：{len(value)}项；完整内容可交给代码读取]"
    return str(value)


def _content(data, filename, offset, limit, page, sheet=None):
    suffix = Path(filename).suffix.lower()
    if suffix in {".xlsx", ".docx"}:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 200 * 1024 * 1024:
                raise ValueError("展开后的文档过大，无法自动预览；可交给代码按需读取。")
    if suffix == ".pdf":
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("PDF需要密码，请上传可直接阅读的版本。")
            if page < 1 or page > len(doc):
                raise ValueError("PDF页码超出范围。")
            return {
                "format": "pdf",
                "offset": 0,
                "page": page,
                "page_count": len(doc),
                "text": doc[page - 1].get_text(),
            }
    if suffix == ".xlsx":
        import openpyxl

        with io.BytesIO(data) as handle:
            book = openpyxl.load_workbook(handle, read_only=True, data_only=True)
            try:
                if sheet is not None and sheet not in book.sheetnames:
                    raise ValueError("工作表不存在，请从返回的工作表名称中选择。")
                selected = book[sheet] if sheet else book.worksheets[0]
                iterator = selected.iter_rows(values_only=True)
                columns = [_cell(v) for v in next(iterator, ())]
                rows = []
                count = 0
                for index, row in enumerate(iterator):
                    count = index + 1
                    if offset <= index < offset + limit:
                        rows.append([_cell(v) for v in row])
                return {
                    "format": "xlsx",
                    "offset": offset,
                    "columns": columns,
                    "rows": rows,
                    "total_rows": count,
                    "next_offset": offset + len(rows) if offset + len(rows) < count else None,
                    "sheets": book.sheetnames,
                    "sheet": selected.title,
                }
            finally:
                book.close()
    if suffix in {".csv", ".tsv"}:
        content = _decode(data)
        iterator = csv.reader(
            io.StringIO(content, newline=""), delimiter="\t" if suffix == ".tsv" else ","
        )
        columns = next(iterator, [])
        rows = []
        count = 0
        for index, row in enumerate(iterator):
            count = index + 1
            if offset <= index < offset + limit:
                rows.append(row)
        return {
            "format": suffix[1:],
            "offset": offset,
            "columns": columns,
            "rows": rows,
            "total_rows": count,
            "next_offset": offset + len(rows) if offset + len(rows) < count else None,
        }
    if suffix == ".json":
        value = json.loads(_decode(data))
        if isinstance(value, list):
            columns = list(dict.fromkeys(k for row in value if isinstance(row, dict) for k in row))
            if not columns:
                columns = ["value"]
            rows = [
                [_cell(row.get(k)) for k in columns] if isinstance(row, dict) else [_cell(row)]
                for row in value[offset : offset + limit]
            ]
        elif isinstance(value, dict):
            columns = ["field", "value"]
            rows = [[k, _cell(v)] for k, v in list(value.items())[offset : offset + limit]]
        else:
            columns = ["value"]
            rows = [[_cell(value)]] if offset == 0 else []
        total = len(value) if isinstance(value, (dict, list)) else 1
        return {
            "format": "json",
            "offset": offset,
            "columns": columns,
            "rows": rows,
            "total_rows": total,
            "next_offset": offset + len(rows) if offset + len(rows) < total else None,
        }
    if suffix == ".docx":
        with zipfile.ZipFile(io.BytesIO(data)) as doc:
            entry = doc.getinfo("word/document.xml")
            if entry.file_size > MAX_FILE_SIZE:
                raise ValueError("DOCX展开内容过大，请导出为PDF或文本。")
            xml = ElementTree.fromstring(doc.read(entry))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        lines = ["".join(p.itertext()) for p in xml.findall(".//w:p", ns)]
        fmt = "docx"
    else:
        lines, fmt = _decode(data).splitlines(), "text"
    selected = lines[offset : offset + limit]
    return {
        "format": fmt,
        "offset": offset,
        "text": "\n".join(selected),
        "total_rows": len(lines),
        "next_offset": offset + len(selected) if offset + len(selected) < len(lines) else None,
    }


def read_content(service, owner, research_id, file_id, offset=0, limit=30, page=1, sheet=None):
    if offset < 0 or not 1 <= limit <= 200 or page < 1:
        raise InvalidInputError("读取位置或分页大小无效。")
    item, data = verified_original(service, owner, research_id, file_id)
    try:
        value = _content(data, item["filename"], offset, limit, page, sheet)
    except PREVIEW_ERRORS as error:
        raise InvalidInputError(
            "文件预览无法读取；原文件仍已保存，可下载或交给代码读取。" + str(error)
        ) from error
    source = {
        "title": item["filename"],
        "upload_id": item["id"],
        "sha256": item["sha256"],
        "purpose": item["purpose"],
        "source_type": "user_uploaded_file",
        "url": f"/api/researches/{research_id}/files/{file_id}/download",
    }
    if value.get("page") is not None:
        source.update(page_start=value["page"], page_end=value["page"])
    else:
        count = (
            len(value.get("rows", []))
            if "rows" in value
            else len(value.get("text", "").splitlines())
        )
        source.update(offset=offset, count=count, sheet=value.get("sheet"))
        if value["format"] in {"text", "docx"}:
            source.update(line_start=offset + 1, line_end=offset + count)
    return {"file": item, "source": source, **value}


def save_upload(service, owner, research_id, staged, filename, purpose, operation_id):
    """Parse outside the write transaction, then atomically register an immutable original."""
    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.research.operation_receipts import read_receipt, request_digest
    from grammosaic.research.workspace import now

    validate_upload(filename, purpose, operation_id)
    size = staged.stat().st_size
    if size == 0 or size > MAX_FILE_SIZE:
        raise InvalidInputError("文件不能为空，且不能超过50 MiB。")
    data = staged.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    request_hash = request_digest(
        "upload_file",
        research_id,
        None,
        {"filename": filename, "purpose": purpose, "sha256": digest},
    )
    with service.database.session() as session:
        service.owned(session, owner, research_id)
        previous = read_receipt(session, owner, operation_id, request_hash)
        if previous is not None:
            return previous["file"]
    error = None
    try:
        _content(data, filename, 0, 1, 1)
    except PREVIEW_ERRORS as exc:
        error = "无法自动预览；原文件已保存，可下载或交给代码读取。" + str(exc)
    item = ResearchFile(
        id=uuid4().hex,
        filename=filename,
        purpose=purpose,
        media_type=MEDIA_TYPES[Path(filename).suffix.lower()],
        size=size,
        sha256=digest,
        created_at=now(),
        readable=error is None,
        read_error=error,
    )
    target = service.config.runtime_root / "uploads" / research_id / item.id
    committed = False
    try:
        target.mkdir(parents=True)
        (target / "original").write_bytes(data)
        (target / "original").chmod(0o444)
        prepare = item.purpose == "literature" and item.media_type == "application/pdf"
        if prepare:
            (target / "prepare").touch()
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = service.owned(session, owner, research_id)
            previous = read_receipt(session, owner, operation_id, request_hash)
            if previous is not None:
                return previous["file"]
            value = item.model_dump(mode="json")
            record.payload = {**record.payload, "files": [*record.payload.get("files", []), value]}
            record.version += 1
            record.updated_at = now()
            # The registry and upload receipt commit together. No file bodies enter the state.
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=operation_id,
                    request_hash=request_hash,
                    result={"research_id": research_id, "file": value},
                )
            )
            session.commit()
            committed = True
        if prepare and getattr(service, "upload_preparation", None):
            service.upload_preparation.schedule(target)
        return value
    finally:
        if not committed:
            shutil.rmtree(target, ignore_errors=True)


def prepared_file(
    service,
    owner,
    research_id,
    file_id,
    view="status",
    *,
    query=None,
    passage_id=None,
    offset=0,
    limit=30,
):
    """Read a private, prepared PDF at the same ownership boundary as its original."""
    from grammosaic.research import upload_jobs, upload_text

    item, path = original_file(service, owner, research_id, file_id)
    if item["purpose"] != "literature" or item["media_type"] != "application/pdf":
        raise InvalidInputError("请选择本研究上传的参考文献 PDF。")
    if view not in {"status", "contents", "search", "passage"}:
        raise InvalidInputError("未知文献读法。")
    if view == "search" and (not (query or "").strip() or offset < 0 or not 1 <= limit <= 200):
        raise InvalidInputError("请提供文内搜索词及有效的分页位置。")
    if view == "passage" and not passage_id:
        raise InvalidInputError("请选择已返回的原文段落。")
    directory = path.parent
    if not (directory / "prepare").exists():
        (directory / "prepare").touch()
    if getattr(service, "upload_preparation", None):
        service.upload_preparation.schedule(directory)
    state = upload_jobs.load(directory, "text")
    meta = upload_jobs.load(directory, "metadata")
    if view != "status":
        meta.pop("metadata_provenance", None)
    url = f"/api/researches/{research_id}/files/{file_id}/original"
    source = {
        "source_type": "user_uploaded_file",
        "purpose": "literature",
        "upload_id": file_id,
        "sha256": item["sha256"],
        "title": meta.get("fields", {}).get("title") or item["filename"],
        "url": url,
    }
    result = {
        "file": item,
        "source": source,
        "format": "pdf",
        **state,
        "metadata": meta,
        "status": "queued" if state["status"] == "pending" else state["status"],
    }
    if view == "status" or state["status"] not in {"ready", "no_text"}:
        return result
    index = directory / "passages.sqlite3"
    if view == "contents":
        return {**result, **upload_text.contents(index)}
    if view == "search":
        return {**result, **upload_text.search_page(index, query, offset, limit)}
    block = upload_text.passage(index, passage_id)
    if not block:
        raise NotFoundError("此文献没有对应段落。")
    page = block["page"]
    source.update(page_start=page, page_end=page, passage_id=passage_id, url=f"{url}#page={page}")
    return {**result, "page": page, "text": block["text"], "passage": block}
