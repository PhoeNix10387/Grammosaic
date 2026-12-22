"""On-demand acquisition of public source text, separate from search and generation."""

import asyncio
import hashlib
import ipaddress
import os
import socket
import threading
from contextlib import suppress
from urllib.parse import urldefrag

import httpcore
import httpx
from pydantic import Field

from grammosaic.assistant.retrieval_metrics import stage
from grammosaic.assistant.tools.handlers.public_proxy import (
    PublicProxyTransport,
    PublicSiteTLSFailure,
)
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model

_MAX_BYTES = 50 * 1024**2
_REQUEST_SECONDS = 45
# Extend only for complete increments actually read, never a declared length.
_BYTES_PER_EXTRA_SECOND = 256 * 1024
_PDF_READ = threading.Lock()


class PageUnavailable(ToolFailure):
    """No usable reading. Keep the failure class distinct from a search result."""

    def __init__(self, reason, message):
        super().__init__("page_unavailable", message)
        self.reason = reason


class Fetch(Model):
    url: str = Field(min_length=1, max_length=8192)
    refresh: bool = Field(
        default=False, description="Fetch a new edition only when checking for changes."
    )


def _endpoint(url):
    # Connect to a validated address, retaining the original HTTP host and TLS name.
    # Apply this to every redirect before opening either a direct or a proxied connection.
    host = url.host.rstrip(".")
    if (
        url.scheme not in {"http", "https"}
        or url.port is not None
        or url.userinfo
        or "." not in host
        or "%" in url.host
        or host.endswith((".local", ".localhost", ".internal"))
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
    except (TimeoutError, httpx.TimeoutException, httpcore.TimeoutException) as exc:
        raise PageUnavailable(
            "timeout",
            "Source timed out. No text saved. Try a library copy or another public edition."
        ) from exc
    except PublicSiteTLSFailure:
        raise PageUnavailable(
            "site_tls", "The site TLS connection failed after opening the proxy tunnel. "
            "No text saved. Try the library or a different public edition."
        ) from None
    except httpx.ProxyError:
        raise PageUnavailable(
            "proxy", "The project proxy could not open the page. No text saved."
        ) from None
    except (
        OSError, httpx.HTTPError, httpx.InvalidURL, ValueError,
        httpcore.NetworkError, httpcore.ProtocolError,
    ) as exc:
        raise PageUnavailable(
            "connection", "Could not reach the source. No text saved. Check the address or "
            "locate the same work in the library or at another public source."
        ) from exc


async def _download(address, cancelled):
    async with asyncio.timeout(_REQUEST_SECONDS) as deadline:
        transfer = asyncio.create_task(_transfer(address, cancelled, deadline))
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


async def _transfer(address, cancelled, deadline):
    proxy = os.environ.get("GRAMMOSAIC_CODEX_PROXY_URL", "").strip()
    url = httpx.URL(urldefrag(address).url)
    for _ in range(6):
        with stage("web_address"):
            endpoint = await asyncio.to_thread(_endpoint, url)
        if cancelled is not None and cancelled.is_set():
            raise ToolFailure("cancelled", "Stopped before connecting to the page")
        # Domains sharing an IP must not share TLS sessions or cookies across redirects.
        transport = PublicProxyTransport(proxy) if proxy else None
        async with (
            httpx.AsyncClient(transport=transport, trust_env=False, timeout=15) as client,
            client.stream(
                "GET",
                endpoint,
                headers={"Host": url.netloc.decode("ascii"), "Accept-Encoding": "identity"},
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            ) as response,
        ):
            if response.has_redirect_location:
                url = url.join(response.headers["location"])
                continue
            if response.status_code != 200:
                raise PageUnavailable(
                    f"http_{response.status_code}",
                    f"HTTP {response.status_code}. No text saved. Look for the work by title "
                    "or DOI in the library or an accessible repository.",
                )
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise PageUnavailable(
                    "encoding", "Unsupported content encoding. Use an HTML or text PDF copy."
                )
            def too_large():
                return PageUnavailable(
                    "transfer_limit", "Source exceeds the transfer limit. No text saved. "
                    "Look for the relevant chapter, a smaller edition or a library copy."
                )

            length = response.headers.get("content-length", "")
            if length.isdecimal() and int(length) > _MAX_BYTES:
                raise too_large()
            body = bytearray()
            initial = deadline.when()
            credited = 0
            with stage("web_body"):
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > _MAX_BYTES:
                        raise too_large()
                    body.extend(chunk)
                    elapsed_credit = len(body) // _BYTES_PER_EXTRA_SECOND
                    if elapsed_credit > credited and not deadline.expired():
                        credited = elapsed_credit
                        deadline.reschedule(initial + credited)
            return str(url), response.headers.get("content-type", ""), bytes(body)
    raise PageUnavailable("redirects", "Too many redirects. Locate a direct public edition.")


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
        raise PageUnavailable(
            "unreadable_pdf", "No readable text PDF. Try an HTML or library edition."
        ) from exc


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
    abstract = soup.find("meta", attrs={"name": "citation_abstract"})
    abstract_text = (abstract.get("content") or "").strip() if abstract else ""
    for node in soup.select("script,style,noscript,template,head,svg,title"):
        node.decompose()
    passages, locations, headings, buffer = [], [], [], []
    in_abstract = False

    def flush(location=None):
        if text := "".join(buffer).strip():
            passages.append(text + "\n")
            path = [heading for _, heading in headings]
            place = {"section_path": path, **(location or {})}
            if in_abstract or any(
                name.strip(" .:：").casefold() in {"abstract", "摘要"} for name in path
            ):
                place["part"] = "abstract"
            locations.append(place)
        buffer.clear()

    from bs4.element import Comment, NavigableString

    def visit(node):
        nonlocal headings, in_abstract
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
            level = int(node.name[1])
            headings = [(n, h) for n, h in headings if n < level] + [(level, heading)]
            buffer.append(heading)
            flush({"heading": heading})
            return
        marked = (
            node.get("role") == "doc-abstract" or node.get("itemprop") == "abstract"
            or node.name == "abstract" or node.get("id") == "abstract"
            or "abstract" in (node.get("class") or [])
        )
        block = marked or node.name in {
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
        previous, previous_headings = in_abstract, headings
        in_abstract = previous or marked
        for child in node.children:
            visit(child)
        if block:
            flush()
        in_abstract = previous
        if marked:
            headings = previous_headings

    tables = []
    visit(soup.body or soup)
    flush()
    if abstract_text and not any(
        not place.get("heading") and text.strip() != title
        for text, place in zip(passages, locations, strict=True)
    ):
        passages.append(abstract_text)
        locations.append({"part": "abstract", "metadata": "citation_abstract"})
    return {"format": "html", "title": title, "passages": passages, "locations": locations}


def acquire(address, *, cancelled=None):
    with stage("web_transfer"):
        final, mime, body = download(address, cancelled=cancelled)
    if cancelled is not None and cancelled.is_set():
        raise ToolFailure("cancelled", "Stopped before reading the downloaded page")
    kind = mime.partition(";")[0].lower().strip()
    if body.startswith(b"%PDF-") or kind == "application/pdf":
        # Network transfers can overlap. Keep the PDF parser single-threaded.
        with _PDF_READ:
            if cancelled is not None and cancelled.is_set():
                raise ToolFailure("cancelled", "Stopped before reading the PDF")
            with stage("web_parse"):
                page = _pdf(body)
    elif kind in {"text/html", "application/xhtml+xml"}:
        with stage("web_parse"):
            page = _html(body, mime)
    else:
        raise PageUnavailable(
            "content_type", "Unsupported format. Choose a public HTML page or a PDF with "
            "embedded text. A dataset or download link is not source wording."
        )
    if not page["passages"]:
        raise ToolFailure(
            "not_found", "No readable source text. Image-only pages were not transcribed."
        )
    body_parts = [
        location.get("part")
        for text, location in zip(page["passages"], page["locations"], strict=True)
        if not location.get("heading") and text.strip() != page["title"].strip()
    ]
    scope = "returned_page_text"
    if not body_parts:
        scope = "title_only"
    elif all(part == "abstract" for part in body_parts):
        scope = "abstract_only"
    return {
        "value": {
            **page,
            "url": address,
            "final_url": final,
            "sha256": hashlib.sha256(body).hexdigest(),
            "reading_scope": scope,
        }
    }
