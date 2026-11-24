import pytest

from research_literature.preparation.structure import build_structure


def parsed(*rows):
    return {
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {
                        "index": i,
                        "type": kind,
                        "content": [{"type": "text", "content": text}],
                        "level": 2,
                    }
                    for i, (kind, text) in enumerate(rows)
                ],
            }
        ]
    }


def derive(document, outline=()):
    return build_structure(
        document, outline, document_sha256="a" * 64, representation_sha256="b" * 64
    )


def test_flat_numbered_titles_form_a_candidate_tree_and_own_tables():
    result = derive(
        parsed(
            ("paragraph_title", "2. Methods"),
            ("paragraph_title", "2.1. Sampling"),
            ("paragraph_title", "2.1.1. Exclusions"),
            ("table", "Values"),
        )
    )
    nodes = result["nodes"]
    assert [x["level"] for x in nodes] == [1, 2, 3]
    assert nodes[2]["parent_id"] == nodes[1]["id"]
    assert result["block_ownership"][-1]["section_id"] == nodes[2]["id"]


def test_missing_parent_does_not_create_a_confident_descendant():
    result = derive(
        parsed(
            ("paragraph_title", "2.1.1. Exclusions"),
            ("paragraph_title", "2.1.1.1. Sensitivity"),
            ("text", "Result"),
        )
    )
    assert all(x["status"] == "needs_review" for x in result["nodes"])
    assert result["block_ownership"][-1]["section_id"] is None


def test_unknown_heading_interrupts_ownership_and_numbering_context():
    result = derive(
        parsed(
            ("paragraph_title", "1. Introduction"),
            ("paragraph_title", "Appendix A"),
            ("text", "Appendix text"),
            ("paragraph_title", "1.1. Local numbering"),
        )
    )
    assert result["block_ownership"][2]["section_id"] is None
    assert result["nodes"][-1]["status"] == "needs_review"


def test_publisher_outline_resolves_unnumbered_subsection_at_same_page():
    result = derive(
        parsed(("paragraph_title", "Methods"), ("paragraph_title", "Sampling"), ("text", "Sample")),
        [(1, "Methods", 1), (2, "Sampling", 1)],
    )
    assert [x["status"] for x in result["nodes"]] == ["matched", "matched"]
    assert result["nodes"][1]["parent_id"] == result["nodes"][0]["id"]


def test_ambiguous_same_page_titles_and_unmatched_parent_remain_unresolved():
    result = derive(
        parsed(
            ("paragraph_title", "Methods"),
            ("text", "Other text"),
            ("paragraph_title", "Methods"),
            ("paragraph_title", "Sampling"),
        ),
        [(1, "Methods", 1), (2, "Sampling", 1)],
    )
    assert result["nodes"][0]["anchor"] is None
    assert result["nodes"][1]["status"] == "needs_review"
    assert result["block_ownership"][-1]["section_id"] is None


def test_split_chapter_number_title_is_one_boundary():
    result = derive(
        parsed(("paragraph_title", "Chapter 2"), ("paragraph_title", "Methods"), ("text", "Body")),
        [(1, "Chapter 2. Methods", 1)],
    )
    assert result["nodes"][0]["title_blocks"] == ["p1:b0", "p1:b1"]
    assert result["unresolved_headings"] == []
    assert result["block_ownership"][-1]["section_id"] == result["nodes"][0]["id"]


def test_split_number_without_outline_and_running_header():
    result = derive(
        parsed(
            ("paragraph_title", "Chapter 2"),
            ("paragraph_title", "Methods"),
            ("header", "3. Background"),
            ("text", "Body"),
        )
    )
    assert len(result["nodes"]) == 1
    assert result["nodes"][0]["title"] == "Chapter 2 Methods"
    assert result["block_ownership"][2]["section_id"] is None
    assert result["block_ownership"][-1]["section_id"] == result["nodes"][0]["id"]


def test_new_root_prevents_linking_to_old_numbering_scope():
    result = derive(
        parsed(
            ("paragraph_title", "1. First chapter"),
            ("paragraph_title", "1.1. Old section"),
            ("paragraph_title", "2. Second chapter"),
            ("paragraph_title", "1.1. Reset section"),
        )
    )
    assert result["nodes"][-1]["parent_id"] is None
    assert result["nodes"][-1]["status"] == "needs_review"


def test_reparse_changes_identity_and_duplicate_pages_are_rejected():
    d = parsed(("paragraph_title", "1. Introduction"))
    a = derive(d)
    b = build_structure(d, [], document_sha256="a" * 64, representation_sha256="c" * 64)
    assert a["nodes"][0]["id"] != b["nodes"][0]["id"]
    with pytest.raises(ValueError, match="Duplicate physical page"):
        derive({"pages": d["pages"] * 2})


def test_blank_pages_preserve_physical_addresses_and_section_context():
    d = parsed(("paragraph_title", "1. Introduction"))
    d["pages"].extend(
        [
            {"page_idx": 1},
            {"page_idx": 2, "blocks": [{"index": 0, "type": "text", "content": "Continuation"}]},
        ]
    )
    result = derive(d)
    assert result["block_ownership"][-1]["ref"] == "p3:b0"
    assert result["block_ownership"][-1]["section_id"] == result["nodes"][0]["id"]


def test_repeated_publisher_subtitle_is_preserved_but_matched_once():
    result = derive(
        parsed(
            ("paragraph_title", "Chapter 10"), ("paragraph_title", "Intercultural communication")
        ),
        [(1, "Chapter 10. Intercultural communication: Intercultural communication", 1)],
    )
    assert result["nodes"][0]["status"] == "matched"
    assert result["nodes"][0]["outline_repeated_subtitle"] is True
    assert ": Intercultural communication" in result["nodes"][0]["title"]


def test_numbered_contents_entries_do_not_become_body_sections():
    result = derive(
        parsed(("paragraph_title", "Table of contents"), ("paragraph_title", "1. Introduction")),
        [(1, "Table of contents", 1)],
    )
    assert len(result["nodes"]) == 1
    assert result["block_ownership"][-1]["section_id"] == result["nodes"][0]["id"]


def test_footnotes_are_retained_as_unanchored_notes_not_discardable_margins():
    result = derive(
        parsed(
            ("paragraph_title", "1. Introduction"),
            ("page_footnote", "Important qualification"),
            ("footer", "Publisher"),
        )
    )
    assert result["block_ownership"][1]["status"] == "unanchored_note"
    assert result["block_ownership"][1]["context_hint_id"] == result["nodes"][0]["id"]
    assert result["block_ownership"][2]["status"] == "marginal_content"
