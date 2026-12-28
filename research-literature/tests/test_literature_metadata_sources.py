import io
import json
import urllib.error
from http.client import IncompleteRead

from research_literature.catalog.metadata_sources import MetadataClient, doi, normalize_crossref


def test_cached_author_names_and_subjects_are_not_lost_or_reclassified():
    fields = normalize_crossref(
        {
            "title": "<i>Language</i> and society",
            "authors": [{"display_name": "Jane Smith", "given": None, "family": None}],
            "year": 2020,
            "doi": "10.1234/EXAMPLE",
            "subjects": ["Linguistics"],
            "abstract": "<jats:p>Reported source abstract.</jats:p>",
        }
    )
    assert fields["authors"] == ["Jane Smith"]
    assert fields["title"] == "Language and society"
    assert fields["doi"] == "10.1234/example"
    assert fields["provider_subjects"] == ["Linguistics"]
    assert "author_keywords" not in fields
    assert "topics" not in fields
    assert fields["source_abstract"]["text"] == "Reported source abstract."


def test_provider_null_date_is_missing_not_a_fatal_batch_error():
    fields = normalize_crossref({"title": ["A source"], "issued": {"date-parts": [[None]]}})
    assert "year" not in fields and "published_date" not in fields


def test_metadata_preserves_transcriptions_and_numerical_comparisons():
    record = {
        "title": "<jats:italic>Words</jats:italic> written <ng> and <i>",
        "abstract": "<jats:p>Estimates were p < .01 in A and p > .05 in B.</jats:p>",
        "author": [{"literal": "Research Consortium"}],
    }
    fields = normalize_crossref(record)
    assert fields["title"] == "Words written <ng> and <i>"
    assert fields["source_abstract"]["text"] == "Estimates were p < .01 in A and p > .05 in B."
    assert fields["authors"] == ["Research Consortium"]
    for person in ("Smith", {"family": "Smith"}):
        assert normalize_crossref({**record, "author": person})["authors"] == ["Smith"]


def test_registered_doi_punctuation_is_not_truncated():
    value = "10.1234/(SICI)123<456>(7)"
    assert doi(value) == value.lower()
    assert doi("https://doi.org/10.1234/test%28v2%29") == "10.1234/test(v2)"


def test_lookup_cache_and_rate_limit_recovery(tmp_path):
    calls, waits = [], []

    def opener(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "Limit", {"Retry-After": "2"}, None)
        return io.BytesIO(json.dumps({"message": {"title": ["Source"]}}).encode())

    client = MetadataClient(tmp_path, opener=opener, sleeper=waits.append)
    first = client.crossref_lookup("10.1234/source")
    assert first["status"] == "ok" and first["attempts"] == [{"status": 429}]
    assert 2 in waits
    assert client.crossref_lookup("10.1234/source") == first
    assert len(calls) == 2


def test_incomplete_response_is_retried_without_using_or_caching_its_prefix(tmp_path):
    calls = []

    class DroppedBody(io.BytesIO):
        def read(self, *args):
            raise IncompleteRead(b'{"message":{"title":["Partial"]}}')

    def opener(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            return DroppedBody()
        return io.BytesIO(b'{"message":{"title":["Complete"]}}')

    client = MetadataClient(tmp_path, opener=opener, sleeper=lambda _: None)
    result = client.crossref_lookup("10.1234/article")
    assert result["status"] == "ok" and result["message"]["title"] == ["Complete"]
    assert result["attempts"] == [{"error": "IncompleteRead"}]
    assert client.crossref_lookup("10.1234/article") == result
    assert len(calls) == 2
    assert "Partial" not in next(tmp_path.glob("*.json")).read_text()


def test_not_found_is_distinct_from_failed_and_is_cached(tmp_path):
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "Absent", {}, None)

    client = MetadataClient(tmp_path, opener=opener, sleeper=lambda _: None)
    assert client.crossref_lookup("10.1234/absent")["status"] == "not_found"
    client.opener = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("Network called")
    )
    assert client.crossref_lookup("10.1234/absent")["status"] == "not_found"


def test_crossref_subtitle_is_retained_without_duplication():
    record = {"title": ["To Trust or to Think"], "subtitle": ["Cognitive Forcing Functions"]}
    fields = normalize_crossref(record)
    assert fields["title"] == "To Trust or to Think: Cognitive Forcing Functions"
    record["title"] = [fields["title"]]
    assert normalize_crossref(record)["title"] == fields["title"]
