"""Authored passages and frozen report readings share one rendering-independent contract."""

import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from grammosaic.errors import ConflictError
from grammosaic.research.claims import Claim
from grammosaic.research.report_content import ReportDraft, located_parts
from grammosaic.research.report_contracts import ReportMaterials


def test_report_and_discussion_content_load_without_the_app_or_assistant():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys

for name in ("grammosaic.app", "grammosaic.assistant", "markdown_it"):
    sys.modules[name] = None

from grammosaic.research.report_content import ReportScience
from grammosaic.research.report_contracts import ReportDiscussion

science = ReportScience.model_validate_json('{"results": [], "calculations": []}')
assert science.editions == []
reading = ReportDiscussion(
    id="edition", research_id="study", title="Word order", created_at="2026-12-01",
    publication="published",
    judgment_citations=[{"claim_path": "p_0000000000000001", "record_id": "finding"}],
)
assert reading.judgment_citations[0].key == "p_0000000000000001:finding"
""",
        ],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
    )


def test_frozen_claims_and_captions_keep_their_paths_and_separate_judgment_uses():
    claim = Claim(
        text="The estimate is regional.", basis="inference", evidence_refs=[], qualification=""
    )
    draft = ReportDraft(
        title="Word order by region",
        blocks=[
            {"kind": "paragraph", "claims": [claim]},
            {"kind": "heading", "title": "Distribution"},
            {"kind": "paragraph", "claims": [claim]},
            {
                "kind": "artifact",
                "run_id": "analysis",
                "name": "counts.csv",
                "comparison_refs": [{"record_id": "count", "comparison_index": 0}],
            },
            {
                "kind": "visualization",
                "visualization_id": "regional",
                "judgment_uses": [{"record_id": "scope", "question_id": "region"}],
            },
        ],
    )
    materials = ReportMaterials(
        research={
            "id": "study",
            "title": draft.title,
            "question": "",
            "notes": "",
            "version": 1,
            "bag": [],
        },
        records=[],
        delegations=[],
        narrative=draft,
    )
    assert draft.judgment_record_ids() == {"count", "scope"}
    frozen = dict(located_parts(materials.narrative))
    assert len(frozen) == 4
    assert frozen == {path: part.model_dump(mode="json") for path, part in draft.located_parts()}
    assert frozen[draft.blocks[4].id]["judgment_uses"][0]["question_id"] == "region"
    frozen[draft.blocks[3].id]["comparison_refs"][0]["comparison_index"] = -1
    with pytest.raises(ValidationError, match="comparison_index"):
        ReportDraft.model_validate(materials.narrative)


def test_saved_positions_are_required_before_any_id_is_allocated(monkeypatch):
    from copy import deepcopy

    draft = ReportDraft(title="Study", blocks=[
        {"kind": "heading", "title": "Findings"},
        {"kind": "paragraph", "claims": [{"text": "Uncertain", "basis": "unknown"}]},
        {"kind": "artifact", "run_id": "r", "name": "counts.csv"},
        {"kind": "visualization", "visualization_id": "map"},
    ])
    saved = draft.model_dump(mode="json")
    monkeypatch.setattr(
        "grammosaic.research.report_content.uuid4",
        lambda: pytest.fail("allocated a position while reading an edition"),
    )
    assert ReportDraft.from_saved(saved) == draft
    for index in range(len(saved["blocks"]) + 1):
        damaged = deepcopy(saved)
        blocks = damaged["blocks"]
        part = blocks[index] if index < len(blocks) else blocks[1]["claims"][0]
        del part["id"]
        with pytest.raises(ConflictError, match="原版 HTML"):
            ReportDraft.from_saved(damaged)
        assert "id" not in part
    with pytest.raises(ConflictError, match="引用位置"):
        ReportDraft.from_saved(saved, citations=[{"claim_path": saved["blocks"][0]["id"]}])
    saved["blocks"][1]["id"] = saved["blocks"][0]["id"]
    with pytest.raises(ConflictError):
        ReportDraft.from_saved(saved)
