import copy
import sqlite3

import pytest

from research_literature.catalog.curation import apply_curation, parsing_plan, parsing_plans
from research_literature.catalog.source_store import SourceStore
from tests.fixtures.curation import inputs


def test_atomic_import_queries_and_idempotence_preserve_bibliography(tmp_path):
    root, labels, docs = inputs(tmp_path)
    with sqlite3.connect(root / "catalog.sqlite") as db:
        old = db.execute("SELECT * FROM works").fetchall()
    assert apply_curation(root, "one", labels, docs, {}, {})["changed"]
    assert not apply_curation(root, "one", labels, docs, {}, {})["changed"]
    store = SourceStore(root)
    assert store.work("work")["classification"]["priority"] == "P1"
    assert len(store.classifications(category="data-resources", priority="P1")) == 1
    assert store.classifications(priority="P2") == []
    assert parsing_plans(root)[0]["recommended_tier"] == "advanced"
    with sqlite3.connect(root / "catalog.sqlite") as db:
        assert db.execute("SELECT * FROM works").fetchall() == old
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("fault", ["duplicate", "category", "file", "state", "missing"])
def test_bad_or_stale_inputs_leave_catalogue_unchanged(tmp_path, fault):
    root, labels, docs = inputs(tmp_path)
    if fault == "duplicate":
        labels["records"] *= 2
    if fault == "category":
        labels["records"][0]["categories"] = ["guessed-new-category"]
    if fault == "file":
        docs[0]["sha256"] = "wrong"
    if fault == "state":
        docs[0]["search_allowed"] = False
    if fault == "missing":
        labels["records"] = []
    with pytest.raises(ValueError):
        apply_curation(root, "one", labels, docs, {}, {})
    with sqlite3.connect(root / "catalog.sqlite") as db:
        assert not db.execute("SELECT 1 FROM curation_batches").fetchone()
        assert not db.execute("SELECT 1 FROM document_parsing_plans").fetchone()


def test_unselected_copy_stays_suppressed(tmp_path):
    root, labels, docs = inputs(tmp_path)
    with sqlite3.connect(root / "catalog.sqlite") as db:
        db.execute(
            "UPDATE work_selections SET status='bibliographic_only',selected_document_id=NULL"
        )
    apply_curation(root, "one", labels, docs, {}, {})
    assert parsing_plans(root) == []
    (plan,) = parsing_plans(root, include_suppressed=True)
    assert plan["selection_status"] == plan["execution_status"] == "suppressed"


def test_revision_requires_current_version_and_keeps_prior_release(tmp_path):
    root, labels, docs = inputs(tmp_path)
    apply_curation(root, "one", labels, docs, {}, {})
    changed = copy.deepcopy(labels)
    changed["records"][0]["priority"] = "P2"
    with pytest.raises(ValueError):
        apply_curation(root, "one", changed, docs, {}, {})
    with pytest.raises(ValueError):
        apply_curation(root, "two", changed, docs, {}, {})
    assert SourceStore(root).work("work")["classification"]["priority"] == "P1"
    apply_curation(root, "two", changed, docs, {}, {}, expected_batch="one")
    with sqlite3.connect(root / "catalog.sqlite") as db:
        assert db.execute("SELECT count(*) FROM curation_batches").fetchone()[0] == 2
    assert parsing_plans(root)[0]["recommended_tier"] == "standard"


def test_parse_eligibility_is_not_a_priority_search_or_newness_gate():
    doc = {
        "document_id": "d",
        "work_id": "w",
        "sha256": "hash",
        "search_allowed": False,
        "parse_status": "unparsed",
        "screening": {"readable": True, "pages": 1000, "text_pages": 990, "image_only_pages": [1]},
    }
    plan = parsing_plan(doc, "U", {})
    assert plan["eligibility"] == "eligible"
    assert plan["recommended_tier"] == "standard"
    assert not plan["search_allowed"]
    assert "long_document_monitor_during_execution" in plan["cautions"]
    assert (
        parsing_plan(doc, "P1", {"known_document_issues": {"d": "bad font"}})["eligibility"]
        == "hold"
    )
    assert parsing_plan(doc | {"parse_status": "pending_ocr"}, "P1", {})["eligibility"] == "hold"
    assert (
        parsing_plan(doc | {"screening": {"readable": True, "text_pages": 0}}, "P2", {})[
            "eligibility"
        ]
        == "hold"
    )
