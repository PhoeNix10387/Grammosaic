"""Identify uploaded PDFs from embedded bibliographic evidence and public registries."""

from __future__ import annotations

import fcntl
import re
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

import pymupdf
from research_literature.catalog.bibliography import doi
from research_literature.catalog.enrichment import (
    BOOKS,
    contributors_match,
    isbn_set,
    normalized_title,
    person,
)
from research_literature.catalog.metadata_sources import (
    MetadataClient,
    bad_title,
    normalize_crossref,
    normalize_datacite,
    text,
    tokens,
)

_FIELDS = {
    "title",
    "authors",
    "editors",
    "year",
    "doi",
    "venue",
    "publisher",
    "volume",
    "issue",
    "pages",
    "article_number",
    "isbn",
    "issn",
    "resource_type",
    "bibliographic_url",
}
_DOI = re.compile(
    r'(?:\bdoi\s*:\s*(10\.\d{4,9}/[^\s<>"]+)|https?://(?:dx\.)?doi\.org/[^\s<>"]+)', re.I
)
_BODY = re.compile(
    r"^(?:abstract|keywords)(?:\s*$|\s*[:.\-—])"
    r"|^(?:introduction|references|bibliography|摘要|关键词|参考文献|參考文獻)\s*$",
    re.I,
)
_AUTHOR_SPLIT = re.compile(r"\s*(?:;|\s+and\s+|\s+&\s+)\s*", re.I)
_NON_LATIN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_BOOK_BOUNDARY = re.compile(
    r"^(?:table of contents|contents|references|bibliography|introduction|abstract)\s*$"
    r"|^(?:目录|目次|參考文獻|参考文献|摘要)$",
    re.I,
)
_ISBN_LINE = re.compile(
    r"^(?P<label>(?:e[- ]?)?ISBN(?:[- ]1[03])?(?:\s*\[[^]]+\]|\s*\([^)]+\))?)[:\s]+"
    r"(?P<isbn>[\dXx -]+)",
    re.I,
)


def _long_enough(value: str, words: int) -> bool:
    return len(tokens(value)) >= words or len(_NON_LATIN.findall(value or "")) >= 4


def _title(value: str) -> str:
    cleaned = text(value)
    if (
        bad_title(cleaned)
        or not _long_enough(cleaned, 2)
        or len(tokens(cleaned)) > 45
        or len(cleaned) > 300
        or _BODY.match(cleaned)
        or re.search(r"[\x00-\x1f]", cleaned)
        or re.search(r"\.(?:pdf|docx?|tex|q|qxd|indd)$", cleaned, re.I)
        or re.search(r"\bvol(?:ume)?\.?\s+\d+.*\b(?:no\.?|number|pp\.)\s*\d+", cleaned, re.I)
    ):
        return ""
    return cleaned


def _front_page(page) -> list[tuple[str, float]]:
    lines = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", flags=flags, sort=True)["blocks"]:
        for line in block["lines"]:
            value = text("".join(span["text"] for span in line["spans"]))
            if not value:
                continue
            if _BODY.match(value):
                return lines
            if line["bbox"][1] > page.rect.height * 0.55 or len(lines) >= 24:
                return lines
            size = max(span["size"] for span in line["spans"])
            lines.append((value, size))
    return lines


def _page_title(front: list[tuple[str, float]]) -> tuple[str, list[str], int, int]:
    candidates = [
        (i, size)
        for i, (value, size) in enumerate(front)
        if _title(value)
        and not re.match(r"^by\s+", value, re.I)
        and not re.fullmatch(r"[^\W\d_]+ (?:[^\W\d_]\. )+[^\W\d_]+", value)
    ]
    if not candidates:
        return "", [], 0, 0
    start, largest = max(candidates, key=lambda item: item[1])
    others = [size for _, size in candidates if size < largest * 0.95]
    if not others or largest < max(others) * 1.16:
        return "", [], 0, 0
    end = start + 1
    while end < len(front) and front[end][1] >= largest * 0.95 and _title(front[end][0]):
        end += 1
    return (
        _title(" ".join(value for value, _ in front[start:end])),
        [value for value, _ in front[end : end + 8]],
        start,
        end,
    )


def _book_evidence(pdf) -> tuple[dict, dict]:
    title_pages = []
    for page in pdf[: min(pdf.page_count, 8)]:
        lines = [line for raw in page.get_text().splitlines() if (line := text(raw))]
        if any(_BOOK_BOUNDARY.match(line) or _BODY.match(line) for line in lines):
            break
        isbns = [
            (match["label"], isbn)
            for line in lines
            if (match := _ISBN_LINE.match(line)) and (isbn := _valid_isbn(match["isbn"]))
        ]
        copyright_line = next(
            (line for line in lines if re.match(r"^(?:©|copyright\b)", line, re.I)), ""
        )
        if not isbns or (not copyright_line and len(isbns) < 2):
            title_pages.append((page.number + 1, lines, _front_page(page)))
            continue
        fields = {"isbn": list(dict.fromkeys(value for _, value in isbns)), "resource_type": "book"}
        # An explicitly labeled PDF ISBN identifies the actual digital manifestation.
        pdf_isbns = {value for label, value in isbns if "pdf" in label.casefold()}
        if pdf_isbns:
            fields["isbn"] = sorted(pdf_isbns)
        year = re.search(r"\b((?:18|19|20)\d{2})\b", copyright_line)
        if year:
            fields["year"] = int(year[1])
        publisher = re.search(r"\bpublished by\s+(.+?)(?:,\s|$)", copyright_line, re.I)
        if publisher:
            fields["publisher"] = publisher[1]
        locations = {field: {"kind": "pdf_page", "page": page.number + 1} for field in fields}
        for number, _, front in reversed(title_pages):
            title, _, start, end = _page_title(front)
            if not title or not any(
                normalized_title(title) == normalized_title(line)
                for other_number, other_lines, _ in title_pages
                if other_number < number
                for line in other_lines
            ):
                continue
            fields["title"] = title
            locations["title"] = {"kind": "pdf_page", "page": number}
            if start and (authors := _author_names(front[start - 1][0])):
                fields["authors"] = authors
                locations["authors"] = locations["title"]
            subtitle = _title(" ".join(value for value, _ in front[end:]))
            if _long_enough(subtitle, 3):
                fields["title"] += ": " + subtitle
            break
        return fields, locations
    return {}, {}


def _valid_isbn(value: str) -> str | None:
    isbn = re.sub(r"[^0-9X]", "", value.upper())
    if re.fullmatch(r"[0-9]{9}[0-9X]", isbn):
        digits = [10 if digit == "X" else int(digit) for digit in isbn]
        if (
            sum(weight * digit for weight, digit in zip(range(10, 0, -1), digits, strict=True)) % 11
            == 0
        ):
            return isbn
    if re.fullmatch(r"97[89][0-9]{10}", isbn):
        checksum = sum(int(digit) * (1 if i % 2 == 0 else 3) for i, digit in enumerate(isbn))
        return isbn if checksum % 10 == 0 else None
    return None


def _author_names(value: str) -> list[str]:
    authors = []
    for name in _AUTHOR_SPLIT.split(text(value)):
        parts = [part.strip() for part in name.split(",")]
        names = parts if all(len(person(part)) >= 2 for part in parts) else [name]
        authors.extend(
            name for name in names if 2 <= len(person(name)) <= 7 or _NON_LATIN.search(name)
        )
    return authors


def _evidence(pdf_path: str | Path) -> tuple[dict, list[str]]:
    with pymupdf.open(pdf_path) as pdf:
        if not pdf.is_pdf or pdf.needs_pass:
            raise ValueError("A PDF that opens without a password is required")
        embedded = pdf.metadata or {}
        front = _front_page(pdf[0]) if pdf.page_count else []
        book, locations = _book_evidence(pdf)
    page_title, byline, _, _ = _page_title(front)
    embedded_title = _title(embedded.get("title") or "")
    title = embedded_title or page_title
    local = book
    if "authors" not in local and (authors := _author_names(embedded.get("author") or "")):
        local["authors"] = authors
        locations["authors"] = {"kind": "pdf_metadata", "key": "author"}
    if (
        title
        and "title" not in local
        and normalized_title(title)
        not in {normalized_title(name) for name in local.get("authors", [])}
    ):
        local["title"] = title
        locations["title"] = (
            {"kind": "pdf_metadata", "key": "title"}
            if embedded_title
            else {"kind": "pdf_page", "page": 1}
        )
    # Limit identifier extraction to document metadata and standalone front-matter labels.
    identifiers = {
        identifier: {"kind": "pdf_metadata", "key": key}
        for key in ("doi", "subject", "keywords")
        for part in _metadata_parts(embedded.get(key) or "")
        if (identifier := _doi(part))
    }
    for i, (value, _) in enumerate(front):
        is_front_label = (i < 2 and len(value) <= 120) or _DOI.match(value)
        if is_front_label and (identifier := _doi(value)):
            identifiers[identifier] = {"kind": "pdf_page", "page": 1}
    if len(identifiers) == 1:
        local["doi"], locations["doi"] = identifiers.popitem()
    if locations:
        local["metadata_provenance"] = locations
    return local, byline


def _metadata_parts(value: str) -> list[str]:
    # A semicolon inside an identifier can be registered punctuation.
    if doi(value):
        return re.split(r";(?=10\.\d{4,9}/|doi:|https?://)", value, flags=re.I)
    return value.split(";")


def _doi(value: str) -> str | None:
    if identifier := doi(value):
        return identifier
    if match := _DOI.search(value):
        return doi((match[1] or match[0]).rstrip(".,;"))
    return None


def _title_agrees(local: dict, candidate: dict) -> bool:
    return bool(
        local.get("title")
        and normalized_title(local["title"]) == normalized_title(candidate.get("title"))
    )


def _byline_agrees(byline: list[str], candidate: dict) -> bool:
    authors = [person(name) for name in candidate.get("authors", [])]
    words = person(" ".join(byline).replace(",", " "))
    return bool(
        authors and all(name and name[0] in words and name[-1] in words for name in authors)
    )


def _edition_agrees(local: dict, candidate: dict) -> bool:
    kind = str(candidate.get("resource_type") or "").lower()
    if local.get("isbn") or kind in BOOKS:
        return bool(kind in BOOKS and isbn_set(local.get("isbn")) & isbn_set(candidate.get("isbn")))
    return True


def _contributors_agree(
    local: dict, byline: list[str], candidate: dict, *, exact_doi=False
) -> bool:
    if local.get("authors") or local.get("editors"):
        return contributors_match(local, candidate)
    return exact_doi or _byline_agrees(byline, candidate)


def _crossref_book_search(client: MetadataClient, isbn: str) -> dict:
    filters = ",".join([f"isbn:{isbn}", *(f"type:{kind}" for kind in sorted(BOOKS))])
    return client.request(
        "https://api.crossref.org/works?" + urlencode({"filter": filters, "rows": 6}),
        retry_failed=True,
    )


def _bounded_request(request, *, timeout):
    return urllib.request.urlopen(request, timeout=min(timeout, 4))


@contextmanager
def _cache_client(cache_dir: Path):
    cache_dir.mkdir(parents=True, exist_ok=True)
    # The provider client uses a shared temporary filename and expects serial requests.
    with (cache_dir / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield MetadataClient(cache_dir, opener=_bounded_request, sleeper=_bounded_pause)


def _bounded_pause(seconds):
    time.sleep(min(seconds, 1))


def lookup_pdf_metadata(
    pdf_path: str | Path, cache_dir: str | Path, *, allow_registry: bool = True
) -> dict:
    """Return local evidence and bibliographic fields from a confirmed registry match."""
    local, byline = _evidence(pdf_path)
    if not allow_registry:
        return {**local, "metadata_status": "local"}
    identifier = local.get("doi")
    title = local.get("title")
    if not identifier and (not _long_enough(title, 3) or not (local.get("authors") or byline)):
        return {**local, "metadata_status": "local"}

    failed = False
    conflicting_identifier = False
    try:
        with _cache_client(Path(cache_dir)) as client:
            if identifier:
                for provider, lookup, normalize in (
                    ("crossref", client.crossref_lookup, normalize_crossref),
                    ("datacite", client.datacite_lookup, normalize_datacite),
                ):
                    response = lookup(identifier, retry_failed=True)
                    failed |= response["status"] == "error"
                    if response["status"] != "ok":
                        continue
                    candidate = normalize(response["message"])
                    if (
                        candidate.get("doi") == identifier
                        and candidate.get("title")
                        and (not title or _title_agrees(local, candidate))
                        and _edition_agrees(local, candidate)
                        and _contributors_agree(local, byline, candidate, exact_doi=True)
                    ):
                        return _matched(local, candidate, provider, response)
                    conflicting_identifier = True
            if not identifier:
                for isbn in local.get("isbn") or [None]:
                    response = (
                        _crossref_book_search(client, isbn)
                        if isbn
                        else client.crossref_search(title, retry_failed=True)
                    )
                    failed |= response["status"] == "error"
                    if response["status"] != "ok":
                        continue
                    candidates = [
                        candidate
                        for item in response["message"]["items"]
                        if _title_agrees(local, candidate := normalize_crossref(item))
                        and _edition_agrees(local, candidate)
                        and _contributors_agree(local, byline, candidate)
                    ]
                    if len(candidates) == 1:
                        return _matched(local, candidates[0], "crossref", response)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        failed = True
    if conflicting_identifier:
        local.pop("doi", None)
        local["metadata_provenance"].pop("doi", None)
    return {**local, "metadata_status": "unavailable" if failed else "not_found"}


def _matched(local: dict, candidate: dict, provider: str, response: dict) -> dict:
    added = {
        key: value for key, value in candidate.items() if key in _FIELDS and not local.get(key)
    }
    provenance = {
        "kind": "bibliographic_registry",
        "provider": provider,
        "url": candidate.get("bibliographic_url") or response["url"],
        "fetched_at": response["fetched_at"],
    }
    return {
        **local,
        **added,
        "metadata_provenance": {
            **local.get("metadata_provenance", {}),
            **dict.fromkeys(added, provenance),
        },
        "metadata_status": "matched",
        "metadata_provider": provider,
    }
