"""Synthetic shared inputs and saved-result comparisons; no inference or services."""

import json
import math
from copy import deepcopy

import numpy as np
import pytest
from research_methods import execution as storage

from grammosaic.data.samples.analysis_wide import write_analysis_wide
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods import additive_service as service
from grammosaic.modeling.methods import model_comparison as comparison
from grammosaic.modeling.methods.additive_support import collect_support
from tests.fixtures.modeling.additive import reader_and_spec
from tests.fixtures.modeling.additive_saved import frozen


def specs_without_dependencies(original, *, background=False):
    value = original.model_dump(mode="json")
    value["parameters"] = dict(phylogeny=None, spatial=None)
    if background:
        value.update(terms=[], society_collection_id=None)
    return c.Specification.model_validate(value)


def test_union_support_fixes_weights_scales_without_unused_requirements():
    reader, original = reader_and_spec(("continuous", "continuous"))
    left = specs_without_dependencies(original)
    right = left.model_copy(update={"terms": [left.terms[0]]})
    reader.source.rows[0]["X2__status"] = "no_observation"
    reader.source.rows[0]["X2"] = None
    # One language still has another actual society; weight must become 1 there.
    sample = comparison.common_sample(reader, [left, right])
    pairs = {(r["language_object_key"], r["society_object_key"]) for r in sample["contributions"]}
    facts = [collect_support(reader, s, common_pairs=pairs) for s in (left, right)]
    assert len(sample["contributions"]) == 15
    assert len(facts[0]["rows"]) == len(facts[1]["rows"]) == 15
    assert facts[0]["terms"][0].resolved_scale == facts[1]["terms"][0].resolved_scale
    assert [r["weight"] for r in facts[0]["rows"]] == [r["weight"] for r in facts[1]["rows"]]
    assert sum(r["weight"] == 1 for r in sample["contributions"]) == 1


def test_group_sample_intersects_all_alternatives_and_renormalizes_once():
    reader, original = reader_and_spec(("continuous", "continuous"))
    first, second = [
        specs_without_dependencies(original).model_copy(update={"terms": [term]})
        for term in original.terms
    ]
    baseline = specs_without_dependencies(original, background=True)
    for i, variable in enumerate(("X1", "X2")):
        reader.source.rows[i * 2][variable + "__status"] = "no_observation"
        reader.source.rows[i * 2][variable] = None
    pair_samples = [comparison.common_sample(reader, [baseline, s]) for s in (first, second)]
    group_sample = comparison.common_sample(reader, [baseline, first, second])
    assert len(group_sample["contributions"]) == 14
    assert all(len(pair["contributions"]) == 15 for pair in pair_samples)
    assert sum(row["weight"] == 1 for row in group_sample["contributions"]) == 2
    assert comparison.common_sample(reader, [second, baseline, first]) == group_sample


def test_background_common_prepare_uses_language_rows_and_real_social_provenance(
    tmp_path, monkeypatch
):
    reader, original = reader_and_spec(("continuous",))
    left = specs_without_dependencies(original, background=True)
    right = specs_without_dependencies(original)
    reader.source.rows[0]["X1__status"] = "no_observation"
    reader.source.rows[0]["X1"] = None
    source = tmp_path / "source"
    write_analysis_wide(reader.header, reader.table, source)
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)
    views = comparison.prepare_common_saved(
        source,
        tmp_path / "catalog",
        [left, right],
        [tmp_path / "left", tmp_path / "right"],
        resources=None,
    )
    metas = [
        service.read_input(tmp_path / name, expected_input_id=view.input_id)
        for name, view in zip(("left", "right"), views, strict=True)
    ]
    rows = [
        json.loads((tmp_path / name / "contributions.json").read_text())
        for name in ("left", "right")
    ]
    assert views[0].input_id != views[1].input_id
    assert views[0].sample.contributions == 8
    assert views[1].sample.contributions == 15
    assert all(row["society_object_key"] is None for row in rows[0])
    assert metas[0]["comparison_sample"] == metas[1]["comparison_sample"]
    assert not comparison._comparability(metas[0], rows[0], metas[1], rows[1])
    assert not (tmp_path / "left" / "mesh.json").exists()
    assert not (tmp_path / "left" / "phylogeny_basis.mtx").exists()


@pytest.mark.parametrize("changed", ["weight", "y", "observation", "language", "society"])
def test_same_count_is_not_same_sample(changed):
    reader, spec = reader_and_spec(("continuous",))
    facts = collect_support(reader, spec)
    rows = facts["rows"]
    meta = dict(
        specification=spec.model_dump(mode="json"),
        likelihood="language_Bernoulli",
        derived_products={},
    )
    other = deepcopy(rows)
    if changed == "weight":
        other[0]["weight"] = 1
    elif changed == "y":
        other[0]["y"] = 1 - other[0]["y"]
    elif changed == "observation":
        other[0]["original_cells"][spec.y_id]["observation"]["pointer"] = "/different"
    elif changed == "language":
        other[0]["language_object_key"] = "different"
    else:
        other[0]["society_object_key"] = "different"
    assert comparison._comparability(meta, rows, meta, other)


def test_swapping_social_cells_within_one_language_changes_the_predictor():
    reader, spec = reader_and_spec(("continuous",))
    rows = collect_support(reader, spec)["rows"]
    changed = deepcopy(rows)
    a, b = [
        r["original_cells"]
        for r in changed
        if r["language_object_key"] == rows[0]["language_object_key"]
    ]
    a["X1"], b["X1"] = b["X1"], a["X1"]
    meta = dict(specification=spec.model_dump(mode="json"), likelihood="language_Bernoulli")
    reasons = comparison._comparability(meta, rows, meta, changed)
    assert reasons == ["X1 的冻结测量值或观察来源不同。"]


def test_y_event_and_processing_changes_are_not_scored():
    reader, spec = reader_and_spec(("continuous",))
    rows = collect_support(reader, spec)["rows"]
    meta = dict(
        specification=spec.model_dump(mode="json"),
        likelihood="language_Bernoulli",
        derived_products={},
    )
    changed = deepcopy(meta)
    changed["specification"]["y_codes"] = {k: 1 - v for k, v in spec.y_codes.items()}
    assert comparison._comparability(meta, rows, changed, rows)
    changed = deepcopy(meta)
    changed["derived_products"]["X1"] = {"definition": "different transform"}
    assert comparison._comparability(meta, rows, changed, rows)


@pytest.mark.parametrize("decomposition", [False, True])
def test_saved_pair_aligns_elpd_retains_bad_k_and_does_not_mutate(
    tmp_path, monkeypatch, decomposition
):
    directory, view, _, _ = frozen(tmp_path / "baseline", monkeypatch, ("nominal",))
    if decomposition:
        new_directory, new_view, _, _ = frozen(
            tmp_path / "decomposed", monkeypatch, ("nominal",), decomposition=True
        )
    else:
        new_directory, new_view = directory, view
    original_runner = storage.run_r

    def run(action, source, output, **kwargs):
        original_runner(action, source, output, **kwargs)
        if action != "fit":
            return
        raw = json.loads((output / "result.json").read_text())
        rows = json.loads((source / "contributions.json").read_text())
        outcomes = dict(sorted((row["language_object_key"], row["y"]) for row in rows))
        points = []
        new = output.name == "new"
        for i, (language, y) in enumerate(outcomes.items()):
            elpd = -3 + (i / 10 if new else 0)
            points.append(
                dict(
                    language_object_key=language,
                    y=y,
                    elpd_loo=elpd,
                    looic=-2 * elpd,
                    p_loo=0.1,
                    pareto_k=0.9 if new and i == 0 else 0.2,
                    psis_ess=100,
                )
            )
        raw["loo"] = dict(
            **{field: sum(p[field] for p in points) for field in ("elpd_loo", "looic", "p_loo")},
            observations=8,
            draws=2000,
            seed=20261021,
            pareto_k_threshold=min(1 - 1 / math.log10(2000), 0.7),
            bad_pareto_k_count=int(new),
            nonfinite_pareto_k_count=0,
            reliable=not new,
            mcse_elpd_loo=0.1,
            posterior_approximation="INLA_joint_configuration_posterior",
            loo_version="synthetic",
            pointwise=points,
        )
        storage.save(output / "result.json", raw)

    monkeypatch.setattr(storage, "run_r", run)
    results = [
        service.fit_saved(inp, tmp_path / name, expected_input_id=original.input_id)
        for inp, original, name in ((directory, view, "old"), (new_directory, new_view, "new"))
    ]
    before = [(tmp_path / name / "result.json").read_bytes() for name in ("old", "new")]
    reads = {"input": 0, "result": 0}
    for name, function in (("input", service.read_input), ("result", service.read_result)):

        def counted(*args, _name=name, _function=function, **kwargs):
            reads[_name] += 1
            return _function(*args, **kwargs)

        monkeypatch.setattr(service, "read_" + name, counted)
    value = comparison.compare_saved_results(
        directory,
        tmp_path / "old",
        new_directory,
        tmp_path / "new",
        old_input_id=view.input_id,
        new_input_id=new_view.input_id,
        old_result_id=results[0].result_id,
        new_result_id=results[1].result_id,
    )
    assert reads == {"input": 2, "result": 2}
    assert value.comparable
    assert value.elpd_new_minus_old == pytest.approx(2.8)
    assert value.paired_se == pytest.approx(np.sqrt(8 * np.var(np.arange(8) / 10, ddof=1)))
    assert not value.new.loo.result.reliable
    assert value.pointwise[0].new_pareto_k == 0.9
    assert value.old.contrasts == results[0].contrasts
    if decomposition:
        assert value.old.input.input_id != value.new.input.input_id
        assert value.old.family_decomposition is None
        assert value.new.family_decomposition is not None
        assert value.old.contrasts and not value.new.contrasts
        assert {p.estimand for p in value.old.parameters} == {"overall"}
        assert {p.estimand for p in value.new.parameters if p.variable_id} == {
            "within_family",
            "between_family",
        }
        assert "family_decomposition" in {d.field for d in value.differences}
        assert {relation.estimand for relation in value.new.family_decomposition.contrasts} == {
            "within_family",
            "between_family",
            "between_minus_within",
        }
        assert value.new.family_decomposition.reference_language_keys == [
            p.language_object_key for p in value.pointwise
        ]
    assert before == [(tmp_path / name / "result.json").read_bytes() for name in ("old", "new")]


def test_score_read_verifies_consumed_artifacts_and_exact_seals(tmp_path, monkeypatch):
    directory, view, _, _ = frozen(tmp_path / "baseline", monkeypatch, ("nominal",))
    output = tmp_path / "result"
    result = service.fit_saved(directory, output, expected_input_id=view.input_id)

    def read(**kwargs):
        return comparison.read_comparison_member(
            directory, output, input_id=view.input_id, result_id=result.result_id, **kwargs
        )

    original = read(for_comparison_scores=False)
    endpoint = comparison.compare_prediction_scores(original, original)["old"]["input"]
    assert endpoint["measurements"] == [
        {"variable_id": m.variable_id, "name": m.name} for m in view.measurements
    ]
    assert "design" not in endpoint
    fit = output / "fit.rds"
    fit.write_bytes(b"unrelated fit bytes")
    assert read() == original
    with pytest.raises(ValueError, match="fit.rds"):
        read(for_comparison_scores=False)

    for path in (
        directory / "input.json",
        directory / "codebooks.json",
        directory / "contributions.json",
        output / "result.json",
        output / "authorization.json",
        output / "input-summary.json",
        output / "input-manifest.json",
        output / "input-contributions.json",
        output / "weights-audit.json",
        output / "model-audit.json",
    ):
        data = path.read_bytes()
        path.write_bytes(data + b" ")
        with pytest.raises(ValueError, match=path.name):
            read()
        path.write_bytes(data)

    # Resealing changed unused bytes also changes the original result identity.
    storage.seal(output, c.RESULT_VERSION)
    with pytest.raises(ValueError, match="version/identity"):
        read()


def test_distinct_outcomes_freeze_same_members_with_their_own_values(tmp_path, monkeypatch):
    from grammosaic.data.measurements.semantics import default_interpretation
    from tests.fixtures.modeling.additive import fixture, prepared

    source, catalog, spec, _ = fixture(("continuous",))
    second = deepcopy(source.variables[0])
    second.description.id = "Y2"
    second.source_reference.id = "Y2"
    second.interpretations = [default_interpretation(second.description)]
    second.records.pop(0)
    second.records[0].code = "one"
    second.records[0].value = "1"
    source.variables.append(second)
    reader, spec = prepared(source, catalog, spec)
    first = specs_without_dependencies(spec)
    second = first.model_copy(update={"y_id": "Y2"})
    source_dir = tmp_path / "source"
    write_analysis_wide(reader.header, reader.table, source_dir)
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)
    with pytest.raises(ValueError, match="same prepared source and Y event"):
        comparison.common_sample(reader, [first, second])

    sample = comparison.fixed_observation_samples(reader, [first, second])
    metas, rows = [], []
    for index, member in enumerate((first, second)):
        output = tmp_path / str(index)
        view = service.prepare_saved(
            source_dir,
            tmp_path / "catalog",
            member,
            output,
            resources=None,
            fixed_observations=(sample, index),
        )
        metas.append(service.read_input(output, expected_input_id=view.input_id))
        rows.append(json.loads((output / "contributions.json").read_text()))
        assert view.sample.contributions == 14
        assert all(row["original_language_id"] != "a" for row in rows[-1])
        assert {row["weight"] for row in rows[-1]} == {0.5}
    assert metas[0]["fixed_observation_sample_id"] == metas[1]["fixed_observation_sample_id"]
    assert [row["y"] for row in rows[0] if row["original_language_id"] == "b"] == [0, 0]
    assert [row["y"] for row in rows[1] if row["original_language_id"] == "b"] == [1, 1]
    assert "Y 事件定义或观察单位不同。" in comparison._comparability(
        metas[0], rows[0], metas[1], rows[1]
    )
