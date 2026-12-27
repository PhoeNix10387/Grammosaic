"""The native book importer preserves source content without installing a library."""

import csv
import json
import sqlite3

import pytest

from research_literature.commands.import_wals import build_book, sanitized
from research_literature.preparation.chunk_assets import verify_shard
from research_literature.preparation.parse_assets import ParseAssets
from research_literature.reading.chunks import ChunkReader


def csv_file(path, columns, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def fixture_cldf(tmp_path):
    root = tmp_path / "cldf"
    (root / "docs").mkdir(parents=True)
    csv_file(
        root / "chapters.csv",
        ["ID", "Name", "Number", "Contributor", "Citation", "Source"],
        [
            {
                "ID": "1",
                "Name": "Consonant Inventories",
                "Number": "1",
                "Contributor": "Ian Maddieson",
                "Citation": "Maddieson. 2013. Consonant Inventories.",
                "Source": "Smith-2000",
            },
            {
                "ID": "s4",
                "Name": "Genealogical Language List",
                "Number": "s4",
                "Contributor": "Matthew Dryer",
                "Citation": "Dryer. 2013. Genealogical Language List.",
            },
        ],
    )
    csv_file(
        root / "codes.csv",
        ["ID", "Parameter_ID", "Name"],
        [
            {"ID": "1A-1", "Parameter_ID": "1A", "Name": "Small"},
        ],
    )
    csv_file(root / "values.csv", ["Code_ID"], [{"Code_ID": "1A-1"}, {"Code_ID": "1A-1"}])
    (root / "sources.bib").write_text(
        "@book{Smith-2000,author={Smith, Jane},title={Sounds},year={2000}}"
    )
    (root / "StructureDataset-metadata.json").write_text(
        '{"dc:license":"https://creativecommons.org/licenses/by/4.0/"}'
    )
    (root / "genealogy.nex").write_text("#NEXUS")
    (root / "docs/chapter_1.html").write_text("""<html><body><div>
      <h2 id="local">1. Introduction</h2><a href="#local">Jump</a>
      <p>Preserve <i>inline</i> words and IPA /tʃ/.</p>
      <table><caption>Inventory sizes</caption>__values_1A__</table>
      <figure><img src="data:image/png;base64,YQ=="><figcaption>Figure A</figcaption></figure>
      <p>The complete final paragraph remains available.</p><script>bad()</script>
      </div></body></html>""")
    (root / "docs/chapter_s4.md").write_text(
        "Genealogical classification is a research judgment.\n\n"
        "## Families\n\nAll source text is retained."
    )
    return root


def test_complete_book_uses_common_assets_and_exact_quotes(tmp_path):
    source = fixture_cldf(tmp_path)
    output = tmp_path / "isolated"
    result = build_book(source, output, expected_chapters=2)
    assert result["counts"]["chapters"] == 2
    assert not (source / "catalog.sqlite").exists()
    assert not (output / "catalog.sqlite").exists()
    assets = ParseAssets(output)
    assets.verify(result["document"]["document_id"])
    parsed = assets.read(result["document"]["document_id"])
    assert parsed["location_kind"] == "chapter"
    assert len(parsed["pages"]) == 2
    native = (output / result["document"]["source_path"]).read_text()
    assert "__values_" not in native and "<td>Small</td><td>2</td>" in native
    assert "data:image/png;base64,YQ==" in native
    assert "<script" not in native and "bad()" not in native
    assert 'href="#chapter-1"' in native and 'id="chapter-1"' in native
    assert 'href="#chapter-s4"' in native and 'id="chapter-s4"' in native
    assert 'id="chapter-1-local"' in native and 'href="#chapter-1-local"' in native
    assert "sources.bib" in result["document"]["source_provenance"]["inputs"]
    assert not (output / "sources").exists()
    assert "Smith, Jane" in native and "Sounds" in native
    shard = output / "chunks" / result["chunk"]["relative_path"]
    assert verify_shard(shard, result["document"]["document_id"], result["chunk"]["plan_id"])
    reader = ChunkReader(shard)
    with sqlite3.connect(shard) as db:
        units = [json.loads(row[0]) for row in db.execute("SELECT payload FROM units")]
    unit = next(u for u in units if "inline words" in u["text"])
    assert unit["text"] == "Preserve inline words and IPA /tʃ/."
    assert unit["section_path"][:2] == [result["work"]["title"], "Consonant Inventories"]
    assert unit["location"]["citation"].startswith("Maddieson")
    quoted = reader.quote(unit["id"], 0, len(unit["text"]), unit["text_sha256"])
    assert quoted["text"] == unit["text"] and quoted["continuous_source"]
    reader.close()
    assert any(u["kind"] == "ref_text" and "Sounds" in u["text"] for u in units)
    assert any("complete final paragraph" in u["text"] for u in units)
    assert any("All source text is retained" in u["text"] for u in units)
    from research_literature.reading.identity import sha256

    assert result["source_inputs"]["docs/chapter_s4.md"] == sha256(source / "docs/chapter_s4.md")
    with pytest.raises(FileExistsError):
        build_book(source, output, expected_chapters=2)


def test_missing_contribution_fails_before_staging(tmp_path):
    source = fixture_cldf(tmp_path)
    output = tmp_path / "isolated"
    with pytest.raises(ValueError, match="Expected 152"):
        build_book(source, output)
    assert not output.exists()


def test_html_disables_active_content_and_dangerous_urls():
    document = str(
        sanitized("""<p onclick="bad()">Safe <a href="javascript:bad()">link</a></p>
        <iframe src="https://example.com"></iframe><img src="data:text/html,bad">
        <img src="data:image/png;base64,YQ=="><script>bad()</script>""")
    )
    assert "onclick" not in document and "javascript:" not in document
    assert "<script" not in document and "<iframe" not in document
    assert "data:text/html" not in document
    assert "data:image/png;base64,YQ==" in document


def test_existing_full_bibliography_is_not_duplicated(tmp_path):
    from pycldf.sources import Sources

    source = fixture_cldf(tmp_path)
    entry = str(Sources.from_file(source / "sources.bib")["Smith-2000"])
    chapter = source / "docs/chapter_1.html"
    chapter.write_text(chapter.read_text().replace("</div>", "<p>" + entry + "</p></div>"))
    output = tmp_path / "isolated"
    result = build_book(source, output, expected_chapters=2)
    native = (output / result["document"]["source_path"]).read_text()
    assert native.count(entry) == 1


def test_broken_local_fragments_are_reported_and_preserved(tmp_path):
    source = fixture_cldf(tmp_path)
    path = source / "docs/chapter_1.html"
    path.write_text(
        path.read_text().replace(
            "</body>",
            '<a name="target"></a><a href="#target">OK</a><a href="#missing">Missing</a></body>',
        )
    )
    output = tmp_path / "isolated"
    result = build_book(source, output, expected_chapters=2)
    assert result["broken_fragments"] == [{"chapter_id": "1", "href": "#missing"}]
    assert result["counts"]["broken_fragments"] == 1
    assert 'href="#chapter-1-missing"' in (output / result["document"]["source_path"]).read_text()
