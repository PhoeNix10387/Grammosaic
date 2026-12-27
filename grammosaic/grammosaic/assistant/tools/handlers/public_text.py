"""On-demand acquisition of public source text, separate from search and generation."""

import asyncio
import hashlib
import ipaddress
import json
import os
import socket
import threading
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from urllib.parse import urldefrag, urljoin, urlsplit

import httpcore
import httpx
from pydantic import Field

from grammosaic.assistant.retrieval_metrics import stage
from grammosaic.assistant.tools.handlers.public_links import link_kind
from grammosaic.assistant.tools.handlers.public_proxy import (
    PublicProxyTransport,
    PublicSiteTLSFailure,
    handshake_failure,
)
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model
from grammosaic.research.passages import verification_only, verification_title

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


def download(address, *, cancelled=None, require_https=False):
    """Called off the decision loop. Close an idle HTTP stream when its owner stops."""
    try:
        return asyncio.run(_download(address, cancelled, require_https=require_https))
    except (TimeoutError, httpx.TimeoutException, httpcore.TimeoutException) as exc:
        raise PageUnavailable(
            "timeout",
            "Source timed out. No text saved. Try a library copy or another public edition."
        ) from exc
    except PublicSiteTLSFailure as exc:
        if handshake_failure(exc.__cause__) == "certificate":
            raise PageUnavailable(
                "site_certificate", "Site certificate verification failed. No content saved."
            ) from None
        raise PageUnavailable(
            "site_tls", "The site TLS connection failed after opening the proxy tunnel. "
            "No content saved. Try the library or a different public edition."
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


async def _download(address, cancelled, *, require_https=False):
    async with asyncio.timeout(_REQUEST_SECONDS) as deadline:
        transfer = asyncio.create_task(
            _transfer(address, cancelled, deadline, require_https=require_https)
        )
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


@asynccontextmanager
async def _response(url, endpoint, cancelled):
    # A new client per hop isolates cookies and TLS sessions, even on shared IPs.
    # Only CONNECT has been sent when the site's handshake fails inside the tunnel.
    async with AsyncExitStack() as stack:
        async def open_stream(transport):
            client = await stack.enter_async_context(
                httpx.AsyncClient(transport=transport, trust_env=False, timeout=15)
            )
            return await stack.enter_async_context(client.stream(
                "GET",
                endpoint,
                headers={"Host": url.netloc.decode("ascii"), "Accept-Encoding": "identity"},
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            ))

        proxy = os.environ.get("GRAMMOSAIC_CODEX_PROXY_URL", "").strip()
        try:
            response = await open_stream(PublicProxyTransport(proxy) if proxy else None)
        except PublicSiteTLSFailure as exc:
            if not (
                proxy and url.scheme == "https" and exc.interrupted
                and os.environ.get("GRAMMOSAIC_WEB_TLS_RETRY") == "direct"
            ):
                raise
            await stack.aclose()
            if cancelled is not None and cancelled.is_set():
                raise ToolFailure("cancelled", "Stopped before reconnecting") from None
            # Reuse the exact pinned address and TLS name, inside the original deadline.
            try:
                with stage("web_direct_retry"):
                    response = await open_stream(None)
            except httpx.ConnectError as failure:
                reason = handshake_failure(failure)
                if reason == "certificate":
                    raise PageUnavailable(
                        "site_certificate",
                        "Site certificate verification failed. No content saved.",
                    ) from None
                if reason:
                    raise PageUnavailable(
                        "site_tls", "Site TLS failed both via the proxy and directly. "
                        "No content saved. Try another public edition."
                    ) from None
                raise
        yield response


async def _transfer(address, cancelled, deadline, *, require_https=False):
    url = httpx.URL(urldefrag(address).url)
    for _ in range(6):
        if require_https and url.scheme != "https":
            raise ToolFailure("invalid_input", "Dataset downloads require HTTPS on every hop.")
        with stage("web_address"):
            endpoint = await asyncio.to_thread(_endpoint, url)
        if cancelled is not None and cancelled.is_set():
            raise ToolFailure("cancelled", "Stopped before connecting to the page")
        async with _response(url, endpoint, cancelled) as response:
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


def _verification_error():
    return PageUnavailable(
        "browser_challenge",
        "The site returned a browser verification page. No source text saved. "
        "Check the library or another public edition.",
    )


def _link(address, href):
    """Resolve an untrusted hint only. The downloader checks every actual destination."""
    if isinstance(href, dict):
        href = href.get("href")
    if isinstance(href, str) and href.strip():
        with suppress(ValueError):
            resolved = urljoin(address, href)
            location = urlsplit(resolved)
            if (
                location.scheme == "https" and location.hostname
                and location.username is None and location.password is None
                and location.port in (None, 443) and len(resolved) <= 8192
            ):
                return resolved
    return None


def _file_index(body, address):
    """Read file metadata from JSON:API and flat repository listings, not the files."""
    # Larger JSON inputs belong in the file store rather than a text receipt.
    if len(body) > 1024**2:
        return None
    try:
        text = body.decode("utf-8-sig")
        document = json.loads(text)
    except (ValueError, RecursionError):
        return None
    rows = document.get("data", document.get("files")) if isinstance(document, dict) else document
    if isinstance(rows, dict):
        # JSON:API represents a project linked to a file collection as a
        # single resource, and the collection itself as a list of resources.
        rows = [rows]
    if not isinstance(rows, list):
        return None
    entries = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        fields = row.get("attributes", row)
        if not isinstance(fields, dict):
            continue
        name = fields.get("name") or fields.get("key") or fields.get("title")
        if not isinstance(name, str) or not name.strip():
            continue
        links = row.get("links")
        download = _link(address, row.get("download_url") or (
            links.get("download") if isinstance(links, dict) else None
        ))
        if not download and fields.get("key") and isinstance(links, dict):
            download = _link(address, links.get("content") or links.get("self"))
        folder = row
        for key in ("relationships", "files", "links", "related"):
            folder = folder.get(key) if isinstance(folder, dict) else None
        children = _link(address, folder)
        if not children and row.get("type") == "dir":
            children = _link(address, row.get("url"))
        if children or download:
            kind = link_kind(download, name) if download else "data_links"
            entries.setdefault(kind, []).append({
                "name": name,
                **({"download": download} if download else {}),
                **({"listing": children} if children else {}),
            })
    if not entries:
        return None
    links = document.get("links") if isinstance(document, dict) else None
    next_page = _link(address, links.get("next")) if isinstance(links, dict) else None
    return {
        "format": "json", "title": "Repository file index", "metadata": text,
        "passages": [], "locations": [], **entries,
        **({"next_page": next_page} if next_page else {}),
    }


def _html(body, content_type, address=""):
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
    # HTTP 200 can contain only a browser verification shell. A title or brief
    # passage alone is insufficient to distinguish this from a real document.
    challenge = verification_title(title) and soup.find("script") is not None
    # Keep file addresses from navigation separately, never count the menu
    # or a standalone download button as retrieved article text.
    links = {}
    for tag in soup.select("a[href]"):
        if not tag.attrs:
            continue
        href = _link(address, tag.get("href"))
        if not href:
            continue
        label = tag.get_text(" ", strip=True)
        kind = link_kind(href, tag.get("download") or "")
        if kind == "external_links" and not tag.has_attr("download") and not urlsplit(
            href
        ).path.lower().endswith((".xlsx", ".xls", ".docx", ".rar", ".gz", ".7z")):
            continue
        links.setdefault(kind, {}).setdefault(href, tag.get("download") or label)
        # Preserve inline source wording and tables. Remove standalone controls.
        if not tag.find_parent(["td", "th"]) and not any(
            str(sibling).strip()
            for sibling in (tag.previous_sibling, tag.next_sibling)
            if isinstance(sibling, str)
        ):
            tag.decompose()
    for node in soup.select(
        "script,style,noscript,template,head,svg,title,nav,footer,"
        "[role=navigation],[role=banner],[role=contentinfo],[role=search],"
        "body > header:not(:has(.abstract, [role=doc-abstract], [itemprop=abstract], #abstract))"
    ):
        node.decompose()
    if challenge and (notice := soup.find(id="loading-error")) is not None:
        notice.decompose()
        if not abstract_text and not soup.get_text(strip=True):
            raise _verification_error()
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
    page = {"format": "html", "title": title, "passages": passages, "locations": locations}
    for kind, addresses in links.items():
        page[kind] = [{"name": label, "download": url} for url, label in addresses.items()]
    if verification_only(page):
        if not abstract_text:
            raise _verification_error()
        passages.clear()
        locations.clear()
    if abstract_text and not any(
        not place.get("heading") and text.strip() != title
        for text, place in zip(passages, locations, strict=True)
    ):
        passages.append(abstract_text)
        locations.append({"part": "abstract", "metadata": "citation_abstract"})
    return page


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
            page = _html(body, mime, final)
    elif (kind == "application/json" or kind.endswith("+json")) and (
        index := _file_index(body, final)
    ):
        page = index
    else:
        raise PageUnavailable(
            "content_type", "No readable page. Use web.import_data for public CSV, TSV, JSON "
            "or ZIP datasets. For wording use a public HTML page or text PDF."
        )
    has_links = any(page.get(k) for k in ("data_links", "reading_links", "external_links"))
    if not page["passages"] and page["format"] != "json" and not has_links:
        raise ToolFailure(
            "not_found", "No readable source text. Image-only pages were not transcribed."
        )
    body_parts = [
        location.get("part")
        for text, location in zip(page["passages"], page["locations"], strict=True)
        if not location.get("heading") and text.strip() != page["title"].strip()
    ]
    scope = "returned_page_text"
    if page["format"] == "json":
        scope = "repository_metadata"
    elif not body_parts:
        scope = "links_only" if has_links else "title_only"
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
