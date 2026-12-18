"""On-demand acquisition of public source text, separate from search and generation."""

import asyncio
import hashlib
import ipaddress
import socket
from contextlib import suppress
from urllib.parse import urldefrag

import httpx
from pydantic import Field

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model


class Fetch(Model):
    url: str = Field(min_length=1, max_length=8192)
    refresh: bool = Field(
        default=False, description="Fetch a new edition only when checking for changes."
    )


def _endpoint(url):
    # Connect to a validated address, retaining the original HTTP host and TLS name.
    # A new redirect must pass the same check. No environment proxies or credentials.
    if (
        url.scheme not in {"http", "https"}
        or url.port
        or url.userinfo
        or "." not in url.host
        or "%" in url.host
        or url.host.endswith((".local", ".localhost", ".internal"))
    ):
        raise ToolFailure(
            "invalid_input", "Use a public HTTP(S) URL without credentials or custom ports."
        )
    addresses = [
        ipaddress.ip_address(row[4][0])
        for row in socket.getaddrinfo(
            url.host, 443 if url.scheme == "https" else 80, type=socket.SOCK_STREAM
        )
    ]
    if not addresses or any(
        not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "ipv4_mapped", None)
        for ip in addresses
    ):
        raise ToolFailure("invalid_input", "Only public web resources are available.")
    return url.copy_with(host=str(min(addresses, key=lambda ip: ip.version)))


def download(address, *, cancelled=None):
    """Called off the decision loop. Close an idle HTTP stream when its owner stops."""
    try:
        return asyncio.run(_download(address, cancelled))
    except (OSError, httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeError) as exc:
        raise ToolFailure(
            "page_unavailable", "Could not retrieve this public source. No text saved."
        ) from exc


async def _download(address, cancelled):
    async with asyncio.timeout(45):
        transfer = asyncio.create_task(_transfer(address, cancelled))
        try:
            while not transfer.done():
                if cancelled is not None and cancelled.is_set():
                    raise ToolFailure("cancelled", "Stopped before the page was acquired")
                await asyncio.wait({transfer}, timeout=0.1)
            return transfer.result()
        finally:
            if not transfer.done():
                transfer.cancel()
                await asyncio.gather(transfer, return_exceptions=True)


async def _transfer(address, cancelled):
    async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
        url = httpx.URL(urldefrag(address).url)
        for _ in range(6):
            endpoint = await asyncio.to_thread(_endpoint, url)
            if cancelled is not None and cancelled.is_set():
                raise ToolFailure("cancelled", "Stopped before connecting to the page")
            async with client.stream(
                "GET",
                endpoint,
                headers={"Host": url.netloc.decode("ascii"), "Accept-Encoding": "identity"},
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            ) as response:
                if response.has_redirect_location:
                    url = url.join(response.headers["location"])
                    continue
                if (
                    response.status_code != 200
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise ToolFailure(
                        "page_unavailable",
                        f"Cannot save source text (HTTP {response.status_code}).",
                    )
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > 50 * 1024**2:
                        raise ToolFailure(
                            "page_unavailable",
                            "Page exceeds transfer limits. No partial copy saved.",
                        )
                    body.extend(chunk)
                return str(url), response.headers.get("content-type", ""), bytes(body)
    raise ToolFailure("page_unavailable", "Too many redirects. No text saved.")


def _pdf(body):
    import pymupdf

    passages, locations, empty = [], [], []
    try:
        with pymupdf.open(stream=body, filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass:
                raise ValueError("Unreadable PDF")
            # Bookmarks in conference volumes may point to the preceding abstract.
            # Identify a block by the physical page and its coordinates.
            for page in document:
                number = page.number + 1
                count = len(passages)
                for x0, y0, x1, y1, text, block, kind in page.get_text(
                    "blocks",
                    flags=pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_IMAGES,
                    sort=True,
                ):
                    if kind or not text.strip():
                        continue
                    passages.append(text)
                    locations.append({"page": number, "block": block, "bbox": [x0, y0, x1, y1]})
                if len(passages) == count:
                    empty.append(number)
            return {
                "format": "pdf",
                "title": (document.metadata or {}).get("title") or "",
                "passages": passages,
                "locations": locations,
                "page_count": len(document),
                "missing_text_pages": empty,
            }
    except (ValueError, RuntimeError, pymupdf.FileDataError) as exc:
        raise ToolFailure("page_unavailable", "No readable text PDF was obtained.") from exc


def _html(body, content_type):
    from email.message import Message

    from bs4 import BeautifulSoup

    headers = Message()
    headers["Content-Type"] = content_type
    encoding = headers.get_content_charset()
    if not encoding:
        # Otherwise let the parser use the document's declared encoding.
        with suppress(UnicodeDecodeError):
            body = body.decode("utf-8-sig")
    soup = BeautifulSoup(body, "html.parser", from_encoding=encoding)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for node in soup.select("script,style,noscript,template,head,svg,title"):
        node.decompose()
    passages, locations, path, buffer = [], [], [], []

    def flush(location=None):
        if text := "".join(buffer).strip():
            passages.append(text + "\n")
            locations.append({"section_path": path, **(location or {})})
        buffer.clear()

    from bs4.element import Comment, NavigableString

    def visit(node):
        nonlocal path
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            buffer.append(str(node))
            return
        if node.name == "br":
            buffer.append("\n")
            return
        if node.name == "table":
            flush()
            caption = node.caption.get_text(" ", strip=True) if node.caption else ""
            label = caption or node.get("id") or f"Table {len(tables) + 1}"
            tables.append(label)
            if caption:
                buffer.append(caption + "\n")
            for row in node.find_all("tr"):
                buffer.append(
                    "\t".join(c.get_text(" ", strip=True) for c in row.find_all(["th", "td"]))
                    + "\n"
                )
            flush({"table": label})
            return
        if node.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            flush()
            heading = node.get_text(" ", strip=True)
            path = path[: int(node.name[1]) - 1] + [heading]
            buffer.append(heading)
            flush({"heading": heading})
            return
        block = node.name in {
            "div",
            "article",
            "p",
            "li",
            "section",
            "blockquote",
            "pre",
            "dt",
            "dd",
        }
        if block:
            flush()
        for child in node.children:
            visit(child)
        if block:
            flush()

    tables = []
    visit(soup.body or soup)
    flush()
    return {"format": "html", "title": title, "passages": passages, "locations": locations}


def acquire(address, *, cancelled=None):
    final, mime, body = download(address, cancelled=cancelled)
    if cancelled is not None and cancelled.is_set():
        raise ToolFailure("cancelled", "Stopped before reading the downloaded page")
    kind = mime.partition(";")[0].lower().strip()
    if body.startswith(b"%PDF-") or kind == "application/pdf":
        page = _pdf(body)
    elif kind in {"text/html", "application/xhtml+xml"}:
        page = _html(body, mime)
    else:
        raise ToolFailure(
            "page_unavailable", "Choose a public HTML page or PDF with embedded text."
        )
    if not page["passages"]:
        raise ToolFailure(
            "not_found", "No readable source text. Image-only pages were not transcribed."
        )
    title_only = len(page["passages"]) == 1 and (
        page["passages"][0].strip() == page["title"].strip() or page["locations"][0].get("heading")
    )
    return {
        "value": {
            **page,
            "url": address,
            "final_url": final,
            "sha256": hashlib.sha256(body).hexdigest(),
            "reading_scope": "title_only" if title_only else "returned_page_text",
        }
    }
