"""Keep the independent-method discovery guide executable without fitting."""

import importlib
import re

from grammosaic.assistant.skills.registry import SkillRegistry


def test_prediction_check_sources_available_independently_of_calculation():
    from research_methods.method_references import method_references

    sources = SkillRegistry().load("analysis", "diagnostics")["method_references"]
    required = method_references("ppc-discrepancy", "predictive-check", "blocked-validation")
    assert all(source in sources for source in required)
    assert all(source["supports"] and source["url"] for source in sources)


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
