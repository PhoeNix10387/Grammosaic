import pytest
from research_literature.catalog.bibliography import doi
from research_literature.catalog.metadata_sources import normalize_crossref

from grammosaic.app.report_narrative import source_entry
from grammosaic.research.bibliography import known_doi
from grammosaic.research.knowledge.scope import _works
from grammosaic.research.source_locations import web_source
from grammosaic.research.upload_metadata import _doi


@pytest.mark.parametrize(
    "value, identifier, path",
    [
        ("https://doi.org/10.1234/A?view=1#p2", "10.1234/a", "10.1234/a"),
        ("http://dx.doi.org/10.1234%2FA%23B?view=1", "10.1234/a#b", "10.1234/a%23b"),
        ("10.1234/A#B", "10.1234/a#b", "10.1234/a%23b"),
        ("10.1234/A%23B", "10.1234/a%23b", "10.1234/a%2523b"),
        ("DOI: 10.1234/A?B;", "10.1234/a?b;", "10.1234/a%3Fb%3B"),
    ],
)
def test_doi_round_trip(value, identifier, path):
    link = "https://doi.org/" + path
    fields = normalize_crossref({"DOI": value})
    assert fields["doi"] == _doi(value) == known_doi({"doi": value}) == identifier
    assert fields["bibliographic_url"] == link
    assert doi(link) == web_source(link, None)["doi"] == identifier
    assert f'href="{link}"' in source_entry(identifier)
    source = {"address": {"type": "publication", "doi": value}, "context": {"works": [link]}}
    assert list(_works(source)) == ["doi:" + identifier] * 2


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "https://doi.org/other",
        "https://doi.org/10.1234/a%FF",
        "see 10.1234/a",
        "https://example.org/10.1234/a",
    ],
)
def test_unsupported_identifiers_do_not_match(value):
    assert "doi" not in normalize_crossref({"DOI": value})
    assert not list(_works({"address": {"type": "publication", "doi": value}}))
    assert _doi(value or "") is None
