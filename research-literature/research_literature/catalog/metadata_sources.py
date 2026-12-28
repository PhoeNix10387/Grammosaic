"""Explicit bibliographic lookup and conservative matching; no full-text processing."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path


def timestamp():
    return datetime.now(UTC).isoformat()


def save_json(path: Path, value):
    """Publish a complete maintenance record; interrupted writes never replace a valid cache."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def text(value):
    if isinstance(value, list):
        value = value[0] if value else ""
    # A metadata string is not necessarily HTML. Comparisons and linguistic
    # transcriptions such as <ng> use the same brackets as JATS and HTML.
    raw = str(value or "")
    if "<" in raw:
        closed = {s.lower() for s in re.findall(r"</([a-z][a-z0-9-]*)\s*>", raw, re.I)}

        def replace(match):
            name = match[1].lower()
            if ":" in name or name in {"br", "hr"} or name in closed:
                return " "
            return match[0]

        raw = re.sub(
            r"</?((?:jats:|mml:)?[a-z][a-z0-9-]*)(?:\s[^<>]*)?/?>",
            replace, raw, flags=re.I,
        )
    return " ".join(html.unescape(raw).split())


def doi(value):
    value = str(value or "").strip()
    if re.fullmatch(r"10\.\d{4,9}/\S+", value, re.I):
        return value.lower()
    if value.lower().startswith(("https://doi.org/", "http://doi.org/")):
        return urllib.parse.unquote(urllib.parse.urlsplit(value).path.lstrip("/")).lower()
    match = re.search(r"10\.\d{4,9}/[^\s<>\"]+", value, re.I)
    return match.group(0).rstrip(".,;").lower() if match else None


def tokens(value):
    value = unicodedata.normalize("NFKD", text(value)).casefold()
    return re.findall(r"[^\W_]+", value, re.UNICODE)


def bad_title(value):
    value = text(value)
    return (
        not tokens(value)
        or bool(re.fullmatch(r"[a-f\d]{32,64}(?:\.pdf)?", value, re.I))
        or bool(re.fullmatch(r"\d+(?:\.pdf)?", value, re.I))
        or "/a11" in value
        or sum(not (c.isalnum() or c.isspace() or c in "-,:;.()'’/&?!") for c in value)
        > len(value) / 5
    )


def names(value):
    result = []
    if isinstance(value, (str, dict)):
        value = [value]
    for person in value or []:
        if isinstance(person, str):
            name = text(person)
        else:
            name = text(
                person.get("display_name")
                or person.get("name")
                or person.get("literal")
                or " ".join(x for x in (person.get("given"), person.get("family")) if x)
            )
        if name:
            result.append(name)
    return result


def normalize_crossref(record):
    """Accept both preserved normalized records and Crossref REST messages."""
    published = record.get("published_date")
    if not published:
        dates = record.get("published", record.get("issued", {})).get("date-parts", [])
        published = (
            "-".join(str(v).zfill(2) if i else str(v) for i, v in enumerate(dates[0]))
            if dates and dates[0] and all(isinstance(v, int) for v in dates[0])
            else None
        )
    if published and not re.match(r"^\d{4}(?:-\d{2}){0,2}$", str(published)):
        published = None
    year = record.get("year") or (int(str(published)[:4]) if published else None)
    title = text(record.get("title"))
    subtitle = text(record.get("subtitle"))
    if subtitle and subtitle.casefold() not in title.casefold():
        title = title.rstrip(": ") + ": " + subtitle
    fields = {
        "title": title,
        "authors": names(record.get("author", record.get("authors"))),
        "editors": names(record.get("editor", record.get("editors"))),
        "year": year,
        "published_date": published,
        "doi": doi(record.get("DOI", record.get("doi"))),
        "venue": text(record.get("container-title", record.get("container_title"))),
        "publisher": text(record.get("publisher")),
        "volume": text(record.get("volume")),
        "issue": text(record.get("issue")),
        "pages": text(record.get("page")),
        "article_number": text(record.get("article-number", record.get("article_number"))),
        "isbn": record.get("ISBN", record.get("isbn")) or [],
        "issn": record.get("ISSN", record.get("issn")) or [],
        "resource_type": record.get("type"),
        "bibliographic_url": record.get("URL", record.get("url")),
        # Crossref subjects are provider categories, not author keywords or project topics.
        "provider_subjects": record.get("subject", record.get("subjects")) or [],
    }
    if fields["doi"]:
        fields["bibliographic_url"] = "https://doi.org/" + fields["doi"]
    abstract = text(record.get("abstract"))
    if abstract:
        fields["source_abstract"] = {
            "text": abstract,
            "source_url": fields["bibliographic_url"],
            "provider": "Crossref member deposit",
            "licenses": record.get("license", record.get("licenses")) or [],
            "rights": "Source-supplied abstract; public redistribution permission is not asserted",
        }
    return {k: v for k, v in fields.items() if v not in (None, "", [])}


def normalize_datacite(record):
    authors = [
        {"given": c.get("givenName"), "family": c.get("familyName"), "name": c.get("name")}
        for c in record.get("creators", [])
    ]
    abstract = next(
        (
            d["description"]
            for d in record.get("descriptions", [])
            if d.get("descriptionType") == "Abstract"
        ),
        None,
    )
    fields = normalize_crossref(
        {
            "title": [t["title"] for t in record.get("titles", [])],
            "authors": authors,
            "year": record.get("publicationYear"),
            "doi": record.get("doi"),
            "publisher": record.get("publisher"),
            "type": record.get("types", {}).get("resourceTypeGeneral"),
            "url": record.get("url"),
            "abstract": abstract,
            "subjects": [s["subject"] for s in record.get("subjects", [])],
            "licenses": record.get("rightsList", []),
        }
    )
    if "source_abstract" in fields:
        fields["source_abstract"]["provider"] = "DataCite repository deposit"
    return fields


class MetadataClient:
    """Serial requests respect the advertised public-pool concurrency of one."""

    def __init__(self, cache: Path, opener=None, sleeper=time.sleep):
        self.cache = cache
        self.opener = opener or urllib.request.urlopen
        self.sleep = sleeper

    def request(self, url, *, retry_failed=False):
        self.cache.mkdir(parents=True, exist_ok=True)
        path = self.cache / (hashlib.sha256(url.encode()).hexdigest() + ".json")
        if path.exists():
            previous = json.loads(path.read_text())
            if previous["status"] in {"ok", "not_found"} or not retry_failed:
                return previous
        result = {"url": url, "fetched_at": timestamp(), "status": "error", "attempts": []}
        for attempt in range(3):
            try:
                request = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "GrammosaicMetadata/0.1 (bibliographic maintenance)",
                        "Accept": "application/json",
                    },
                )
                with self.opener(request, timeout=20) as response:
                    body = json.load(response)
                    result["message"] = (
                        body["message"] if "message" in body else body["data"]["attributes"]
                    )
                result["status"] = "ok"
                break
            except urllib.error.HTTPError as error:
                result["attempts"].append({"status": error.code})
                if error.code == 404:
                    result["status"] = "not_found"
                    break
                if error.code not in {429, 500, 502, 503, 504}:
                    break
                delay = error.headers.get("Retry-After", "")
                self.sleep(float(delay) if delay.isdigit() else 2 ** (attempt + 1))
            except HTTPException as error:
                # A truncated body is a transport failure, even when its prefix
                # happens to be valid JSON. Do not cache any partial response.
                result["attempts"].append({"error": type(error).__name__})
                self.sleep(2 ** (attempt + 1))
            except (OSError, ValueError) as error:
                result["attempts"].append({"error": str(error)})
                self.sleep(2 ** (attempt + 1))
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False))
        temporary.replace(path)
        # Never exceed the API's advertised five requests/second even on fast responses.
        self.sleep(0.25)
        return result

    def crossref_lookup(self, identifier, **kwargs):
        return self.request(
            "https://api.crossref.org/works/" + urllib.parse.quote(identifier, safe=""), **kwargs
        )

    def datacite_lookup(self, identifier, **kwargs):
        return self.request(
            "https://api.datacite.org/dois/" + urllib.parse.quote(identifier, safe=""), **kwargs
        )

    def crossref_search(self, query, **kwargs):
        return self.request(
            "https://api.crossref.org/works?"
            + urllib.parse.urlencode(
                {
                    "query.bibliographic": query,
                    "rows": 3,
                }
            ),
            **kwargs,
        )
