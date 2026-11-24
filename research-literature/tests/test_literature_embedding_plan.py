import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from research_literature.preparation.embedding_plan import prepare
from research_literature.reading.identity import check_block, sha256
from research_literature.search.profile import PROFILE


def block(identity, role="body", text="Evidence"):
    return {
        "id": identity,
        "document_id": "doc",
        "role": role,
        "searchable": role == "body",
        "search_text": text,
        "semantic_text": text,
        "rerank_text": text,
    }


def test_context_cannot_leak_into_embedding_text():
    assert check_block(block("ctx", "context", ""), "doc") is None
    with pytest.raises(ValueError, match="Context-only"):
        check_block(block("ctx", "context", "table values"), "doc")
    with pytest.raises(ValueError, match="identity"):
        check_block(block("body"), "another-document")


@pytest.mark.parametrize(
    "length,status", [(12, "prepared_not_started"), (32769, "blocked_overlength")]
)
def test_preparation_freezes_rows_without_inference(tmp_path, monkeypatch, length, status):
    class Tokenizer:
        def encode(self, text, **kwargs):
            assert kwargs["truncation"] is False
            return [1] * length

    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(AutoTokenizer=SimpleNamespace(from_pretrained=lambda *a, **k: Tokenizer())),
    )
    library = tmp_path / "literature"
    library.mkdir()
    with sqlite3.connect(library / "catalog.sqlite") as db:
        db.execute("CREATE TABLE document_parsing_plans(payload TEXT)")
        db.execute(
            "INSERT INTO document_parsing_plans VALUES (?)",
            (
                json.dumps(
                    {
                        "document_id": "doc",
                        "selection_status": "active",
                        "eligibility": "eligible",
                        "search_allowed": True,
                        "file_sha256": "pdf",
                    }
                ),
            ),
        )
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    with sqlite3.connect(chunks / "chunks.sqlite") as db:
        db.execute("CREATE TABLE chunks(id TEXT, payload TEXT)")
        for b in [block("body"), block("ctx", "context", "")]:
            db.execute("INSERT INTO chunks VALUES (?,?)", (b["id"], json.dumps(b)))
    (chunks / "manifest.json").write_text(
        json.dumps(
            {
                "status": "complete_not_selected",
                "policy": "prose-only-v4",
                "documents": [
                    {
                        "document_id": "doc",
                        "file_sha256": "pdf",
                        "parse_sha256": "parse",
                        "relative_path": "chunks.sqlite",
                        "sqlite_sha256": sha256(chunks / "chunks.sqlite"),
                        "counts": {"prose_blocks": 1, "context_blocks": 1},
                    }
                ],
            }
        )
    )
    cache = tmp_path / "cache"
    for role in ["embedding", "reranker"]:
        spec = PROFILE[role]
        snap = (
            cache / ("models--" + spec["model"].replace("/", "--")) / "snapshots" / spec["revision"]
        )
        snap.mkdir(parents=True)
        (snap / "model.safetensors").write_bytes(b"fixture, never loaded")
    before = sha256(library / "catalog.sqlite")
    out = tmp_path / "prepared"
    result = prepare(library, chunks, cache, out)
    assert result["status"] == status
    assert result["statistics"]["prose_blocks"] == 1
    assert result["statistics"]["context_excluded"] == 1
    assert bool(result["oversized"]) == (length > 32768)
    assert sha256(library / "catalog.sqlite") == before
    with sqlite3.connect(out / "rows.sqlite") as db:
        assert db.execute("SELECT chunk_id,tokens FROM rows").fetchall() == [("body", length)]
    with pytest.raises(FileExistsError):
        prepare(library, chunks, cache, out)
