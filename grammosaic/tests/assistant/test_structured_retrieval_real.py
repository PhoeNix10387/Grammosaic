"""Real source text with synthetic vectors: retrieval/readback, not relevance evaluation."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from grammosaic.assistant.tools.handlers.variables import VariablesTools
from grammosaic.assistant.variables.index import (
    TEXT_POLICY,
    VariableIndex,
    read_cards,
    sha256,
    split_entry,
)
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
from grammosaic.assistant.variables.search import VariableSearch, build_foundation_lexical
from grammosaic.data.variables.catalog import FoundationCatalog


def test_real_sources_controlled_vectors_return_directly_readable_evidence(tmp_path):
    root = Path(__file__).resolve().parents[3] / "research-data"
    if not (root / "databases/wals/prepared/discovery.sqlite").exists():
        pytest.skip("Installed discovery sources unavailable")
    catalog = FoundationCatalog(root)
    mids = {
        "grambank:variable:GB059",
        "dplace:variable:EA066",
        "wals:variable:144A",
        "wals:variable:144B",
        "wals:variable:144F",
    }
    links = [row for row in catalog.discovery_records("links") if row["measurement_id"] in mids]
    section_ids = {row["section_id"] for row in links}

    class Selected:
        fingerprint = catalog.fingerprint
        check = catalog.check

        def discovery_records(self, kind):
            if kind == "links":
                return iter(links)
            if kind == "sections":
                return (
                    row
                    for row in catalog.discovery_records(kind)
                    if row["section_id"] in section_ids
                )
            return (row for row in catalog.discovery_records(kind) if row["measurement_id"] in mids)

    lexical = tmp_path / "lexical.sqlite"
    build_foundation_lexical(Selected(), lexical)
    entries = read_cards(lexical)

    def tokenizer(value, **kwargs):
        return {"input_ids": list(value)}

    rows = [
        {"entry_index": index, **span}
        for index, (_, entry, _) in enumerate(entries)
        for span in split_entry(entry, tokenizer)
    ]
    vectors = np.zeros((len(rows), VARIABLE_PROFILE["embedding"]["dimension"]), dtype=np.float32)
    vectors[:, 0] = 1  # deliberately uniform: exercise plumbing, make no ranking-quality claim
    np.save(tmp_path / "vectors.npy", vectors)
    (tmp_path / "rows.json").write_text(json.dumps(rows))
    (tmp_path / "plan.json").write_text("{}")
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "release": "controlled-real-text",
                "profile": VARIABLE_PROFILE,
                "text_policy": TEXT_POLICY,
                "entries": len(entries),
                "chunks": len(rows),
                "lexical_sha256": sha256(lexical),
                "files": {
                    name: sha256(tmp_path / name)
                    for name in ("lexical.sqlite", "vectors.npy", "rows.json", "plan.json")
                },
            }
        )
    )
    index = VariableIndex(tmp_path)
    encoder = SimpleNamespace(encode=lambda query: vectors[0])
    documents = []

    class Reranker:
        def score(self, query, texts):
            documents.extend(texts)
            return [1] * len(texts)

    hits = index.search("obligatory double negation", encoder, limit=5, reranker=Reranker())
    assert len(hits) == 5
    assert len({hit["card"]["id"] for hit in hits}) == 5
    # Regression: 144F previously reached reranking as a shared table of contents
    # while its own definition was absent from every reranking document.
    target = next(entry for _, entry, _ in entries if entry["id"].startswith("wals:variable:144F:"))
    target_rows = [r for r in rows if entries[r["entry_index"]][0] == target["id"]]
    assert "obligatory double negation" in target["text"].lower()
    assert "Map 144F shows" in target["text"]
    assert all(
        any(target["text"][r["start"] : r["end"]] in doc for doc in documents) for r in target_rows
    )
    tools = VariablesTools()
    tools.evidence = catalog
    checked = 0
    for hit in hits:
        result = tools.search_hit(hit)
        assert "codes" not in result["card"] and "description" not in result["card"]
        for match in result["matches"]:
            span = match["span"]
            text = index.entries[span["entry_id"]]["text"]
            assert text[span["start"] : span["end"]] == match["excerpt"]
            read = match["read"]
            assert read["tool"] == "variables.read"
            assert read["arguments"]["ids"] == [hit["card"]["id"]]
            checked += 1
    assert checked == 5
    assert len(entries) == len(mids)
    assert all(entry["channel"] == "definition" for _, entry, _ in entries)

    source_hits = VariableSearch(lexical).lexical("negative", scope="sources", database="wals")
    source_checked = 0
    for hit in source_hits:
        for evidence in tools.search_hit(hit)["matches"]:
            read = evidence["read"]
            if read["tool"] != "variables.source":
                continue
            args = read["arguments"]
            section = catalog.foundation.source_details(
                args["ids"][0], section_id=args["section_id"]
            )["section"]
            span = evidence["span"]
            assert (
                section["text"][
                    span["source_start"] - section["start_offset"] : span["source_end"]
                    - section["start_offset"]
                ]
                == evidence["excerpt"]
            )
            source_checked += 1
    assert source_checked
