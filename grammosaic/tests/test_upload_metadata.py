import json
import urllib.error
from http.client import IncompleteRead
from io import BytesIO

import pymupdf

from grammosaic.research import upload_metadata

_TITLE = "Language variation across neighboring villages"
_WORK = {
    "title": [_TITLE],
    "author": [{"given": "Ada", "family": "Baker"}],
    "DOI": "10.1234/villages",
    "published": {"date-parts": [[2024]]},
    "container-title": ["Journal of Example Studies"],
}


def _pdf(tmp_path, *, embedded=None, title=_TITLE, body="Abstract", extra=""):
    path = tmp_path / "upload.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 80), title, fontsize=18)
        page.insert_text((50, 105), "Ada Baker", fontsize=11)
        page.insert_text((50, 145), body, fontsize=11)
        page.insert_text((50, 165), extra, fontsize=11)
        if embedded:
            pdf.set_metadata(embedded)
        pdf.save(path)
    return path


def test_title_search_verifies_byline_and_caches_provider_result(tmp_path, monkeypatch):
    path = _pdf(tmp_path)
    requests = []

    def respond(request, *, timeout):
        requests.append(request.full_url)
        return BytesIO(json.dumps({"message": {"items": [_WORK]}}).encode())

    monkeypatch.setattr(upload_metadata.urllib.request, "urlopen", respond)
    monkeypatch.setattr(upload_metadata, "_bounded_pause", lambda _: None)
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")
    assert result == upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")
    assert len(requests) == 1
    assert "query.bibliographic=Language+variation" in requests[0]
    assert result["metadata_status"] == "matched"
    assert result["metadata_provider"] == "crossref"
    assert result["authors"] == ["Ada Baker"]
    assert result["year"] == 2024
    assert result["doi"] == "10.1234/villages"


def test_reference_doi_is_ignored_and_nonmatch_is_cached(tmp_path, monkeypatch):
    path = _pdf(tmp_path, body="References", extra="DOI: 10.1234/cited-work")
    requests = []

    def respond(request, *, timeout):
        requests.append(request.full_url)
        wrong_work = {**_WORK, "author": [{"given": "Ava", "family": "Other"}]}
        return BytesIO(json.dumps({"message": {"items": [wrong_work]}}).encode())

    monkeypatch.setattr(upload_metadata.urllib.request, "urlopen", respond)
    monkeypatch.setattr(upload_metadata, "_bounded_pause", lambda _: None)
    for _ in range(2):
        result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")
        assert result == {
            "title": _TITLE,
            "metadata_status": "not_found",
            "metadata_provenance": {"title": {"kind": "pdf_page", "page": 1}},
        }
    assert len(requests) == 1
    assert "cited-work" not in requests[0]


def test_incomplete_registry_responses_preserve_local_bibliographic_evidence(tmp_path, monkeypatch):
    path = _pdf(tmp_path, embedded={"title": _TITLE, "subject": "DOI: 10.1234/villages"})

    def truncated(*args, **kwargs):
        raise IncompleteRead(b'{"message":')

    monkeypatch.setattr(upload_metadata.urllib.request, "urlopen", truncated)
    monkeypatch.setattr(upload_metadata, "_bounded_pause", lambda _: None)
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")
    assert result["metadata_status"] == "unavailable"
    assert result["title"] == _TITLE
    assert result["doi"] == "10.1234/villages"
    assert result["metadata_provenance"]["doi"]
    assert "year" not in result


def test_transient_doi_failure_can_be_retried_without_repeating_cached_404(tmp_path, monkeypatch):
    path = _pdf(tmp_path, embedded={"title": _TITLE, "subject": "DOI: 10.1234/villages"})
    datacite_calls = []
    crossref_calls = []

    def respond(request, *, timeout):
        if "crossref" in request.full_url:
            crossref_calls.append(request.full_url)
            if len(crossref_calls) <= 3:
                raise TimeoutError()
            return BytesIO(json.dumps({"message": _WORK}).encode())
        datacite_calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 404, "missing", {}, None)

    monkeypatch.setattr(upload_metadata.urllib.request, "urlopen", respond)
    monkeypatch.setattr(upload_metadata, "_bounded_pause", lambda _: None)
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")
    assert result["metadata_status"] == "unavailable"
    assert result["title"] == _TITLE
    assert result["doi"] == "10.1234/villages"
    assert (
        upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")["metadata_status"]
        == "matched"
    )
    assert len(crossref_calls) == 4
    assert len(datacite_calls) == 1


def test_book_requires_matching_pdf_isbn_and_keeps_local_fields(tmp_path, monkeypatch):
    path = tmp_path / "book.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page()
        half_title = pdf.new_page()
        half_title.insert_text((50, 80), _TITLE, fontsize=12)
        title_page = pdf.new_page()
        title_page.insert_text((50, 60), "Ada Baker", fontsize=12)
        title_page.insert_text((50, 110), _TITLE, fontsize=24)
        imprint = pdf.new_page()
        imprint.insert_text((50, 80), "ISBN 978-1-5015-1693-1")
        imprint.insert_text((50, 100), "e-ISBN [PDF] 978-1-5015-1694-8")
        imprint.insert_text((50, 120), "Copyright 2020, published by Example Press")
        pdf.save(path)

    def respond(request, *, timeout):
        record = {
            **_WORK,
            "type": "book",
            "ISBN": candidate_isbn,
            "publisher": "Registry Press",
        }
        return BytesIO(json.dumps({"message": {"items": [record]}}).encode())

    monkeypatch.setattr(upload_metadata.urllib.request, "urlopen", respond)
    monkeypatch.setattr(upload_metadata, "_bounded_pause", lambda _: None)
    candidate_isbn = ["9781501516931"]
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "wrong_edition")
    assert result["metadata_status"] == "not_found"
    assert "doi" not in result
    assert result["isbn"] == ["9781501516948"]
    assert result["metadata_provenance"]["isbn"] == {"kind": "pdf_page", "page": 4}
    candidate_isbn = ["9781501516948"]
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "matched_edition")
    assert result["metadata_status"] == "matched"
    assert result["year"] == 2020
    assert result["publisher"] == "Example Press"
    assert result["metadata_provenance"]["title"] == {"kind": "pdf_page", "page": 3}
    assert result["metadata_provenance"]["doi"]["url"] == "https://doi.org/10.1234/villages"
    assert result["metadata_provenance"]["doi"]["fetched_at"]


def test_doi_with_contradictory_embedded_author_is_rejected(tmp_path, monkeypatch):
    path = _pdf(
        tmp_path,
        embedded={
            "title": _TITLE,
            "author": "Clara Newman",
            "subject": "DOI: 10.1234/villages",
        },
    )

    def respond(request, *, timeout):
        if "crossref" in request.full_url:
            return BytesIO(json.dumps({"message": _WORK}).encode())
        raise urllib.error.HTTPError(request.full_url, 404, "missing", {}, None)

    monkeypatch.setattr(upload_metadata.urllib.request, "urlopen", respond)
    monkeypatch.setattr(upload_metadata, "_bounded_pause", lambda _: None)
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache")
    assert result["metadata_status"] == "not_found"
    assert "doi" not in result
    assert "doi" not in result["metadata_provenance"]
    assert result["authors"] == ["Clara Newman"]


def test_private_mode_keeps_document_evidence_without_opening_a_registry(tmp_path, monkeypatch):
    path = _pdf(tmp_path, body="doi:10.1234/villages")

    def unexpected(*args, **kwargs):
        raise AssertionError("offline registration must not query a bibliography service")

    monkeypatch.setattr(upload_metadata, "_cache_client", unexpected)
    result = upload_metadata.lookup_pdf_metadata(path, tmp_path / "cache", allow_registry=False)
    assert result["metadata_status"] == "local"
    assert result["title"] == _TITLE
    assert not (tmp_path / "cache").exists()


def test_embedded_doi_and_front_page_resolver_agree(tmp_path):
    path = _pdf(
        tmp_path,
        embedded={"subject": "DOI: 10.1234/A;B#2"},
        body="https://dx.doi.org/10.1234%2FA%3BB%232?view=1#page=2",
    )
    local, _ = upload_metadata._evidence(path)
    assert local["doi"] == "10.1234/a;b#2"
    assert local["metadata_provenance"]["doi"]["kind"] == "pdf_page"


def test_distinct_embedded_dois_do_not_identify_the_upload(tmp_path):
    path = _pdf(tmp_path, embedded={"keywords": "10.1234/a;10.1234/b"})
    local, _ = upload_metadata._evidence(path)
    assert "doi" not in local
