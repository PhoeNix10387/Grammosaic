"""Research-owned originals, public imports and explicit, paged content reads."""

import csv
import hashlib
import io
import shutil
import sqlite3
import zipfile
from pathlib import Path
from typing import Literal
from uuid import uuid4
from xml.etree import ElementTree

from pydantic import Field
from pymupdf import FileDataError
from sqlalchemy import text

from grammosaic.data.sources.record_files import (
    DELIMITED_FORMATS,
    delimited_format,
    delimited_rows,
    delimited_start,
    read_record_json,
    text_encoding,
)
from grammosaic.data.sources.table_schemas import declared_tables
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import archives
from grammosaic.research.private_files import private_directory, writing
from grammosaic.research.table_locations import unique_column

MAX_FILE_SIZE = 50 * 1024 * 1024
MEDIA_TYPES = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".tab": "text/tab-separated-values",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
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


class ArchiveMember(Model):
    id: str
    filename: str
    sha256: str
    path: str
    skipped_count: int = 0


class PublicSource(Model):
    url: str
    final_url: str
    size: int
    archive_file_id: str | None = None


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
    archive: ArchiveMember | None = None
    public_source: PublicSource | None = Field(default=None, exclude_if=lambda value: value is None)
    declared_tables: int | None = Field(default=None, exclude_if=lambda value: value is None)


class SkippedFile(Model):
    path: str
    reason: str


class ArchiveImport(Model):
    files: list[ResearchFile]
    skipped: list[SkippedFile]


class FileContent(Model):
    file: ResearchFile
    source: dict = Field(default_factory=dict)
    format: str
    offset: int = 0
    next_offset: int | None = None
    columns: list[str] | None = None
    rows: list[list[str]] | None = None
    total_rows: int | None = None
    row_numbers: list[int] | None = Field(default=None, exclude_if=lambda value: value is None)
    differing_columns: list[int] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    text: str | None = None
    page: int | None = None
    page_count: int | None = None
    visual_gap: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    sheets: list[str] | None = None
    sheet: str | None = None
    table_declarations: list[dict] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def validate_upload(filename, purpose, operation_id, *, archive=False):
    if (
        not filename
        or filename in {".", ".."}
        or len(filename) > 240
        or any(c in filename for c in ("/", "\\", "\x00", "\r", "\n"))
    ):
        raise InvalidInputError("文件名无效，请使用不含路径的文件名。")
    if archive:
        if Path(filename).suffix.lower() != ".zip":
            raise InvalidInputError("请上传 ZIP 格式的压缩包。")
    elif Path(filename).suffix.lower() not in MEDIA_TYPES:
        raise InvalidInputError(
            "支持 CSV、TSV、XLSX、JSON、TXT、Markdown、PDF、DOCX、PNG 和 JPEG。"
        )
    if purpose not in {"data", "literature"} and not (archive and purpose == "auto"):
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


def skipped_members(service, owner, research_id, archive_id):
    """Resolve one active batch to its original receipt, without copying paths into the study."""
    from grammosaic.app.storage import ReceiptRecord

    with service.database.session() as session:
        study = service.owned(session, owner, research_id)
        if not any(
            (item.get("archive") or {}).get("id") == archive_id
            for item in study.payload.get("files", [])
        ):
            raise NotFoundError
        receipt = session.get(ReceiptRecord, (owner, archive_id))
        if (
            receipt is None
            or receipt.result.get("research_id") != research_id
            or "archive" not in receipt.result
        ):
            raise NotFoundError
        return receipt.result["archive"]["skipped"]


def original_file(service, owner, research_id, file_id, *, include_archive=False):
    # The public ZIP is downloadable as a whole, but only inspected members are
    # available to table readers and scripts. Lookup stays inside the active study.
    items = list_files(service, owner, research_id)
    item = next((row for row in items if row["id"] == file_id), None)
    if item is None and include_archive and file_id:
        for row in items:
            archive = archives.public_original(row)
            if archive and archive["id"] == file_id:
                item = {**archive, "created_at": row["created_at"]}
                break
    if item is None:
        raise NotFoundError
    # IDs come from the owned registry; user filenames never enter a host path.
    path = (
        private_directory(service.config.runtime_root, "uploads", research_id)
        / item["id"]
        / "original"
    )
    if not path.is_file():
        raise ConflictError("原上传文件暂时无法读取。")
    return item, path


def verified_original(service, owner, research_id, file_id, *, include_archive=False):
    item, path = original_file(
        service, owner, research_id, file_id, include_archive=include_archive
    )
    try:
        with path.open("rb") as original:
            data = original.read(item["size"] + 1)
    except OSError as error:
        raise ConflictError("原上传文件暂时无法读取。") from error
    if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ConflictError("原上传文件与登记内容不一致，无法确认来源。")
    return item, data


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        kind = "对象" if isinstance(value, dict) else "数组"
        return f"[{kind}：{len(value)}项；完整内容可交给代码读取]"
    return str(value)


def _content(data, filename, offset, limit, page, sheet=None, *, inspect_layout=True):
    suffix = Path(filename).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg"}:
        if page != 1:
            raise ValueError("独立图片只有一页。")
        # Inspect and decode only when the researcher opens the image. The
        # regular file preview must never become a channel for image bytes.
        return {"format": "image", "page": 1, "page_count": 1}
    if suffix in {".xlsx", ".docx"}:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 200 * 1024 * 1024:
                raise ValueError("展开后的文档过大，无法自动预览；可交给代码按需读取。")
    if suffix == ".pdf":
        import pymupdf

        from grammosaic.research.pdf_layout import visible_text_gap
        from grammosaic.research.upload_text import text_blocks

        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("PDF需要密码，请上传可直接阅读的版本。")
            if page < 1 or page > len(doc):
                raise ValueError("PDF页码超出范围。")
            pdf_page = doc[page - 1]
            gap = inspect_layout and visible_text_gap(pdf_page, text_blocks(pdf_page))
            return {
                "format": "pdf",
                "offset": 0,
                "page": page,
                "page_count": len(doc),
                "text": pdf_page.get_text(),
                **({"visual_gap": True} if gap else {}),
            }
    if suffix == ".xlsx":
        import openpyxl

        with io.BytesIO(data) as handle:
            book = openpyxl.load_workbook(handle, read_only=True, data_only=False)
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
    fmt = delimited_format(filename)
    if fmt and not delimited_start(data, fmt)[1]:
        iterator = delimited_rows(data, fmt)
        columns = next(iterator, [])
        rows = []
        count = 0
        for index, row in enumerate(iterator):
            count = index + 1
            if offset <= index < offset + limit:
                rows.append(row)
        return {
            "format": fmt,
            "offset": offset,
            "columns": columns,
            "rows": rows,
            "total_rows": count,
            "next_offset": offset + len(rows) if offset + len(rows) < count else None,
        }
    if suffix == ".json":
        value = read_record_json(data)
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
        schemas = declared_tables(value)
        return {
            "format": "json",
            **({"table_declarations": schemas} if schemas else {}),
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
        lines, fmt = data.decode(text_encoding(data)).splitlines(), "text"
    selected = lines[offset : offset + limit]
    return {
        "format": fmt,
        "offset": offset,
        "text": "\n".join(selected),
        "total_rows": len(lines),
        "next_offset": offset + len(selected) if offset + len(selected) < len(lines) else None,
    }


def upload_records(data, fmt):
    """Explicit row reads and exports share logical records, including long verbatim fields."""
    from grammosaic.research.artifact_csv import csv_records

    if fmt not in {"csv", "tsv"}:
        raise InvalidInputError("按行定位需要 CSV 或 TSV 上传原表。")
    try:
        with io.TextIOWrapper(io.BytesIO(data), encoding=text_encoding(data), newline="") as stream:
            yield from csv_records(stream, separator="\t" if fmt == "tsv" else ",")
    except (UnicodeError, csv.Error) as exc:
        raise InvalidInputError("无法解析所选的上传记录。") from exc


def selected_records(data, fmt, indices, column=None):
    """Read original logical records in the requested order. Unnamed mounts keep their format."""
    from grammosaic.research.objects import CodeTableSelection

    wanted = set(indices)
    found = {}
    rows = upload_records(data, fmt)
    header = next(rows, [])
    if column and header.count(column) != 1:
        raise InvalidInputError("原表中没有唯一对应的列。")
    if not wanted:
        return CodeTableSelection(columns=header, row_indices=[], rows=[])
    for index, row in enumerate(rows):
        if index in wanted:
            found[index] = row
            if len(found) == len(wanted):
                break
    if wanted != found.keys():
        raise ConflictError("所选记录超出上传原表范围。按第一条数据从 0 计，不计表头。")
    if column and any(header.index(column) >= len(row) for row in found.values()):
        raise InvalidInputError("所选记录中缺少这一个数据格。")
    return CodeTableSelection(columns=header, row_indices=indices, rows=[found[i] for i in indices])


def _compare_rows(data, item, row_number, column, offset, limit):
    """Read exact occurrences across CSV pages. Never infer an object key or merge rows."""
    fmt = delimited_format(item["filename"], item["media_type"])
    if fmt not in {"csv", "tsv"} or row_number is None or column is None:
        raise InvalidInputError("请在 CSV 或 TSV 原表中选择一格。")
    original = delimited_rows(data, fmt)
    next(original, None)
    anchor = next((row for i, row in enumerate(original, 2) if i == row_number), None)
    if not anchor or not 0 <= column < len(anchor) or not anchor[column].strip():
        raise InvalidInputError("请选择原表中有值的数据格。")
    return _matching_rows(
        data, fmt, offset, limit, column=column, values=[anchor[column]], anchor=anchor
    )


def _matching_rows(data, fmt, offset, limit, *, column, values, anchor=None):
    """Resolve a named lookup or a selected cell against the original logical records."""
    records = delimited_rows(data, fmt)
    header = next(records, [])
    if anchor is None:
        if not unique_column(header, column):
            raise InvalidInputError("请指定原表中唯一对应的列名。")
        if not isinstance(values, list) or not values or any(
            not isinstance(v, str) for v in values
        ):
            raise InvalidInputError("请提供需要精确查找的原始文本值列表。")
        column = header.index(column)
    rows, numbers, differing = [], [], set()
    counts = dict.fromkeys(values, 0)
    count = source_rows = missing_cells = 0
    for source_rows, row in enumerate(records, 1):
        # An omitted cell cannot match even an explicitly requested empty string.
        if column >= len(row):
            missing_cells += 1
            continue
        if row[column] not in counts:
            continue
        if offset <= count < offset + limit:
            rows.append(row)
            numbers.append(source_rows + 1)
        count += 1
        counts[row[column]] += 1
        if anchor is not None and row != anchor:
            differing.update(
                i for i in range(max(len(row), len(anchor)))
                if i >= len(row) or i >= len(anchor) or row[i] != anchor[i]
            )
    result = {
        "format": fmt,
        "columns": header,
        "rows": rows,
        "row_numbers": numbers,
        "offset": offset,
        "total_rows": count,
        "next_offset": offset + limit if offset + limit < count else None,
    }
    if anchor is not None:
        result["differing_columns"] = sorted(differing)
    else:
        result["lookup"] = {
            "column": header[column],
            "counts": counts,
            "source_rows": source_rows,
            "missing_cells": missing_cells,
        }
    return result


def download_link(research_id, file_id, *, citation=False):
    """The fragment selects a browser download instead of opening an evidence trace."""
    path = f"/api/researches/{research_id}/files/{file_id}/download"
    return path if citation else path + "#download"


def read_content(
    service, owner, research_id, file_id, offset=0, limit=30, page=1, sheet=None, *,
    match_row=None, match_column=None, lookup_column: str | None = None,
    lookup_values: list[str] | None = None, expected_sha256: str | None = None,
):
    if offset < 0 or not 1 <= limit <= 200 or page < 1:
        raise InvalidInputError("读取位置或分页大小无效。")
    item, data = verified_original(service, owner, research_id, file_id)
    from grammosaic.research.code_images import classify_upload

    classify_upload(data, item["filename"], for_script=False)
    if expected_sha256 is not None and item["sha256"] != expected_sha256:
        raise ConflictError("原上传文件与指定版本不一致，无法确认来源。")
    try:
        if lookup_column is not None or lookup_values is not None:
            fmt = delimited_format(item["filename"], item["media_type"])
            if fmt not in {"csv", "tsv"} or sheet is not None or page != 1:
                raise InvalidInputError("按值查找需要 CSV 或 TSV 原表。")
            if match_row is not None or match_column is not None:
                raise InvalidInputError("按值查找与按所选单元格比较不能同时使用。")
            value = _matching_rows(
                data, fmt, offset, limit, column=lookup_column, values=lookup_values
            )
        elif match_row is not None or match_column is not None:
            value = _compare_rows(data, item, match_row, match_column, offset, limit)
        else:
            value = _content(data, item["filename"], offset, limit, page, sheet)
    except PREVIEW_ERRORS as error:
        raise InvalidInputError(
            "文件预览无法读取；原文件仍已保存，可下载或交给代码读取。" + str(error)
        ) from error
    source = {
        "title": item["filename"],
        "upload_id": item["id"],
        **({"archive": item["archive"]} if item.get("archive") else {}),
        "sha256": item["sha256"],
        "purpose": item["purpose"],
        "source_type": "public_download" if item.get("public_source") else "user_uploaded_file",
        **({"public_source": item["public_source"]} if item.get("public_source") else {}),
        "url": download_link(research_id, file_id, citation=True),
        "download_url": download_link(research_id, file_id),
    }
    if value.get("page") is not None:
        source.update(page_start=value["page"], page_end=value["page"])
    else:
        if value["format"] in {"text", "docx"}:
            # A blank final line of a selected page still occupies one source line.
            count = min(limit, max(0, value["total_rows"] - offset))
        elif "rows" in value:
            count = len(value["rows"])
        else:
            count = len(value.get("text", "").splitlines())
        source.update(offset=offset, count=count, sheet=value.get("sheet"))
        if "row_numbers" in value:
            source["row_citation"] = {
                "header_row": 1,
                "rows": value["row_numbers"],
                "url_template": f"{source['url']}#row=N",
            }
        elif value["format"] in {"csv", "tsv"} and count:
            # The reader and the parser count logical rows, including one
            # header. A quoted newline does not create another row.
            first = offset + 2
            source["row_citation"] = {
                "header_row": 1,
                "first_row": first,
                "last_row": first + count - 1,
                **(
                    {"url": f"{source['url']}#row={first}"}
                    if count == 1
                    else {"url_template": f"{source['url']}#row=N"}
                ),
            }
        if value["format"] in {"text", "docx"}:
            source.update(line_start=offset + 1, line_end=offset + count)
    return {"file": item, "source": source, **value}


def _save_bytes(root, identity, data, targets):
    target = root / identity
    target.mkdir()
    targets.append(target)
    (target / "original").write_bytes(data)
    (target / "original").chmod(0o444)


def _register_original(root, name, data, purpose, archive, targets, public_source=None):
    from grammosaic.research.workspace import now

    filename = Path(name).name
    extension = Path(filename).suffix.lower()
    if purpose == "auto":
        purpose = (
            "literature" if extension in {".docx", ".pdf", ".png", ".jpg", ".jpeg"} else "data"
        )
    error = None
    table_count = None
    media_type = "text/plain" if extension == ".bib" else MEDIA_TYPES[extension]
    try:
        # Registration only checks readability and table metadata. It never serves a page.
        preview = _content(data, filename, 0, 1, 1, inspect_layout=False)
        if extension in DELIMITED_FORMATS and preview["format"] == "text":
            media_type = "text/plain"
        table_count = len(preview.get("table_declarations", [])) or None
    except PREVIEW_ERRORS as exc:
        error = "无法自动预览；原文件已保存，可下载或交给代码读取。" + str(exc)
    item = ResearchFile(
        id=uuid4().hex,
        filename=filename,
        purpose=purpose,
        media_type=media_type,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        created_at=now(),
        readable=error is None,
        read_error=error,
        declared_tables=table_count,
        archive=ArchiveMember(**archive, path=name) if archive else None,
        public_source=public_source,
    )
    _save_bytes(root, item.id, data, targets)
    return item.model_dump(mode="json")


def save_upload(
    service, owner, research_id, staged, filename, purpose, operation_id, *, archive=False,
    public_urls=None, task_context=None,
):
    """Commit all selected originals and one idempotent receipt in one research revision."""
    validate_upload(filename, purpose, operation_id, archive=archive)
    if not 0 < staged.seek(0, io.SEEK_END) <= MAX_FILE_SIZE:
        raise InvalidInputError("文件不能为空，且不能超过 50 MiB。")
    staged.seek(0)
    with writing(service, research_id, "uploads", owner=owner):
        return _save_upload(
            service, owner, research_id, staged, filename, purpose, operation_id, archive=archive,
            public_urls=public_urls, task_context=task_context,
        )


def _save_upload(
    service, owner, research_id, staged, filename, purpose, operation_id, *, archive,
    public_urls, task_context,
):
    from grammosaic.app.storage import ReceiptRecord
    from grammosaic.research.operation_receipts import read_receipt, request_digest
    from grammosaic.research.upload_jobs import is_literature_pdf
    from grammosaic.research.workspace import now

    digest = hashlib.file_digest(staged, "sha256").hexdigest()
    staged.seek(0)
    public_source = None
    if public_urls:
        if not task_context or purpose != "data":
            raise InvalidInputError("公开数据导入需要有效的研究任务。")
        public_source = PublicSource(
            url=public_urls[0], final_url=public_urls[1], size=staged.seek(0, io.SEEK_END),
            archive_file_id=uuid4().hex if archive else None,
        )
        staged.seek(0)
    key = "archive" if archive else "file"
    request_hash = request_digest(
        "upload_archive" if archive else "upload_file",
        research_id,
        None,
        {"filename": filename, "purpose": purpose, "sha256": digest,
         **({"url": public_source.url} if public_source else {})},
    )
    with service.database.session() as session:
        previous = read_receipt(session, owner, operation_id, request_hash)
        if previous is not None:
            return previous[key]

    root = private_directory(service.config.runtime_root, "uploads", research_id)
    targets, prepare, skipped = [], [], []
    # One owned operation registers exactly one batch. Member IDs remain server-generated.
    origin = {"id": operation_id, "filename": filename, "sha256": digest} if archive else None
    # Keep the exact downloaded ZIP. Do not run remote scripts, start document
    # preparation or interpret nested archives when importing a dataset.
    formats = {*DELIMITED_FORMATS, ".json", ".txt", ".md", ".bib"} if public_source else MEDIA_TYPES
    incoming = (
        archives.members(staged, formats, MAX_FILE_SIZE, skipped)
        if archive
        else [(filename, staged.read())]
    )
    committed = False
    try:
        items = [
            _register_original(root, name, data, purpose, origin, targets, public_source)
            for name, data in incoming
        ]
        if archive:
            for item in items:
                item["archive"]["skipped_count"] = len(skipped)
            if public_source:
                staged.seek(0)
                _save_bytes(root, public_source.archive_file_id, staged.read(), targets)
        value = {"files": items, "skipped": skipped} if archive else items[0]
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            record = service.owned(session, owner, research_id)
            if public_source:
                service.check_task(session, research_id, task_context)
                if not service.config.web_available or not record.payload.get("web_search_enabled"):
                    from grammosaic.errors import InvalidAuthorizationError

                    raise InvalidAuthorizationError("本研究已关闭联网，未保存公开数据。")
            previous = read_receipt(session, owner, operation_id, request_hash)
            if previous is not None:
                return previous[key]
            allowed = service.config.web_available and record.payload.get("web_search_enabled")
            for item, target in zip(items, targets[:len(items)], strict=True):
                if is_literature_pdf(item):
                    (target / "prepare").write_text("registry" if allowed else "local")
                    prepare.append(target)
            record.payload = {**record.payload, "files": [*record.payload.get("files", []), *items]}
            record.version += 1
            record.updated_at = now()
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=operation_id,
                    request_hash=request_hash,
                    result={"research_id": research_id, key: value},
                )
            )
            session.commit()
            committed = True
        if getattr(service, "upload_preparation", None):
            for target in prepare:
                service.upload_preparation.schedule(target)
        return value
    finally:
        if not committed:
            for target in targets:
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
    if not upload_jobs.is_literature_pdf(item):
        raise InvalidInputError("请选择本研究上传的参考文献 PDF。")
    if view not in {"status", "contents", "search", "passage"}:
        raise InvalidInputError("未知文献读法。")
    if view == "search" and (not (query or "").strip() or offset < 0 or not 1 <= limit <= 200):
        raise InvalidInputError("请提供文内搜索词及有效的分页位置。")
    if view == "passage" and not passage_id:
        raise InvalidInputError("请选择已返回的原文段落。")
    directory = path.parent
    if not upload_jobs.original_matches(directory, item):
        raise ConflictError("原上传文件与登记内容不一致，无法确认来源。")
    state = upload_jobs.load(directory, "text")
    meta = upload_jobs.load(directory, "metadata")
    worker = getattr(service, "upload_preparation", None)
    if worker and "pending" in (state["status"], meta["status"]):
        worker.schedule(directory)
    if view != "status":
        meta.pop("metadata_provenance", None)
        gaps = state.pop("visual_gap_pages", None)
        if gaps and view == "search":
            state["visual_gap_page_count"] = len(gaps)
    url = f"/api/researches/{research_id}/files/{file_id}/original"
    source = {
        "source_type": "user_uploaded_file",
        "purpose": "literature",
        "upload_id": file_id,
        **({"archive": item["archive"]} if item.get("archive") else {}),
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
    if view == "status" or state["status"] not in upload_jobs.PREPARED:
        return result
    index = directory / "passages.sqlite3"
    try:
        if view == "contents":
            return {**result, **upload_text.contents(index)}
        if view == "search":
            return {**result, **upload_text.search_page(index, query, offset, limit)}
        block = upload_text.passage(index, passage_id)
    except sqlite3.Error as error:
        # The index can disappear between its version check and the actual read.
        if worker:
            worker.schedule(directory)
        raise ConflictError("PDF 正文索引暂时无法读取，请稍后重试。") from error
    if not block:
        raise NotFoundError("此文献没有对应段落。")
    page = block["page"]
    source.update(page_start=page, page_end=page, passage_id=passage_id, url=f"{url}#page={page}")
    return {
        **result,
        "page": page,
        "text": block["text"],
        "passage": block,
        **({"visual_gap": True} if block.get("visual_gap") else {}),
    }
