import json
import sqlite3

import pytest

from research_literature.preparation.chunking import source_units, validate_document
from research_literature.reading.chunks import ChunkReader


def sample(blocks, refined=False):
    parsed = {
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {
                        "type": kind,
                        "index": i,
                        "bbox": [0, 0, 1, 1],
                        "content": content
                        if isinstance(content, list)
                        else [{"type": "text", "content": content}],
                    }
                    for i, (kind, content) in enumerate(blocks)
                ],
            }
        ]
    }
    record = {
        "document_id": "doc",
        "work_id": "work",
        "file_sha256": "a" * 64,
        "preferred": "refined" if refined else "raw",
        "limitations": [{"kind": "known_limit"}],
    }
    return source_units(parsed, record, "b" * 64, [])[0]


def test_quote_preserves_nested_paths_and_rejects_changed_text(tmp_path):
    units = sample(
        [("text", [{"type": "text", "content": "ŋa"}, {"type": "text", "content": "my arrow"}])]
    )
    path = tmp_path / "trial.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("create table units(id text primary key,payload text)")
        db.execute("insert into units values (?,?)", (units[0]["id"], json.dumps(units[0])))
    reader = ChunkReader(path)
    unit = units[0]
    result = reader.quote(unit["id"], 0, len(unit["text"]), unit["text_sha256"])
    assert result["kind"] == "text" and result["role"] == "body"
    assert result["section"] == unit["section"]
    assert not result["continuous_source"]
    assert [x["text"] for x in result["fragments"]] == ["ŋa", "my arrow"]
    assert result["limitations"] == [{"kind": "known_limit"}]
    with pytest.raises(ValueError, match="checksum"):
        reader.quote(unit["id"], 0, 2, "wrong")
    reader.close()


@pytest.mark.parametrize(
    "paragraph",
    [
        "The definition applies to these cases. An important qualification follows here. " * 120,
        "这是一段没有空格而且很长的连续正文" * 160,
    ],
)
def test_only_forced_paragraph_splits_overlap_with_exact_source_coverage(paragraph):
    from copy import deepcopy

    from research_literature.preparation.prose_blocks import prose_blocks
    from research_literature.reading.text import budget

    units = sample([("text", paragraph), ("paragraph_title", "Next"), ("text", "Separate prose.")])
    blocks = prose_blocks(units)
    assert validate_document(units, blocks)
    repeated = [s for c in blocks for s in c["spans"] if "overlap_end" in s]
    assert repeated
    assert all(s["unit_id"] == units[0]["id"] for s in repeated)
    assert all(0 < budget(paragraph[s["start"] : s["overlap_end"]]) <= 80 for s in repeated)
    assert all(c["budget_units"] <= 900 for c in blocks if c["searchable"])
    corrupted = deepcopy(blocks)
    for c in corrupted:
        span = next((s for s in c["spans"] if "overlap_end" in s), None)
        if span:
            del span["overlap_end"]
            break
    with pytest.raises(ValueError, match="Lost or duplicated"):
        validate_document(units, corrupted)


def test_regular_paragraphs_do_not_gain_overlap():
    from research_literature.preparation.prose_blocks import prose_blocks

    units = sample(
        [("text", "A complete paragraph. " * 25), ("text", "A different paragraph. " * 25)]
    )
    blocks = prose_blocks(units)
    assert validate_document(units, blocks)
    assert not any("overlap_end" in s for c in blocks for s in c["spans"])


@pytest.mark.parametrize("paragraph", ["word " * 701, "word " * 1301, "无空格长段正文" * 200])
def test_long_paragraph_primary_fragments_are_balanced(paragraph):
    from research_literature.preparation.prose_blocks import paragraph_spans
    from research_literature.reading.text import budget

    spans = list(paragraph_spans(sample([("text", paragraph)])[0]))
    sizes = [budget(paragraph[s.get("overlap_end", s["start"]) : s["end"]]) for s in spans]
    assert len(spans) > 1
    assert min(sizes) >= 0.8 * max(sizes)
    assert max(budget(paragraph[s["start"] : s["end"]]) for s in spans) <= 700
    assert sum(sizes) == budget(paragraph)


def test_reviewed_non_heading_cannot_split_body_section():
    parsed = {
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {
                        "type": "paragraph_title",
                        "index": 0,
                        "content": [{"content": "1. Analysis"}],
                    },
                    {
                        "type": "text",
                        "index": 1,
                        "content": [{"content": "Evidence before entry."}],
                    },
                    {
                        "type": "paragraph_title",
                        "index": 2,
                        "content": [{"content": "2. Contents entry"}],
                    },
                    {"type": "text", "index": 3, "content": [{"content": "Evidence after entry."}]},
                ],
            }
        ]
    }
    record = {
        "document_id": "doc",
        "work_id": "work",
        "file_sha256": "a" * 64,
        "preferred": "refined",
        "limitations": [],
    }
    review = {
        "decisions": {
            "0:0": {"status": "heading", "level": 2, "reason": "body opening"},
            "0:2": {"status": "non_heading", "level": None, "reason": "contents entry"},
        }
    }
    units, structure = source_units(parsed, record, "b" * 64, [], review)
    assert units[1]["section"] == units[3]["section"]
    assert units[2]["kind"] == "paragraph_title"  # original remains readable
    assert "p1:b2" not in {n["anchor"] for n in structure["nodes"]}


def test_quote_requires_source_characters_and_integer_offsets(tmp_path):
    from research_literature.errors import InvalidQuotation

    (unit,) = sample([("text", ["a", "b"])])
    unit["navigation"] = "heading"
    path = tmp_path / "joined.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("create table units(id text primary key,payload text)")
        db.execute("insert into units values (?,?)", (unit["id"], json.dumps(unit)))
    reader = ChunkReader(path)
    try:
        assert unit["text"] == "a\nb"
        assert reader.quote(unit["id"], 0, 1, unit["text_sha256"])["navigation"] == "heading"
        for start, end in [(1, 2), (False, 1), (0, 1.0)]:
            with pytest.raises(InvalidQuotation):
                reader.quote(unit["id"], start, end, unit["text_sha256"])
    finally:
        reader.close()


def test_quote_uses_number_from_whole_unit_even_when_quote_starts_at_another(tmp_path):
    from research_literature.reading.chunks import located_block, unit_source

    unit, other = sample([("text", "(7a) ŋa cf. (8) text"), ("text", "See (7a) ŋa")])
    path = tmp_path / "examples.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("create table units(id text primary key,payload text)")
        db.execute("insert into units values (?,?)", (unit["id"], json.dumps(unit)))
    reader = ChunkReader(path)
    try:
        start = unit["text"].index("(8)")
        quote = reader.quote(unit["id"], start, len(unit["text"]), unit["text_sha256"])
    finally:
        reader.close()
    assert quote["text"] == "(8) text"
    assert quote["numbered_prefix"] == located_block(unit)["numbered_prefix"] == "(7a)"
    assert "numbered_prefix" not in located_block(other)
    assert quote["page"] == 1 and quote["anchor"] == "p1:b0"
    for key in ("representation_sha256", "file_sha256"):
        assert quote[key] == unit[key]
        with pytest.raises(ValueError, match=key):
            unit_source({**unit, key: "c" * 64}, quote)
