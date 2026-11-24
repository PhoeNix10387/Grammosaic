"""Standalone DeepSeek retrieval. Only the public query or URL leaves the workbench."""

import ipaddress
import re
from urllib.parse import urlsplit

import httpx
from pydantic import Field

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model


class Search(Model):
    query: str = Field(min_length=1, max_length=128)


class Fetch(Model):
    url: str = Field(min_length=1, max_length=8192)


def request(config, operation, payload):
    with httpx.Client(trust_env=False, timeout=40) as client:
        try:
            response = client.post(
                "https://api.deepseek.com/v1/tools/" + operation,
                headers={"Authorization": "Bearer " + config.deepseek_api_key.get_secret_value()},
                json=payload,
            )
        except httpx.RequestError as exc:
            raise ToolFailure("service_unavailable", "Web retrieval connection failed; retry later.") from exc
    status = response.status_code
    if status in (404, 410) and operation == "fetch":
        raise ToolFailure(
            "page_unavailable",
            f"The retrieval service could not return this page (HTTP {status}). "
            "Try a different source for the work; this response supplies no text.",
        )
    if status in (404, 410) and operation == "search":
        raise ToolFailure("service_unavailable", f"Web search endpoint unavailable (HTTP {status}).")
    if status in (401, 402, 403):
        raise ToolFailure("service_unavailable", f"Web retrieval account access or balance issue (HTTP {status}); do not retry unchanged.")
    if status in (408, 429) or status >= 500:
        raise ToolFailure("service_unavailable", f"Temporary web retrieval failure (HTTP {status}); retry later.")
    if status != 200:
        raise ToolFailure("invalid_input", f"Web retrieval rejected the query or page (HTTP {status}).")
    try:
        data = response.json()
    except ValueError as exc:
        raise ToolFailure("service_unavailable", "Web retrieval returned an unreadable response.") from exc
    if not isinstance(data, dict):
        raise ToolFailure("service_unavailable", "Unexpected web retrieval response.")
    return data


def search(config, args):
    query = args.query.strip()
    if not query:
        raise ToolFailure("invalid_input", "Supply a public search query.")
    rows = request(config, "search", {"query": query, "need_content": False}).get("results")
    if not isinstance(rows, list):
        raise ToolFailure("service_unavailable", "Missing web search results field.")
    return {"items": [{k: row.get(k) for k in ("title", "url", "snippet", "site_name", "date", "summary")}
                      for row in rows]}


def fetch(config, args):
    url = args.url.strip()
    parsed = urlsplit(url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ToolFailure("invalid_input", "Supply a public HTTP(S) URL without credentials.")
    host = parsed.hostname.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if (
        (address is None and "." not in host)
        or host.endswith((".localhost", ".local", ".internal"))
        or (address is not None and not address.is_global)
    ):
        raise ToolFailure("invalid_input", "Use a public web address.")
    data = request(config, "fetch", {"url": url})
    body = data.get("content")
    if not isinstance(body, str) or not body.strip():
        raise ToolFailure("not_found", "No page text was returned for this URL.")
    # Keep paragraph boundaries and original Markdown, including the complete response.
    passages = re.findall(r".+?(?:\n[ \t]*\n+|\Z)", body, flags=re.DOTALL)
    title = data.get("title") or ""
    title_only = body.strip().lstrip("#").strip() == title.strip()
    return {"value": {"url": url, "title": title, "passages": passages,
                      "reading_scope": "title_only" if title_only else "returned_page_text"}}
