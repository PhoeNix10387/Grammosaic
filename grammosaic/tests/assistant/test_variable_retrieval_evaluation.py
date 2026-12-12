"""Anchor metrics must not turn incomplete judgments into precision claims."""

import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "variable_retrieval_evaluation",
    Path(__file__).resolve().parents[2] / "scripts/check/variable_retrieval.py",
)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def test_possessive_noun_anchor_is_grounded_in_the_matching_section():
    from grammosaic.data.sources.foundation import FoundationData

    root = Path(__file__).resolve().parents[3] / "research-data"
    if not (root / "databases/wals/prepared/discovery.sqlite").is_file():
        pytest.skip("WALS discovery snapshot unavailable")
    catalog = FoundationData(root)
    concepts = json.loads(evaluation.FIXTURE.read_text())["concepts"]
    case = next(c for c in concepts if c["id"] == "possessive_noun_count")
    assert case["direct_targets"] == ["wals:58B"]
    assert set(case["scope_contrast"]["insufficient_measurements"]) == {"wals:58A", "wals:58B"}
    for language, question in case["queries"].items():
        assert question != case["scope_contrast"][language]
    [anchor] = [j for j in case["source_judgments"] if j["role"] == "direct"]
    for mid in case["scope_contrast"]["insufficient_measurements"]:
        sections = catalog.source_details(mid)["sections"]
        [coding] = [s for s in sections if s["content_role"] == "coding"]
        text = catalog.source_details(mid, section_id=coding["section_id"])["section"]["text"]
        assert (anchor["decisive_excerpt"] in text) == (mid == anchor["id"])


def test_partial_multi_target_recall_and_truncated_mrr():
    result = evaluation.metrics(
        ["unjudged", "bird", "background", "mammal"], ["bird", "mammal", "plant", "amphibian"]
    )
    assert result["target_recall_at_10"] == 0.5
    assert result["target_reciprocal_rank_at_10"] == 0.5
    assert result["target_ranks"]["plant"] is None
    assert "precision" not in result
    assert evaluation.metrics(["unjudged"], ["target"])["target_reciprocal_rank_at_10"] == 0


def test_paired_metrics_require_both_languages_and_separate_background_counts():
    rows = []
    for concept, language, recall, background in [
        ("paired", "en", 1, 2),
        ("paired", "zh", 0, 1),
        ("unpaired", "en", 1, 0),
    ]:
        stage = {
            "target_recall_at_10": recall,
            "target_reciprocal_rank_at_10": recall,
            "seconds": 1,
            "known_background_only_count_at_10": background,
        }
        rows.append(
            {
                "concept": concept,
                "language": language,
                "stages": {mode: stage for mode in ("lexical", "hybrid", "reranked")},
            }
        )
    result = evaluation.summarize(rows)["hybrid"]
    assert result["all"]["known_background_only_hits_at_10"] == 3
    assert result["paired"]["concepts"] == 1
    assert result["paired"]["both_languages_hit_at_10"] == 0
    assert result["paired"]["mean_zh_minus_en_recall"] == -1
