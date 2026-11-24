import json
import sqlite3

import pytest

from research_literature.commands.classification_batch import (
    VERSION,
    adjudicate,
    compare,
    prepare,
    sha,
    verify,
)


def write(path, value):
    path.write_text(json.dumps(value))
    return path


@pytest.fixture
def prepared(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    with sqlite3.connect(catalog) as db:
        db.executescript("""
            CREATE TABLE works(work_id TEXT PRIMARY KEY,payload TEXT);
            CREATE TABLE documents(document_id TEXT,work_id TEXT,sha256 TEXT,
                source_path TEXT,status TEXT);
            CREATE TABLE source_passages(id TEXT,work_id TEXT,document_id TEXT,payload TEXT);
        """)
        for n in range(3):
            payload = {"title": f"Work {n}", "topics": ["old-answer"], "priority": "P1"}
            if n == 0:
                payload["source_abstract"] = {"text": "An explicit source abstract."}
            db.execute("INSERT INTO works VALUES (?,?)", (f"w{n}", json.dumps(payload)))
        db.execute("INSERT INTO documents VALUES ('d0','w0','hash','absent.pdf','suppressed')")
        db.execute("INSERT INTO source_passages VALUES ('p0','w0','d0','{}')")
    standard = tmp_path / "standard.md"
    standard.write_text(f"版本：{VERSION}")
    context = tmp_path / "context.md"
    context.write_text("Shared project purpose")
    before = sha(catalog)
    bundle = tmp_path / "bundle"
    manifest = prepare(catalog, bundle, standard, context, batch_size=2)
    assert sha(catalog) == before
    return bundle, manifest, catalog, standard, context


def outputs(prepared):
    bundle, manifest, *_ = prepared
    rows = [
        {
            "work_id": "w0",
            "standard_version": VERSION,
            "categories": ["data-resources"],
            "priority": "P2",
            "reason": "Resource definitions for variable inspection.",
            "basis": [
                {
                    "kind": "source-passage",
                    "locator": "passage:p0",
                    "note": "Read the existing source passage.",
                }
            ],
            "unresolved": [],
        },
        {
            "work_id": "w1",
            "standard_version": VERSION,
            "categories": [],
            "priority": "U",
            "reason": "Source content unavailable.",
            "basis": [],
            "unresolved": ["Need source text."],
        },
    ]
    result = []
    for coder in ["a", "b"]:
        result.append(
            write(
                bundle.parent / f"{coder}.json",
                {
                    "bundle_id": manifest["bundle_id"],
                    "batch_id": "B001",
                    "coder": coder,
                    "model": "gpt-6-sol",
                    "reasoning_effort": "low",
                    "context_started_at_epoch": 0,
                    "started_at_epoch": 1,
                    "completed_at_epoch": 2,
                    "standard_version": VERSION,
                    "records": rows,
                },
            )
        )
    return result


def test_preparation_blinds_old_answers_and_preserves_every_work(prepared):
    bundle, m, catalog, standard, context = prepared
    assert m["classification_started"] is False
    assert m["counts"]["works"] == 3
    assert m["counts"]["works_without_local_file"] == 2
    assert m["counts"]["document_states"] == {"suppressed": 1}
    assert m["counts"]["works_without_abstract_or_passages"] == 2
    assert m["batches"] == [{"batch_id": "B001", "works": 2}, {"batch_id": "B002", "works": 1}]
    assert not list(bundle.glob("coder*"))
    with sqlite3.connect(bundle / "evidence.sqlite") as db:
        assert "old-answer" not in db.execute("SELECT payload FROM works LIMIT 1").fetchone()[0]
        assert "priority" not in db.execute("SELECT payload FROM works LIMIT 1").fetchone()[0]
    assert verify(bundle)["bundle_id"] == m["bundle_id"]
    with pytest.raises(ValueError, match="exists"):
        prepare(catalog, bundle, standard, context)


def test_tampered_input_stops_reuse(prepared):
    bundle, *_ = prepared
    (bundle / "context.md").write_text("Changed purpose")
    with pytest.raises(ValueError, match="Frozen input changed"):
        verify(bundle)


@pytest.mark.parametrize("corruption", ["duplicate", "foreign_passage", "unknown_category"])
def test_invalid_coding_cannot_reach_comparison(prepared, corruption):
    bundle, *_ = prepared
    a, b = outputs(prepared)
    d = json.loads(b.read_text())
    if corruption == "duplicate":
        d["records"][1] = d["records"][0]
    elif corruption == "foreign_passage":
        d["records"][1]["basis"] = d["records"][0]["basis"]
    else:
        d["records"][0]["categories"] = ["invented"]
    write(b, d)
    with pytest.raises(ValueError):
        compare(bundle, "B001", a, b)


def test_disagreement_cannot_be_silently_merged_and_stale_verdict_rejected(prepared):
    bundle, *_ = prepared
    a, b = outputs(prepared)
    d = json.loads(b.read_text())
    d["records"][0]["priority"] = "P1"
    write(b, d)
    result = compare(bundle, "B001", a, b)
    assert result["disagreements"] == ["w0"]
    decisions = {
        k: result[k] for k in ["bundle_id", "batch_id", "standard_version", "coder_sha256"]
    }
    decisions["records"] = []
    with pytest.raises(ValueError, match="Every disagreement"):
        adjudicate(bundle, "B001", a, b, decisions)
    final = dict(d["records"][0], decision_reason="Substantive source role merits priority review.")
    decisions["records"] = [final]
    adjudicated = adjudicate(bundle, "B001", a, b, decisions)
    assert adjudicated["applied"] is False
    assert adjudicated["records"][0]["priority"] == "P1"
    assert adjudicated["remaining_additional_review"] == ["w1"]
    d["records"][0]["reason"] = "Changed after verdict."
    write(b, d)
    with pytest.raises(ValueError, match="different inputs"):
        adjudicate(bundle, "B001", a, b, decisions)


def test_bibliography_alone_does_not_authorize_determinate_grade(prepared):
    bundle, *_ = prepared
    a, b = outputs(prepared)
    d = json.loads(b.read_text())
    d["records"][0]["basis"] = [{"kind": "bibliography", "locator": "w0", "note": "Title only"}]
    write(b, d)
    with pytest.raises(ValueError, match="actual source content"):
        compare(bundle, "B001", a, b)


@pytest.mark.parametrize(
    "corruption", [None, "foreign_work", "wrong_hash", "empty_pages", "zero_page", "bool_page"]
)
def test_pdf_reading_is_bound_to_document_identity_and_pages(prepared, corruption):
    bundle, *_ = prepared
    a, b = outputs(prepared)
    d = json.loads(b.read_text())
    basis = {
        "kind": "local-pdf-text",
        "locator": "d0",
        "sha256": "hash",
        "pages": [1, 2],
        "note": "Read abstract and introductory text.",
    }
    d["records"][0]["basis"] = [basis]
    if corruption == "foreign_work":
        d["records"][1]["basis"] = [basis]
    elif corruption == "wrong_hash":
        basis["sha256"] = "other"
    elif corruption == "empty_pages":
        basis["pages"] = []
    elif corruption == "zero_page":
        basis["pages"] = [0]
    elif corruption == "bool_page":
        basis["pages"] = [True]
    write(b, d)
    if corruption:
        with pytest.raises(ValueError, match="Local PDF"):
            compare(bundle, "B001", a, b)
    else:
        assert compare(bundle, "B001", a, b)["disagreements"] == []
