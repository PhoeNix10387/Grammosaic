"""On-demand acquisition of public source text, separate from search and generation."""

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import socket
import threading
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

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


def _check_access(allowed):
    if allowed is not None and not allowed():
        raise ToolFailure("invalid_authorization", "This request no longer permits access.")


def saved_pdf_bytes(artifact, *, allowed, cancelled=None):
    """Reopen an owner-scoped web receipt for page rendering, never a caller-supplied URL."""
    page = (artifact.get("data") or {}).get("value") or {}
    if (
        artifact.get("tool") != "web.fetch" or artifact.get("status") != "ok"
        or not isinstance(page, dict) or page.get("format") != "pdf"
        or not isinstance(page.get("url"), str) or not page["url"].strip()
        or not re.fullmatch("[0-9a-f]{64}", str(page.get("sha256", "")))
    ):
        raise ToolFailure("invalid_reference", "Select the original saved web PDF receipt.")
    if not callable(allowed):
        raise ToolFailure("invalid_authorization", "A current page access grant is required.")
    _check_access(allowed)
    with stage("web_transfer"):
        _, _, body = download(page["url"], cancelled=cancelled, allowed=allowed)
    if cancelled is not None and cancelled.is_set():
        raise ToolFailure("cancelled", "Stopped before opening the PDF")
    _check_access(allowed)
    if hashlib.sha256(body).hexdigest() != page["sha256"]:
        raise ToolFailure(
            "stale_version",
            "The downloaded PDF differs from the saved edition. Verify a fresh reading first.",
        )
    return body


def read_page_pdf(artifact, *, allowed, cancelled=None):
    """Expose the same transfer to the page reader without tool-layer exceptions."""
    from grammosaic.errors import (
        AssetUnavailableError,
        ConflictError,
        InvalidAuthorizationError,
        InvalidInputError,
        StaleVersionError,
    )

    try:
        return saved_pdf_bytes(artifact, allowed=allowed, cancelled=cancelled)
    except ToolFailure as error:
        if error.code == "invalid_authorization":
            raise InvalidAuthorizationError("当前未获准访问该网页。") from error
        if error.code == "stale_version":
            raise StaleVersionError("网页原件已变化，请重新核实版本。") from error
        if error.code == "invalid_reference":
            raise InvalidInputError("请选择已读取的网页 PDF 原件。") from error
        if error.code == "cancelled":
            raise ConflictError("已停止读取该页。") from error
        raise AssetUnavailableError("暂时无法重新取得该网页原件。") from error


def download(address, *, cancelled=None, require_https=False, allowed=None):
    """Called off the decision loop. Close an idle HTTP stream when its owner stops."""
    try:
        return asyncio.run(
            _download(address, cancelled, require_https=require_https, allowed=allowed)
        )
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


async def _download(address, cancelled, *, require_https=False, allowed=None):
    async with asyncio.timeout(_REQUEST_SECONDS) as deadline:
        transfer = asyncio.create_task(
            _transfer(address, cancelled, deadline, require_https=require_https, allowed=allowed)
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
async def _response(url, endpoint, cancelled, allowed=None):
    # A new client per hop isolates cookies and TLS sessions, even on shared IPs.
    # Only CONNECT has been sent when the site's handshake fails inside the tunnel.
    async with AsyncExitStack() as stack:
        async def open_stream(transport):
            _check_access(allowed)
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


async def _transfer(address, cancelled, deadline, *, require_https=False, allowed=None):
    url = httpx.URL(urldefrag(address).url)
    for hop in range(6):
        if hop:
            _check_access(allowed)
        if require_https and url.scheme != "https":
            raise ToolFailure("invalid_input", "Dataset downloads require HTTPS on every hop.")
        with stage("web_address"):
            endpoint = await asyncio.to_thread(_endpoint, url)
        if cancelled is not None and cancelled.is_set():
            raise ToolFailure("cancelled", "Stopped before connecting to the page")
        async with _response(url, endpoint, cancelled, allowed) as response:
            if response.has_redirect_location:
                url = url.join(response.headers["location"])
                continue
            if response.status_code != 200:
                status = response.status_code
                if status in {401, 403, 451}:
                    message = "Access restricted. Check an authorized copy or a local reading."
                elif status in {404, 410}:
                    message = "No document at this address. Verify the edition by DOI or title."
                elif status == 429 or 500 <= status < 600:
                    message = "Service unavailable. Try later or check a local copy."
                else:
                    message = "Check the title or DOI in the library or an accessible repository."
                raise PageUnavailable(
                    f"http_{status}", f"HTTP {status}. No text saved. {message}",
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

    from grammosaic.research.pdf_layout import visible_text_gap

    passages, locations, empty, gaps = [], [], [], []
    try:
        with pymupdf.open(stream=body, filetype="pdf") as document:
            if document.needs_pass:
                raise PageUnavailable(
                    "locked_pdf", "This PDF requires a password. Check an authorized readable copy."
                )
            if not document.is_pdf or not len(document):
                raise ValueError("Unreadable PDF")
            # Bookmarks in conference volumes may point to the preceding abstract.
            # Identify a block by the physical page and its coordinates.
            for page in document:
                number = page.number + 1
                blocks = [
                    item for item in page.get_text(
                        "blocks",
                        flags=pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_IMAGES,
                        sort=True,
                    ) if not item[6] and item[4].strip()
                ]
                if not blocks:
                    empty.append(number)
                    continue
                gap = visible_text_gap(page, blocks)
                if gap:
                    gaps.append(number)
                for x0, y0, x1, y1, text, block, _ in blocks:
                    passages.append(text)
                    locations.append({
                        "page": number, "block": block, "bbox": [x0, y0, x1, y1],
                        **({"visual_gap": True} if gap else {}),
                    })
            return {
                "format": "pdf",
                "title": (document.metadata or {}).get("title") or "",
                "passages": passages,
                "locations": locations,
                "page_count": len(document),
                "missing_text_pages": empty,
                **({"visual_gap_pages": gaps} if gaps else {}),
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


def _identity_conflict():
    return PageUnavailable(
        "identity_conflict",
        "Conflicting DOI identifiers in the source and record. No reading saved. "
        "Verify the publication and its edition.",
    )


def _record_url_dois(url):
    """Recognize explicit DOI routes only. Other URLs may mention unrelated works."""
    from research_literature.catalog.bibliography import doi

    def decode(name):
        # A second layer of escaping can hide the DOI separator. Never decode a
        # valid name twice, as its suffix can include literal percent escapes.
        decoded = unquote(name)
        return doi(decoded) or doi(unquote(decoded))

    address = urlsplit(url)
    host = (address.hostname or "").rstrip(".")
    path = address.path
    if host in {"doi.org", "dx.doi.org"}:
        return {decode(path.removeprefix("/"))} - {None}
    if host == "api.crossref.org" and path.startswith(("/works/", "/v1/works/")):
        raw = path.partition("/works/")[2]
        # Split the route before decoding. An encoded /transform can belong to the DOI.
        base, route, media = raw.removesuffix("/").rpartition("/transform")
        if route and unquote(media).lower() in {
            "", "/application/vnd.citationstyles.csl+json", "/application/json",
        } and (identity := decode(base)):
            return {identity}
    elif host == "api.datacite.org" and path.startswith("/dois/"):
        raw = path.removeprefix("/dois/")
    else:
        return set()
    # On an API route a final slash may close the route or belong to the name.
    return {decode(raw), decode(raw.removesuffix("/"))} - {None}


def _edition_links(record, address, identity):
    """Project publisher hints from the identified record, never its references."""
    resource = record.get("resource")
    primary = resource.get("primary") if isinstance(resource, dict) else None
    candidates = [
        (primary.get("URL") if isinstance(primary, dict) else None, "Publisher page"),
        (record.get("url") or record.get("URL"), "Record landing page"),
    ]
    declared = record.get("link")
    for link in declared if isinstance(declared, list) else ():
        if isinstance(link, dict) and link.get("content-type") in {"application/pdf", "text/html"}:
            candidates.append((link.get("URL"), link["content-type"]))
    links = {}
    for target, label in candidates:
        url = _link(address, target)
        if not url or url == address:
            continue
        explicit = _record_url_dois(url)
        if not explicit or identity in explicit:
            links.setdefault(url, label)
    return [{"name": name, "download": url} for url, name in links.items()]


def _publication_record(document, address):
    """One DOI record can identify a work and optionally supply its abstract, not its text."""
    from research_literature.catalog.bibliography import doi
    from research_literature.catalog.metadata_sources import normalize_crossref, normalize_datacite

    if not isinstance(document, dict):
        return None
    data = document.get("data")
    if isinstance(data, dict) and data.get("type") == "dois":
        record = data.get("attributes")
        normalize = normalize_datacite
    elif document.get("message-type") == "work" and document.get("status") == "ok":
        record = document.get("message")
        normalize = normalize_crossref
    elif document.get("type") and ("issued" in document or "published" in document):
        record = document  # A single CSL-JSON item.
        normalize = normalize_crossref
    else:
        return None
    if not isinstance(record, dict):
        return None
    try:
        if normalize is normalize_datacite:
            if not isinstance(record["titles"][0]["title"], str) or any(
                not isinstance(d.get("description"), str)
                for d in record.get("descriptions", []) if d.get("descriptionType") == "Abstract"
            ):
                return None
        else:
            title = record["title"]
            if not isinstance(title[0] if isinstance(title, list) else title, str):
                return None
            if record.get("abstract") is not None and not isinstance(record["abstract"], str):
                return None
        identity = doi(record.get("DOI") or record.get("doi"))
        if not identity:
            return None
        if doi(record.get("doi")) not in (None, identity):
            raise _identity_conflict()
        if normalize is normalize_datacite and data.get("id") and doi(data["id"]) != identity:
            raise _identity_conflict()
        fields = normalize(record)
        if fields.get("doi") != identity or not fields.get("title"):
            return None
        abstract = (fields.get("source_abstract") or {}).get("text")
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, RecursionError):
        # The downloaded representation is untrusted and may only resemble a record.
        return None
    citation = {k: fields[k] for k in ("doi", "authors", "year", "venue", "pages") if k in fields}
    if not isinstance(citation.get("year"), int):
        citation.pop("year", None)
    if abstract and abstract.strip().lstrip("#").strip() == fields["title"]:
        abstract = None
    links = _edition_links(record, address, identity)
    return {
        "title": fields["title"], "citation": citation,
        **({"reading_links": links} if links else {}),
        **({"resource_type": fields["resource_type"]}
           if isinstance(fields.get("resource_type"), str) else {}),
        "passages": [abstract] if abstract else [],
        "locations": [{"part": "abstract", "metadata": "doi_record"}] if abstract else [],
    }


def _json_page(body, address):
    """Read a single bibliographic record or a file listing. Never follow embedded links."""
    # Larger JSON inputs belong in the file store rather than a text receipt.
    if len(body) > 1024**2:
        return None
    try:
        text = body.decode("utf-8-sig")
        document = json.loads(text)
    except (ValueError, RecursionError):
        return None
    publication = _publication_record(document, address)
    rows = document.get("data", document.get("files")) if isinstance(document, dict) else document
    if isinstance(rows, dict):
        # JSON:API represents a project linked to a file collection as a
        # single resource, and the collection itself as a list of resources.
        rows = [rows]
    if not isinstance(rows, list):
        rows = []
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
    if not entries and not publication:
        return None
    links = document.get("links") if isinstance(document, dict) else None
    next_page = _link(address, links.get("next")) if isinstance(links, dict) else None
    return {
        "format": "json", "title": "Repository file index", "metadata": text,
        "passages": [], "locations": [], **(publication or {}), **entries,
        **({"next_page": next_page} if next_page else {}),
    }


def _html(body, content_type, address=""):
    from email.message import Message

    from bs4 import BeautifulSoup
    from research_literature.catalog.bibliography import doi

    headers = Message()
    headers["Content-Type"] = content_type
    encoding = headers.get_content_charset()
    if not encoding:
        # Otherwise let the parser use the document's declared encoding.
        with suppress(UnicodeDecodeError):
            body = body.decode("utf-8-sig")
    soup = BeautifulSoup(body, "html.parser", from_encoding=encoding)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    metadata = {}
    for tag in (soup.head or soup).select("meta[name][content]"):
        name = tag["name"].casefold()
        if (name.startswith("citation_") or name == "dc.identifier.doi") and (
            value := tag["content"].strip()
        ):
            metadata.setdefault(name, []).append(value)
    abstract_text = next(iter(metadata.get("citation_abstract", [])), "")
    # HTTP 200 can contain only a browser verification shell. A title or brief
    # passage alone is insufficient to distinguish this from a real document.
    challenge = verification_title(title) and soup.find("script") is not None
    # Keep file addresses from navigation separately, never count the menu
    # or a standalone download button as retrieved article text.
    links = {}
    for key, label in (
        ("citation_pdf_url", "Publisher PDF"), ("citation_fulltext_html_url", "Publisher HTML")
    ):
        for target in metadata.get(key, []):
            if (href := _link(address, target)) and href != address:
                links.setdefault("reading_links", {}).setdefault(href, label)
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
    identifiers = {
        identity for key in ("citation_doi", "dc.identifier.doi")
        for text in metadata.get(key, []) if (identity := doi(text))
    }
    if len(identifiers) > 1:
        raise _identity_conflict()
    if identifiers:
        page["citation"] = {"doi": identifiers.pop()}
        if metadata.get("citation_author"):
            page["citation"]["authors"] = metadata["citation_author"]
    if metadata.get("citation_title"):
        page["title"] = metadata["citation_title"][0]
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
        index := _json_page(body, final)
    ):
        page = index
    else:
        raise PageUnavailable(
            "content_type", "No readable page or supported record. For wording look for an "
            "HTML page, text PDF or library copy. Use web.import_data only to save a dataset."
        )
    has_links = any(page.get(k) for k in ("data_links", "reading_links", "external_links"))
    identities = [_record_url_dois(url) for url in (address, final)]
    if citation := page.get("citation"):
        identities.append({citation["doi"]})
    declared = [ids for ids in identities if ids]
    if declared and not set.intersection(*declared):
        raise _identity_conflict()
    if not page["passages"] and page["format"] == "html" and not has_links and not citation:
        raise ToolFailure(
            "not_found", "No readable source text. Image-only pages were not transcribed."
        )
    body_parts = [
        location.get("part")
        for text, location in zip(page["passages"], page["locations"], strict=True)
        if not location.get("heading") and text.strip() != page["title"].strip()
    ]
    scope = "returned_page_text"
    if citation and page["format"] == "json":
        scope = "abstract_only" if body_parts else "citation_only"
    elif page["format"] == "json":
        scope = "repository_metadata"
    elif (page["format"] == "pdf" or citation) and not page["passages"]:
        scope = "citation_only"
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
