import json
import sqlite3

import pymupdf
import pytest

from research_literature.catalog.bibliography import initialize_bibliography
from research_literature.commands.preflight import disposition, freeze, inspect_pdf
from tests.fixtures.sources import fixture


def test_native_text_and_image_page_screening_never_claims_ocr(tmp_path):
    path = tmp_path / "mixed.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "A readable document with existing native text.")
    page = pdf.new_page()
    image = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    image.clear_with(128)
    page.insert_image(page.rect, pixmap=image)
    pdf.new_page()
    pdf.save(path)
    pdf.close()
    result = inspect_pdf(path)
    assert result["text_pages"] == 1
    assert result["image_only_pages"] == [2]
    assert result["sparse_or_blank_pages"] == [3]
    assert result["pages"] == 3


def test_holds_follow_physical_suitability_not_search_or_priority():
    row = {
        "document_id": "d",
        "status": "ready",
        "search_allowed": True,
        "parse_status": "complete",
    }
    good = {"readable": True, "text_pages": 1, "image_only_pages": []}
    assert disposition(row, good, "P3", {}) == ("native_text_candidate", [])
    route, reasons = disposition(row | {"search_allowed": False}, good, "P1", {"d": "font error"})
    assert route == "review_hold"
    assert set(reasons) == {"known_native_font_corruption"}
    assert disposition(row, good, "U", {})[0] == "native_text_candidate"
    assert (
        disposition(row | {"search_allowed": False}, good, "P1", {})[0] == "native_text_candidate"
    )


def test_freeze_keeps_catalogue_read_only_and_refuses_overwrite(tmp_path):
    root = tmp_path / "library"
    fixture(root)
    initialize_bibliography(root)
    selected = tmp_path / "classification.json"
    selected.write_text(
        json.dumps(
            {"records": [{"work_id": "work", "priority": "P2", "categories": ["data-resources"]}]}
        )
    )
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"known_document_issues": {}}))
    with sqlite3.connect(root / "catalog.sqlite") as db:
        before = list(db.iterdump())
    result = freeze(root, selected, policy, tmp_path / "frozen")
    assert result["works"] == 1
    assert result["routes"]["native_text_candidate"] == 1
    with sqlite3.connect(root / "catalog.sqlite") as db:
        assert list(db.iterdump()) == before
    with pytest.raises(ValueError, match="immutable"):
        freeze(root, selected, policy, tmp_path / "frozen")
