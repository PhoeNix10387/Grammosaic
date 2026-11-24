"""Anchor metrics must not turn incomplete judgments into precision claims."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "variable_retrieval_evaluation",
    Path(__file__).resolve().parents[2] / "scripts/check/variable_retrieval.py",
)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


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
