"""Keep the independent-method discovery guide executable without fitting."""

import importlib
import re

from grammosaic.assistant.skills.registry import SkillRegistry


def test_method_sources_follow_the_saved_predictive_check():
    from grammosaic.assistant.workflows.predictive_feedback import predictive_overview

    base = "result:check#/data/value"
    def sources(kind, status):
        saved = {"edition": "a" * 64, "kind": kind, "value": {"status": status}}
        overview = predictive_overview(saved, base)
        return {r["url"] for r in overview.get("method_references", [])}

    assert not sources("posterior", "probabilities_only")
    prior = sources("prior", "replicated_data_check")
    assert prior == {"https://mc-stan.org/docs/stan-users-guide/posterior-predictive-checks.html"}
    assert sources("posterior", "replicated_data_check") > prior


def test_documented_independent_method_entry_points_exist():
    content = SkillRegistry().load("analysis", "methods")["content"]
    paths = set(re.findall(r"`(research_methods\.[\w.]+)`", content))
    assert paths
    for path in paths:
        try:
            importlib.import_module(path)
        except ModuleNotFoundError as exc:
            # Missing dependencies must not masquerade as a missing entry point.
            assert exc.name == path, (path, exc)
            module, name = path.rsplit(".", 1)
            assert callable(getattr(importlib.import_module(module), name)), path


def test_discoverable_summary_example_runs_without_research_state():
    from research_methods.descriptive import weighted_distribution

    result = weighted_distribution("continuous", [(1.0, 1.0), (3.0, 1.0)])
    assert result["numeric"]["mean"] == 2.0
    assert result["valid_units"] == 2
