"""Save public datasets through the same owned originals as local research files."""

import csv
import io
import json
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import unquote, urldefrag, urlsplit

import httpx
from pydantic import Field

from grammosaic.assistant.retrieval_metrics import stage
from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.data.sources.record_files import DELIMITED_FORMATS, delimited_start, text_encoding
from grammosaic.platform.contracts import Model
from grammosaic.research import files
from grammosaic.research.code_inputs import upload_mount

_FORMATS = {
    "text/csv": ".csv",
    "application/csv": ".csv",
    "text/tab-separated-values": ".tsv",
    "application/json": ".json",
    "application/ld+json": ".json",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
}
_SUFFIXES = {*_FORMATS.values(), *DELIMITED_FORMATS}


class ImportData(Model):
    url: str = Field(min_length=1, max_length=8192, description="Direct public HTTPS dataset URL.")
    filename: str | None = Field(
        default=None,
        min_length=1,
        max_length=240,
        description="Optional local basename including the actual extension. No path.",
    )
    refresh: bool = Field(default=False, description="Explicitly retrieve a new source revision.")
    operation_id: str = Field(min_length=8, max_length=80)


def _unsupported(message):
    return public_text.PageUnavailable("content_type", message)


def _filename(address, final, mime, data, requested):
    kind = mime.partition(";")[0].strip().lower()
    if kind in {"text/html", "application/xhtml+xml"}:
        raise _unsupported(
            "Received a web page, not a dataset. Inspect the landing page with web.fetch "
            "or locate a direct download link. No file saved."
        )
    if not data:
        raise _unsupported("Empty response. No file saved.")
    names = [unquote(urlsplit(url).path.rsplit("/", 1)[-1]) for url in (address, final)]
    inferred = next((n for n in names if PurePosixPath(n).suffix.lower() in _SUFFIXES), "")
    ext = _FORMATS.get(kind)
    if kind.endswith("+json"):
        ext = ".json"
    if not ext and kind not in {
        "",
        "text/plain",
        "application/octet-stream",
        "application/force-download",
    }:
        raise _unsupported("Use a direct CSV, TSV, JSON or ZIP link. No file saved.")
    if not ext and data.startswith(b"PK\x03\x04"):
        ext = ".zip"
    name = requested or inferred or ("dataset" + ext if ext else "")
    suffix = PurePosixPath(name).suffix.lower()
    if (
        suffix not in _SUFFIXES
        or (ext and ext != suffix and not (ext == ".tsv" and suffix == ".tab"))
        or any(unicodedata.category(c) in {"Cc", "Cf"} for c in name)
    ):
        raise _unsupported(
            "Use a safe filename matching the downloaded CSV, TSV, JSON or ZIP. No file saved."
        )
    if suffix == ".zip":
        if not data.startswith(b"PK\x03\x04"):
            raise _unsupported("The response is not a ZIP archive. No file saved.")
    else:
        try:
            if suffix == ".json":
                if not isinstance(json.loads(data), (dict, list)):
                    raise ValueError
            else:
                first, has_notes = delimited_start(data, DELIMITED_FORMATS[suffix])
                if has_notes:
                    text = data.decode(text_encoding(data))
                    if "\x00" in text or text.lstrip().startswith(("<", "{", "[")):
                        raise ValueError
                elif (
                    not any(field.strip() for field in first)
                    or (len(first) <= 1 and not ext)
                    or first[0].lstrip().startswith(("<", "{", "["))
                    or any("\x00" in field for field in first)
                ):
                    raise ValueError
        except (ValueError, csv.Error, RecursionError) as exc:
            raise _unsupported(
                "The response does not match the requested data format. "
                "Check for an error page or a different delimiter. No file saved."
            ) from exc
    return name


def _receipt(research_id, items, *, reused):
    item = items[0]
    source, archive = item["public_source"], item.get("archive")
    original = archive or item
    identity = source["archive_file_id"] if archive else item["id"]
    value = {
        "reused": reused,
        "filename": original["filename"],
        "sha256": original["sha256"],
        "size": source["size"],
        "url": source["url"],
        "final_url": source["final_url"],
        "download_url": files.download_link(research_id, identity),
    }
    if archive:
        value.update(
            imported_count=len(items),
            skipped_count=archive["skipped_count"],
            read={"tool": "research.files", "arguments": {"archive_id": archive["id"]}},
            manifests=[
                {"path": row["archive"]["path"], "file_id": row["id"]}
                for row in items
                if row.get("declared_tables")
            ],
        )
    else:
        value.update(
            read={"tool": "research.files", "arguments": {"file_id": item["id"]}},
            complete_file=upload_mount(item),
            readable=item["readable"],
            purpose="data",
        )
        if item["media_type"] == "text/plain":
            value["reading"] = (
                "Leading text precedes delimited records. Inspect original lines with read "
                "before selecting a header. The complete_file contains every byte."
            )
    return {"value": value}


def import_data(host, ctx, args):
    if ctx.task_id is None or ctx.task_generation is None:
        raise ToolFailure("invalid_input", "Import requires a durable task.")
    try:
        address = urldefrag(args.url.strip()).url
    except ValueError:
        raise ToolFailure("invalid_input", "Use a valid public HTTPS dataset URL.") from None
    study = (host.service, ctx.owner, ctx.research_id)
    if not args.refresh:
        previous = [
            item
            for item in files.list_files(*study)
            if (item.get("public_source") or {}).get("url") == address
        ]
        if previous:
            latest = previous[-1]
            batch = latest.get("archive")
            if batch:
                items = [
                    row for row in previous if (row.get("archive") or {}).get("id") == batch["id"]
                ]
            else:
                items = [latest]
            # Never advertise an altered or missing original as a successful import.
            identity = latest["public_source"].get("archive_file_id") or latest["id"]
            files.verified_original(*study, identity, include_archive=True)
            return _receipt(ctx.research_id, items, reused=True)
    with stage("web_transfer"):
        final, mime, body = public_text.download(
            address, cancelled=ctx.cancelled, require_https=True
        )
    host.check(ctx)
    name = _filename(address, final, mime, body, args.filename)
    archive = name.lower().endswith(".zip")
    # Redirects to object stores can include short-lived signed parameters.
    resolved = (
        str(httpx.URL(final).copy_with(query=None, fragment=None)) if final != address else address
    )
    with stage("web_store"):
        saved = files.save_upload(
            *study,
            io.BytesIO(body),
            name,
            "data",
            args.operation_id,
            archive=archive,
            public_urls=(address, resolved),
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
    ctx.research = host.service.assistant_state(ctx.owner, ctx.research_id)
    return _receipt(ctx.research_id, saved["files"] if archive else [saved], reused=False)
