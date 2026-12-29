"""Keep the independent-method discovery guide executable without fitting."""

import importlib
import re

import pytest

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


def test_published_method_calls_use_the_actual_results_and_keep_the_estimate_fixed():
    guide = SkillRegistry().load("analysis", "methods")
    summary, comparison = re.findall(r"```python\n(.*?)\n```", guide["content"], re.S)

    # Only execute the examples shipped in the package, with local test data.
    data = dict(y=[0, 1, 1], weights=[2, 1, 1], groups=["A", "A", "B"])
    exec(summary, data)
    assert data["mean"] == 0.5
    assert data["se"] == pytest.approx(0.25)
    assert data["df"] == 1
    assert data["reason"] is None
    data["groups"] = ["A"] * 3
    exec(summary, data)
    assert data["mean"] == 0.5
    assert data["se"] is None
    assert data["reason"] == "insufficient_groups"

    rows = [dict(id="a", y=0, elpd_loo=-1), dict(id="b", y=1, elpd_loo=-3)]
    data = dict(
        old_rows=rows,
        new_rows=[dict(rows[1], elpd_loo=-1.5), dict(rows[0], elpd_loo=-0.5)],
        key_column="id",
        outcome="event",
        scale="binary",
        observation_unit="society",
        population="sample",
    )
    exec(comparison, data)
    assert data["difference"] == 2
    assert data["se"] == pytest.approx(1)
    assert data["result"]["score_semantics"]["observation_unit"] == "society"
