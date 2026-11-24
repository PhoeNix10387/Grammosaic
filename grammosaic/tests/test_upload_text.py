from pathlib import Path

import pymupdf
import pytest

from grammosaic.research import upload_text


def _make_pdf(path: Path) -> None:
    with pymupdf.open() as pdf:
        first = pdf.new_page()
        first.insert_text((30, 130), "Lower block")
        first.insert_text((30, 40), "Nominal marking", fontname="hebo")
        pdf.new_page()
        last = pdf.new_page()
        last.insert_text((30, 40), "語順を記述する", fontname="japan")
        pdf.set_page_labels(
            [
                {"startpage": 0, "style": "r"},
                {"startpage": 2, "style": "D"},
            ]
        )
        pdf.set_toc([[1, "Overview", 1], [2, "Word order", 3]])
        pdf.save(path)


def test_index_preserves_page_coverage_bookmarks_and_passage_anchors(tmp_path):
    pdf_path = tmp_path / "source.pdf"
    index_path = tmp_path / "private # index.sqlite3"
    _make_pdf(pdf_path)

    summary = upload_text.build_index(pdf_path, index_path)
    assert summary == {
        "page_count": 3,
        "passage_count": 3,
        "bookmark_count": 2,
        "missing_pages": [2],
    }
    assert upload_text.contents(index_path) == {
        **summary,
        "pages": [
            {"page": 1, "label": "i", "passage_count": 2},
            {"page": 2, "label": "ii", "passage_count": 0},
            {"page": 3, "label": "1", "passage_count": 1},
        ],
        "bookmarks": [
            {"level": 1, "title": "Overview", "page": 1},
            {"level": 2, "title": "Word order", "page": 3},
        ],
    }

    [result] = upload_text.search(index_path, "NOMINAL  marking")
    assert result["passage_id"] == "p1-b1"
    assert result["page"] == 1
    assert result["page_label"] == "i"
    assert result["text"] == "Nominal marking"
    assert result["bbox"][0] == pytest.approx(30)
    assert result["bbox"][1] < 40
    assert upload_text.passage(index_path, "p1-b1") == result
    assert upload_text.passage(index_path, "p1-b2")["text"] == "Lower block"
    assert upload_text.passage(index_path, "p2-b1") is None
    assert [result["passage_id"] for result in upload_text.search(index_path, "語順")] == ["p3-b1"]
    assert upload_text.search(index_path, "%") == []
    assert upload_text.search(index_path, "  ") == []
    assert len(upload_text.search(index_path, "l", limit=1)) == 1
    assert upload_text.search_page(index_path, "l", offset=1, limit=1) == {
        "items": [upload_text.passage(index_path, "p1-b2")],
        "total": 2,
        "offset": 1,
        "limit": 1,
    }
    assert upload_text.search_page(index_path, "l", offset=2, limit=1) == {
        "items": [],
        "total": 2,
        "offset": 2,
        "limit": 1,
    }


def test_pdf_without_page_labels_exposes_only_the_physical_page(tmp_path):
    pdf_path = tmp_path / "source.pdf"
    index_path = tmp_path / "index.sqlite3"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 40), "Text")
        pdf.save(pdf_path)

    upload_text.build_index(pdf_path, index_path)
    assert upload_text.contents(index_path)["pages"] == [
        {"page": 1, "label": None, "passage_count": 1},
    ]
    [result] = upload_text.search(index_path, "text")
    assert (result["page"], result["page_label"]) == (1, None)


def test_failed_rebuild_preserves_the_published_index(tmp_path):
    pdf_path = tmp_path / "source.pdf"
    index_path = tmp_path / "index.sqlite3"
    _make_pdf(pdf_path)
    expected = upload_text.build_index(pdf_path, index_path)

    pdf_path.write_bytes(b"broken PDF")
    with pytest.raises(pymupdf.FileDataError):
        upload_text.build_index(pdf_path, index_path)

    assert upload_text.contents(index_path)["passage_count"] == expected["passage_count"]
    assert {path.name for path in tmp_path.iterdir()} == {"source.pdf", "index.sqlite3"}
