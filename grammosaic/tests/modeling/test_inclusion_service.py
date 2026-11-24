"""Saved inclusion views and source identities; no numerical model calls."""

import json
from pathlib import Path

import pytest

from grammosaic.modeling.methods import inclusion_service as service
from grammosaic.modeling.methods import relationship_runtime as storage
from grammosaic.modeling.methods.inclusion_types import InclusionMemberQuery
from tests.fixtures.modeling.inclusion import saved as saved  # noqa: F401


def test_result_members_and_sources_share_identity(saved, monkeypatch):
    inp, out, b = saved
    input_view = service._input_view
    constructions = []

    def counted_view(*args):
        constructions.append(args[-1])
        return input_view(*args)

    monkeypatch.setattr(service, "_input_view", counted_view)
    reader = service.open_inclusion(inp, out, **b)
    view = reader.result_view()
    assert view.input.language_observations == 2 and view.input.included_languages == 1
    assert (
        reader.read_location(view.y_odds_ratio.source)["median"]
        == view.y_odds_ratio.posterior.median
    )
    page = reader.page(InclusionMemberQuery(included=True), limit=1)
    assert page.filtered_languages == 1 and page.members[0].language_id == "b"
    assert reader.read_location(page.members[0].source)["language_id"] == "b"
    assert reader.page(InclusionMemberQuery(family_roots=[])).filtered_languages == 0
    with pytest.raises(ValueError, match="Unknown"):
        reader.page(InclusionMemberQuery(family_roots=["unknown"]))
    page.members[0].language_id = "changed"
    assert reader.page(InclusionMemberQuery(included=True)).members[0].language_id == "b"
    returned_input = reader.input_view()
    returned_input.y_codes["Y-1"] = 0
    returned_input.language_observations = 999
    assert reader.input_view() == view.input
    assert constructions == [b["expected_input_id"]]
    assert (
        service.read_inclusion_input_view(
            inp,
            expected_input_id=b["expected_input_id"],
            expected_relationship_input_id="relationship",
        )
        == view.input
    )


def test_wrong_research_and_changed_files_are_rejected(saved):
    inp, out, b = saved
    with pytest.raises(ValueError, match="another research"):
        service.open_inclusion(inp, out, **dict(b, expected_relationship_input_id="wrong"))
    with pytest.raises(ValueError, match="identity"):
        service.open_inclusion(inp, out, **dict(b, expected_result_id="wrong"))
    reader = service.open_inclusion(inp, out, **b)
    with (out / "members.csv").open("a") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="revoked"):
        reader.page()


def test_prepare_uses_common_sample_and_freezes_language_rows(tmp_path, monkeypatch):
    from grammosaic.modeling.methods import additive_service
    from grammosaic.modeling.methods.additive_support import collect_support
    from tests.fixtures.modeling.additive import reader_and_spec

    reader, spec = reader_and_spec(("nominal",))
    facts = collect_support(reader, spec)
    inp = tmp_path / "relationship"
    inp.mkdir()
    storage.save(inp / "contributions.json", facts["rows"])
    (inp / "prepared.rds").write_text("fixture numerical resource; no R")
    original = dict(
        specification=spec.model_dump(mode="json"), bindings=facts["bindings"], source_paths={}
    )
    monkeypatch.setattr(additive_service, "read_input", lambda *a, **kw: original)
    monkeypatch.setattr(
        storage,
        "build_phylogeny",
        lambda source, catalog, rows, *args: (
            dict(
                entries=[[i, i, 1.0] for i in range(len(rows))],
                shape=[len(rows), len(rows)],
                representation="exact_normalized_global_root_branch_increments",
            ),
            None,
            None,
        ),
    )
    view = service.prepare_inclusion_saved(
        reader,
        inp,
        tmp_path / "inclusion",
        expected_relationship_input_id="relationship",
        resources=object(),
    )
    assert view.y_codes == spec.y_codes
    assert view.included_languages == len({r["language_object_key"] for r in facts["rows"]})
    assert view.language_observations == len(reader.source.population.languages)
    assert not (tmp_path / "inclusion/fit.rds").exists()
    with pytest.raises(ValueError):
        service.prepare_inclusion_saved(
            reader,
            inp,
            tmp_path / "invalid-prior",
            expected_relationship_input_id="relationship",
            resources=object(),
            y_prior=dict(center=0.0, sd=0.0),
        )
    assert not (tmp_path / "invalid-prior").exists()


@pytest.mark.parametrize(
    "failure", ["invalid_result", "stop_after_sealing", "stop_during_read", None]
)
def test_fit_completion_requires_readable_result_and_honors_stop(
    saved, tmp_path, monkeypatch, failure
):
    inp, original_run, bindings = saved
    resource = tmp_path / "prepared.rds"
    resource.write_text("fixture; no R computation")
    meta = json.loads((inp / "input.json").read_text())
    meta.update(
        numerical_resource_path=str(resource),
        numerical_resource_sha256=storage.digest(resource),
        source_paths=dict(catalog="fixture-catalog"),
    )
    storage.save(inp / "input.json", meta)
    input_id = storage._seal(inp, service.INPUT_VERSION)["id"]
    result = json.loads((original_run / "result.json").read_text())
    result.update(input_id=input_id, mode_status=1 if failure == "invalid_result" else 0)
    monkeypatch.setattr(
        service, "open_analysis_context", lambda *a, **kw: bindings["catalog"]
    )

    def fake_run(action, source, output, **kwargs):
        assert action == "fit" and source == inp
        storage.save(output / "result.json", result)
        (output / "members.csv").write_bytes((original_run / "members.csv").read_bytes())
        (output / "fit.rds").write_text("fixture; no fit performed")

    monkeypatch.setattr(storage, "_run_r", fake_run)
    output = tmp_path / "new-run"
    read_finished = False
    read_view = service.read_inclusion_result_view

    def result_view(*args, **kwargs):
        nonlocal read_finished
        value = read_view(*args, **kwargs)
        read_finished = True
        return value

    monkeypatch.setattr(service, "read_inclusion_result_view", result_view)

    def stopped():
        return (failure == "stop_after_sealing" and (output / "manifest.json").exists()) or (
            failure == "stop_during_read" and read_finished
        )

    if failure is None:
        view = service.fit_inclusion_saved(
            inp, output, expected_input_id=input_id, stop_requested=stopped
        )
        assert view.input.input_id == input_id
        assert view.input.relationship_input_id == "relationship"
    else:
        expected_error = ValueError if failure == "invalid_result" else InterruptedError
        with pytest.raises(expected_error):
            service.fit_inclusion_saved(
                inp, output, expected_input_id=input_id, stop_requested=stopped
            )
    state = json.loads((output / "state.json").read_text())
    assert (
        state["status"]
        == {
            None: "complete",
            "invalid_result": "failed",
            "stop_after_sealing": "stopped",
            "stop_during_read": "stopped",
        }[failure]
    )


def test_language_area_overview_zero_unknown_and_source(saved):
    inp, out, bindings = saved
    reader = service.open_inclusion(inp, out, **bindings)
    view = reader.result_view()
    areas = {g.area: g for g in view.by_area}
    assert areas["A"].languages == 1 and areas["A"].not_included == 1
    assert areas["B"].included == 1
    assert areas["C"].languages == 0 and areas["C"].observed_rate is None
    assert view.area_catalog_id == "catalog" and view.area_unknown_languages == 0
    assert sum(g.languages for g in view.by_area) == view.input.language_observations
    assert reader.page(InclusionMemberQuery(language_areas=["B"])).members[0].language_id == "b"
    assert reader.page(InclusionMemberQuery(language_areas=["C"])).filtered_languages == 0
    assert reader.page(InclusionMemberQuery(language_areas=[])).filtered_languages == 0
    member = reader.page(InclusionMemberQuery(language_areas=["B"])).members[0]
    assert reader.read_location(member.area_source)["area"] == "B"
    with pytest.raises(ValueError, match="Unknown language Areas"):
        reader.page(InclusionMemberQuery(language_areas=["invalid"]))
    bindings["catalog"].by_key("b")["area"].update(state="no_reference_points", area=None)
    reader = service.open_inclusion(inp, out, **bindings)
    assert reader.result_view().area_unknown_languages == 1
    assert reader.page(InclusionMemberQuery(area_known=False)).members[0].language_id == "b"
    unknown = next(g for g in reader.result_view().by_area if g.area is None)
    assert unknown.languages == 1 and unknown.included == 1


def test_area_catalog_identity_and_coordinate_consistency(saved):
    inp, out, b = saved
    b["catalog"].id = "wrong"
    with pytest.raises(ValueError, match="catalog differs"):
        service.open_inclusion(inp, out, **b)
    b["catalog"].id = "catalog"
    b["catalog"].by_key("a")["analysis_point"]["latitude"] = 20.0
    with pytest.raises(ValueError, match="coordinates differ"):
        service.open_inclusion(inp, out, **b)


@pytest.mark.parametrize("kind", ["prior", "posterior"])
def test_predictive_calculation_attaches_reuses_and_preserves_sources(saved, monkeypatch, kind):
    from grammosaic.modeling.methods import inclusion_predictive as predictive

    inp, out, b = saved
    calls = []

    def run(phase, input_directory, output_directory, **kwargs):
        calls.append(phase)
        meta = json.loads((inp / "input.json").read_text())
        storage.save(
            output_directory / "probability-draws.json",
            dict(
                version="language-inclusion-joint-draws-v1",
                phase=phase,
                input_id=b["expected_input_id"],
                result_id=b["expected_result_id"] if phase == "posterior" else None,
                seed=42,
                draws=2,
                language_keys=["a", "b"],
                probabilities=[[0.2, 0.8], [0.9, 0.1]],
                complete_joint=True,
                component_coverage=["fixed", "phylogeny", "spatial"],
                sampling=dict(method="synthetic_joint_draws_not_inference"),
                actual_priors=dict(fixed=meta["priors"], dependence=meta["parameters"]),
                numerical_resources=dict(point_role="language_adopted_point"),
                seconds=0.0,
                runtime=dict(fixture=True),
            ),
        )

    monkeypatch.setattr(storage, "_run_r", run)
    args = dict(
        kind=kind,
        expected_input_id=b["expected_input_id"],
        expected_relationship_input_id="relationship",
        catalog=b["catalog"],
        draws=2,
        seed=42,
    )
    if kind == "posterior":
        args.update(result_directory=out, expected_result_id=b["expected_result_id"])
    value = predictive.calculate_inclusion_predictive(inp, **args)
    folder = (inp if kind == "prior" else out) / "predictive" / kind
    assert value.input.language_observations == 2
    assert value.groups[0].included_count.observed == 1
    assert len(value.members) == 2
    empty = next(g for g in value.groups if g.dimension == "language_area" and g.key == "C")
    assert empty.languages == 0 and empty.inclusion_rate is None
    assert empty.included_count.draws == (0.0, 0.0)
    assert not (folder / "probability-draws.json").exists()
    Path(json.loads((inp / "input.json").read_text())["numerical_resource_path"]).unlink()
    assert predictive.calculate_inclusion_predictive(inp, **args) == value
    assert calls == [kind]
    reader = service.open_inclusion(inp, out, **b)
    view = reader.result_view()
    assert getattr(view, kind + "_predictive") == "complete"
    check = next(c for c in view.predictive_checks if c.kind == kind)
    assert check.draw_count == 2 and check.check_id
    assert reader.read_location(check.source) == value.model_dump(mode="json")
    pointer = check.source.model_copy(update={"pointer": "/groups/0/included_count/observed"})
    assert reader.read_location(pointer) == 1
    with pytest.raises(ValueError, match="different draws/seed"):
        predictive.calculate_inclusion_predictive(inp, **dict(args, seed=43))
    with pytest.raises(ValueError, match="binding"):
        predictive.read_inclusion_predictive(folder, expected_input_id="other")


def test_predictive_summaries_keep_joint_groups_and_undefined_clustering(saved):
    import numpy as np

    from grammosaic.modeling.methods.inclusion_predictive import summarize_inclusion_predictive

    inp, out, b = saved
    reader = service.open_inclusion(inp, out, **b)
    probabilities = np.array([[0, 0], [1, 1], [0, 1], [1, 0]])
    args = dict(kind="prior", result_id=None, seed=42, sampling={}, provenance={})
    value = summarize_inclusion_predictive(
        reader.input_view(),
        reader.input_rows,
        reader.areas,
        reader.area_options,
        probabilities,
        **args,
    )
    assert value.groups[0].included_count.draws == (0.0, 2.0, 1.0, 1.0)
    assert value.geographic_clustering.undefined_draws == 2
    assert value.geographic_clustering.distribution.draws == (-1.0, -1.0)
    assert all(sum(counts) == 2 for counts in value.probability_histogram.counts_by_draw)
    reversed_value = summarize_inclusion_predictive(
        reader.input_view(),
        reader.input_rows[::-1],
        reader.areas,
        reader.area_options,
        probabilities[:, ::-1],
        **args,
    )
    assert reversed_value == value
    for fact in value.facts:
        root = value.model_dump(mode="json")
        for part in fact.pointer[1:].split("/"):
            root = root[int(part)] if isinstance(root, list) else root[part]
        assert root == fact.value


def test_predictive_stop_and_incomplete_joint_draws_do_not_publish(saved, monkeypatch):
    from grammosaic.modeling.methods import inclusion_predictive as predictive

    inp, out, b = saved

    def stop(*args, **kwargs):
        raise InterruptedError("Synthetic stop; no actual sampling")

    monkeypatch.setattr(storage, "_run_r", stop)
    args = dict(
        kind="prior",
        expected_input_id=b["expected_input_id"],
        expected_relationship_input_id="relationship",
        catalog=b["catalog"],
        draws=2,
        seed=42,
    )
    with pytest.raises(InterruptedError):
        predictive.calculate_inclusion_predictive(inp, **args)
    view = service.open_inclusion(inp, out, **b).result_view()
    assert view.prior_predictive == "stopped"
    assert view.predictive_checks[0].source is None

    def incomplete(phase, input_directory, output_directory, **kwargs):
        storage.save(
            output_directory / "probability-draws.json",
            dict(
                version="language-inclusion-joint-draws-v1",
                phase=phase,
                input_id=b["expected_input_id"],
                result_id=None,
                draws=2,
                seed=42,
                language_keys=["a", "b"],
                probabilities=[[0.2, 0.8], [0.9, 0.1]],
                complete_joint=False,
                component_coverage=["fixed"],
            ),
        )

    monkeypatch.setattr(storage, "_run_r", incomplete)
    with pytest.raises(ValueError, match="Joint inclusion draws"):
        predictive.calculate_inclusion_predictive(inp, **args)
    assert service.open_inclusion(inp, out, **b).result_view().prior_predictive == "failed"


def test_old_family_root_inclusion_input_is_rejected():
    with pytest.raises(ValueError, match="global-root BM"):
        service._relationship(dict(
            version=service.INPUT_VERSION,
            relationship_definition={},
            source_bindings={},
            phylogeny="exact_normalized_original_branch_increments",
        ))
