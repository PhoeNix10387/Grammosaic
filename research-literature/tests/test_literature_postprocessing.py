import asyncio
import json

import pytest

from research_literature.preparation.postprocessing import (
    ResponsesRefinementClient,
    content_without_refinements,
)


class Provider:
    def __init__(self, output):
        self.output = output
        self.calls = []

    async def structured(self, **kwargs):
        self.calls.append(kwargs)
        return json.dumps(self.output), {"response_format": "json_schema"}


def test_table_array_wrapped_in_responses_json_schema():
    provider = Provider({"result": [0, 1]})
    adapter = ResponsesRefinementClient(provider)
    result = asyncio.run(
        adapter.request_validated_json(
            operation="cross_page_table_cell_merge",
            prompt="table cells",
            validator=lambda v: v if v == [0, 1] else None,
            temperature=0.1,
        )
    )
    assert result == [0, 1]
    assert provider.calls[0]["schema"]["type"] == "object"
    assert provider.calls[0]["thinking"] == "disabled"
    assert adapter.records[0]["validated"]


@pytest.mark.parametrize("output", [{"0": 2}, {"result": {"0": 1}}, {"result": {"0": True}}])
def test_invalid_title_response_is_not_silently_accepted(output):
    adapter = ResponsesRefinementClient(Provider(output))
    with pytest.raises(ValueError):
        asyncio.run(
            adapter.request_validated_json(
                operation="title_leveling",
                prompt="titles",
                validator=lambda v: v,
                temperature=0.7,
            )
        )


def test_preservation_comparison_detects_text_changes_but_allows_levels():
    original = {"pages": [{"content": "ɲ < 0.05", "level": 1}]}
    refined = {"pages": [{"content": "ɲ < 0.05", "level": 2}]}
    assert content_without_refinements(original) == content_without_refinements(refined)
    refined["pages"][0]["content"] = "n > 0.05"
    assert content_without_refinements(original) != content_without_refinements(refined)


def test_heading_review_preserves_uncertainty_and_rejects_missing_candidates():
    from research_literature.preparation.heading_review import build_prompt, candidates, validate

    document = {
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {"type": "paragraph_title", "index": 0, "content": "2014", "level": 2},
                    {"type": "text", "index": 1, "content": "Foreword"},
                ],
            }
        ]
    }
    rows = candidates(document)
    assert rows[0]["after"][0]["text"] == "Foreword"
    assert "not necessarily a heading" in build_prompt(rows, document)
    decision = {"0:0": {"status": "uncertain", "level": None, "reason": "Insufficient context"}}
    assert validate(decision, rows) == decision
    with pytest.raises(ValueError):
        validate({}, rows)
    decision["0:0"]["level"] = 2
    with pytest.raises(ValueError):
        validate(decision, rows)


def test_heading_review_envelope_and_validation():
    from research_literature.preparation.heading_review import validate

    rows = [{"id": "3:7"}]
    value = {"3:7": {"status": "non_heading", "level": None, "reason": "Signature after foreword"}}
    adapter = ResponsesRefinementClient(Provider({"result": value}))
    assert (
        asyncio.run(
            adapter.request_validated_json(
                operation="heading_review",
                prompt="Candidates:\n" + json.dumps(rows),
                validator=lambda v: validate(v, rows),
                temperature=0.1,
            )
        )
        == value
    )


def test_heading_batches_preserve_identity_and_bound_context():
    from research_literature.preparation.heading_review import build_prompt, review_batches

    rows = [{"id": str(i), "text": "x" * 10} for i in range(101)]
    batches = list(review_batches(rows))
    assert [len(b) for b in batches] == [48, 48, 5]
    assert [r for b in batches for r in b] == rows
    prompt = build_prompt(
        batches[-1],
        {"pages": []},
        outline=rows,
        preceding=[("47", {"status": "heading", "level": 2})],
    )
    assert "Full-document candidate outline" in prompt and "Previous reviewed" in prompt


def test_real_heading_schema_lists_only_current_batch_ids():
    from research_literature.preparation.heading_review import build_prompt

    provider = Provider({"result": {"0:0": {"status": "heading", "level": 2, "reason": "Section"}}})
    prompt = build_prompt(
        [{"id": "0:0", "text": "Section"}], {"pages": []}, outline=[{"id": "9:9", "text": "Other"}]
    )
    asyncio.run(
        ResponsesRefinementClient(provider).request_validated_json(
            operation="heading_review", prompt=prompt, validator=lambda v: v, temperature=0.1
        )
    )
    schema = provider.calls[0]["schema"]["properties"]["result"]
    assert schema["required"] == ["0:0"] and set(schema["properties"]) == {"0:0"}
    assert schema["additionalProperties"] is False


def test_table_prompt_replaces_misleading_three_flag_example():
    provider = Provider({"result": [0, 0, 0, 0]})
    prompt = (
        '上一页表格最后一个数据行：\n["a","b","c","d"]\n\n'
        '当前页表格第一个数据行：\n["e","f","g","h"]\n\n输出示例：\n[0,1,0]'
    )
    asyncio.run(
        ResponsesRefinementClient(provider).request_validated_json(
            operation="cross_page_table_cell_merge",
            prompt=prompt,
            validator=lambda v: v,
            temperature=0.1,
        )
    )
    schema = provider.calls[0]["schema"]["properties"]["result"]
    assert schema["minItems"] == schema["maxItems"] == 4
    assert "[0,1,0]" not in provider.calls[0]["messages"][0]["content"]


def test_native_contract_failure_is_recorded_without_format_regeneration():
    from research_literature.preparation.heading_review import build_prompt, validate

    rows = [{"id": "0:0", "text": "Methods"}]
    provider = Provider(
        {"result": {"0:0": {"status": "paragraph_title", "level": None, "reason": "Source label"}}}
    )
    adapter = ResponsesRefinementClient(provider)
    with pytest.raises(ValueError):
        asyncio.run(
            adapter.request_validated_json(
                operation="heading_review",
                prompt=build_prompt(rows, {"pages": []}),
                validator=lambda v: validate(v, rows),
                temperature=0.1,
            )
        )
    assert len(provider.calls) == 1
    assert adapter.records[0]["validation_error"]


def test_whole_book_prompt_has_one_document_root_and_consistent_chapter_rules():
    from research_literature.preparation.heading_review import PROMPT_VERSION, build_prompt

    prompt = build_prompt([{"id": "72:0", "text": "Goals and methods"}], {"pages": []})
    assert PROMPT_VERSION == "heading-review-3"
    assert "Contents entries (including Part and chapter entries) are non_heading" in prompt
    assert "Never reject every fragment" in prompt
    assert "chapters\nare level 2, never level 3" in prompt
    assert "never a new document_title" in prompt
    assert "Parts at level 2, chapters at level 3" in prompt
    assert "Without Parts use chapters at level 2" in prompt
    assert "Keywords and ORCID labels are non_heading" in prompt
