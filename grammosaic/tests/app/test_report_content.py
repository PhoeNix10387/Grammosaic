"""Authored passages and frozen report readings share one rendering-independent contract."""

import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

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
    judgment_citations=[{"claim_path": "answer", "record_id": "finding"}],
)
assert reading.judgment_citations[0].key == "answer:finding"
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
        answer=claim,
        findings=[
            {
                "title": "Distribution",
                "claim": claim,
                "artifacts": [
                    {
                        "run_id": "analysis",
                        "name": "counts.csv",
                        "comparison_refs": [{"record_id": "count", "comparison_index": 0}],
                    }
                ],
                "visualizations": [
                    {
                        "visualization_id": "regional",
                        "judgment_uses": [{"record_id": "scope", "question_id": "region"}],
                    }
                ],
            }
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
    assert frozen == {path: part.model_dump(mode="json") for path, part in draft.located_parts()}
    assert frozen["findings[0].visualizations[0]"]["judgment_uses"][0]["question_id"] == "region"
    frozen["findings[0].artifacts[0]"]["comparison_refs"][0]["comparison_index"] = -1
    with pytest.raises(ValidationError, match="comparison_index"):
        ReportDraft.model_validate(materials.narrative)
