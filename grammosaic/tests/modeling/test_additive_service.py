"""Synthetic frozen/executor lifecycle; actual R prepare tested separately, never real fitting."""

import json

import pytest
from research_methods import execution as storage

from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods import additive_service
from grammosaic.modeling.methods import additive_service as service
from tests.fixtures.modeling.additive import COMBINATIONS
from tests.fixtures.modeling.additive_saved import (
    frozen,
)


def test_extended_scope_is_frozen_in_input_identity_and_contribution_reader(tmp_path, monkeypatch):
    directory, original, reader, spec = frozen(tmp_path, monkeypatch, ("continuous",))
    spec.scope.excluded_family_roots = []
    spec.scope.excluded_society_areas = ["B"]
    spec.scope.glottocodes = [
        reader.catalog_contexts()[reader.source.population.languages[0].object_key]["glottocode"]
    ]
    output = tmp_path / "scoped-input"
    view = service.prepare_saved(
        tmp_path / "source", tmp_path / "catalog", spec, output, resources=None
    )
    assert view.input_id != original.input_id
    saved = service.read_input(output, expected_input_id=view.input_id)
    assert saved["specification"]["scope"] == spec.scope.model_dump(mode="json")
    rows = service.read_contribution_page(output, expected_input_id=view.input_id)
    assert rows.total == 8
    assert {row.society_area_label for row in rows.rows} == {"A"}
    filtered = service.read_contribution_page(
        directory,
        expected_input_id=original.input_id,
        scope=spec.scope.model_dump(mode="json"),
    )
    assert filtered.total == 8
    assert (
        service.read_contribution_page(
            directory,
            expected_input_id=original.input_id,
            scope=dict(family_roots=None, society_areas=None, glottocodes=["absent"]),
        ).total
        == 0
    )


@pytest.mark.parametrize(
    "status,expected",
    [
        (None, "not_performed"),
        ("starting", "running"),
        ("running", "running"),
        ("complete", "complete"),
        ("failed", "failed"),
        ("stopped", "stopped"),
    ],
)
def test_result_composes_bound_predictive_states_without_changing_fit(
    tmp_path, monkeypatch, status, expected
):
    from grammosaic.modeling.methods import predictive_service

    directory, view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    output = tmp_path / "result"
    result = service.fit_saved(
        directory,
        output,
        expected_input_id=view.input_id,
        authorization_note="Synthetic unit test only",
    )
    original_bytes = (output / "result.json").read_bytes()
    monkeypatch.setattr(
        predictive_service,
        "read_predictive_review",
        lambda *a, **k: pytest.fail("No full predictive read"),
    )
    monkeypatch.setattr(
        predictive_service,
        "read_result",
        lambda *a, **k: pytest.fail("No recursive result read"),
    )
    for kind, parent, result_id in [
        ("prior", directory, None),
        ("posterior", output, result.result_id),
    ]:
        if status is None:
            continue
        target = parent / "predictive" / kind
        target.mkdir(parents=True)
        storage.save(
            target / "state.json", dict(status=status, input_id=view.input_id, result_id=result_id)
        )
        storage.save(
            target / "request.json",
            dict(
                kind=kind,
                expected_input_id=view.input_id,
                expected_result_id=result_id,
                result_directory=str(output.resolve()) if result_id else None,
            ),
        )
    actual = service.read_result_view(
        directory, output, expected_input_id=view.input_id, expected_result_id=result.result_id
    )
    assert actual.diagnostics.prior_predictive == expected
    assert actual.diagnostics.posterior_predictive == expected
    semantics = actual.quantity_semantics
    assert semantics["posterior_summary"]["point_statistic"] == "median"
    assert semantics["category_probability_difference"]["direction"] == "to_minus_from"
    assert semantics["relationship"]["log_odds_operation"] == "numerator_minus_denominator"
    assert semantics["relationship"]["odds_ratio_operation"] == "numerator_over_denominator"
    assert semantics["category_probability"]["reference_population"] == (
        "included_languages_equal_weight"
    )
    assert actual.model_copy(update={"diagnostics": result.diagnostics}) == result
    assert (output / "result.json").read_bytes() == original_bytes
    limits = {item.code: item.message for item in actual.input.limitations}
    assert "Y 可用为条件" in limits["y_conditioned_population"]
    assert "整个源数据库" in limits["y_conditioned_population"]
    assert (
        actual.input.terms[0].centered_prior.distribution == "joint_gaussian_on_sum_zero_subspace"
    )


@pytest.mark.parametrize("kinds", COMBINATIONS)
def test_freeze_read_and_joint_result_shapes_all_combinations(tmp_path, monkeypatch, kinds):
    directory, view, _, _ = frozen(tmp_path, monkeypatch, kinds)
    assert view.version == "relationship-input-view-v3"
    assert view.specification.observation_model == c.OBSERVATION_MODEL
    assert view.design.likelihood_unit == "original_language"
    assert additive_service.read_input_view(directory, expected_input_id=view.input_id) == view
    result = service.fit_saved(
        directory,
        tmp_path / "result",
        expected_input_id=view.input_id,
        authorization_note="Synthetic unit test only",
    )
    assert (
        additive_service.read_result_view(
            directory,
            tmp_path / "result",
            expected_input_id=view.input_id,
            expected_result_id=result.result_id,
        )
        == result
    )
    assert result.diagnostics.prior_sensitivity == "not_performed"
    assert result.ess.status == "not_computed"
    assert result.ess.label == "近似 ESS"
    assert result.ess.targets == view.planned_contrasts
    assert result.ess.estimates == []
    assert [item.definition for item in result.contrasts] == view.planned_contrasts
    assert all(contrast.interval.kind == "bayesian_posterior" for contrast in result.contrasts)
    for term in view.terms:
        if isinstance(term, c.IndexTermView):
            codes = [mapping.code_id for mapping in term.index_variable_mapping]
            comparisons = [
                item.definition
                for item in result.contrasts
                if item.definition.variable_id == term.variable_id
            ]
            assert {(item.numerator_code_id, item.denominator_code_id) for item in comparisons} == {
                (a, b) for a in codes for b in codes if a != b
            }
            assert term.centered_prior.pairwise_log_odds_sd == 1
            for m in term.index_variable_mapping:
                found = next(p for p in result.parameters if p.parameter == m.parameter)
                assert found.variable_id == term.variable_id and found.code_id == m.code_id
    for fact in result.facts:
        value = result.model_dump(mode="json")
        for part in fact.pointer[1:].split("/"):
            value = value[int(part)] if isinstance(value, list) else value[part]
        assert value == fact.value
    for contrast in result.contrasts:
        assert service.read_location(
            directory, contrast.source, result_directory=tmp_path / "result"
        )["value"]["odds_ratio"] == contrast.odds_ratio.model_dump(mode="json")


def test_all_original_observations_expansion_and_native_adopted_evidence_remain_locatable(
    tmp_path, monkeypatch
):
    directory, view, reader, _ = frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(
        service,
        "_validate_input",
        lambda *args: pytest.fail("Saved reads must not reconstruct input"),
    )
    page = service.read_contribution_page(directory, expected_input_id=view.input_id, limit=2)
    assert page.total == 16 and page.rows[0].weight == 1 / 2
    assert page.rows[0].society_native_point["state"] == "missing"
    assert page.rows[0].society_point["state"] == "valid"
    verify = storage.verify
    verifications = []

    def counted_verify(*args, **kwargs):
        verifications.append(args[0])
        return verify(*args, **kwargs)

    monkeypatch.setattr(storage, "verify", counted_verify)
    sources = service.read_contribution_sources(
        directory, reader, expected_input_id=view.input_id, contribution_index=0
    )
    assert verifications == [directory]
    assert (
        len(sources.original_sources) == 4 + 1 + 2
    )  # Y + 3 X, original wide row, two original objects.
    assert all(reader.read_location(loc) is not None for loc in sources.original_sources)
    filtered = service.read_contribution_page(
        directory,
        expected_input_id=view.input_id,
        scope=dict(family_roots=None, society_areas=["A"]),
    )
    assert filtered.total == 8 and all(row.weight == 1 / 2 for row in filtered.rows)
    assert filtered.changes_model_scope is False
    assert (
        service.read_measurement(directory, "X2", expected_input_id=view.input_id)["variable"][
            "value_domain"
        ]["declared_scale"]
        == "continuous"
    )
    assert "/private/" not in json.dumps(
        service.read_measurement(directory, "X2", expected_input_id=view.input_id)
    )
    with pytest.raises(ValueError, match="location does not exist"):
        service.read_location(
            directory, dict(input_id=view.input_id, artifact="input", pointer="/source_paths")
        )
    with pytest.raises(ValueError, match="location does not exist"):
        service.read_contribution_sources(
            directory, reader, expected_input_id=view.input_id, contribution_index=page.total
        )


def test_contribution_coverage_uses_full_filtered_population_and_original_weights(
    tmp_path, monkeypatch
):
    directory, view, _, _ = frozen(tmp_path, monkeypatch)
    meta = service.read_input(directory, expected_input_id=view.input_id)
    # Extend only the synthetic reader fixture: one language spans two Areas and
    # lacks family classification. No fitted result or research store is used.
    rows = json.loads((directory / "contributions.json").read_text())
    first_language = rows[0]["language_object_key"]
    first = [row for row in rows if row["language_object_key"] == first_language]
    assert len(first) == 2
    first[0]["society_area_label"] = "A"
    first[1]["society_area_label"] = "B"
    for row in first:
        row["family_root"] = None
    for row in rows:
        if row["family_root"] is not None:
            row["language_classification"]["language_classification_root_code"] = row["family_root"]
            row["language_classification"]["language_classification_root_name"] = "Frozen root name"
    storage.save(directory / "contributions.json", rows)
    monkeypatch.setattr(service, "read_input", lambda *a, **k: meta)

    page = service.read_contribution_page(directory, expected_input_id=view.input_id, limit=1)
    coverage = page.coverage
    assert len(page.rows) == 1 and page.total == coverage.totals.contributions == 16
    assert coverage.totals.languages == 8 and coverage.totals.societies == 16
    assert coverage.totals.weight_sum == 8
    unknown = next(group for group in coverage.by_family if group.key is None)
    assert unknown.label is None
    for group in coverage.by_family:
        if group.key is not None:
            original = next(row for row in rows if row["family_root"] == group.key)
            assert (
                group.label
                == original["language_classification"]["language_classification_root_name"]
            )
    assert (unknown.languages, unknown.societies, unknown.contributions, unknown.weight_sum) == (
        1,
        2,
        2,
        1,
    )
    assert sum(group.languages for group in coverage.by_society_area) == 9
    assert sum(group.weight_sum for group in coverage.by_society_area) == 8
    other_page = service.read_contribution_page(
        directory, expected_input_id=view.input_id, offset=10, limit=1
    )
    assert other_page.coverage == coverage
    filtered = service.read_contribution_page(
        directory,
        expected_input_id=view.input_id,
        scope={"family_roots": None, "society_areas": ["A"]},
        limit=1,
    )
    assert filtered.coverage.totals.contributions == filtered.total == 9
    assert filtered.coverage.totals.languages == 5
    assert filtered.coverage.totals.weight_sum == 4.5
    assert filtered.rows[0].weight == 0.5
    assert filtered.changes_model_scope is False
    empty = service.read_contribution_page(
        directory,
        expected_input_id=view.input_id,
        scope={"family_roots": None, "society_areas": None, "glottocodes": ["absent"]},
    )
    assert empty.coverage.totals.languages == empty.coverage.totals.contributions == 0
    assert empty.coverage.by_family == empty.coverage.by_society_area == []
    assert json.loads((directory / "contributions.json").read_text()) == rows
    # Conflicting original names must not be resolved by guessing or a live lookup.
    known = next(row for row in rows if row["family_root"] is not None)
    known["language_classification"]["language_classification_root_name"] = "Another frozen name"
    storage.save(directory / "contributions.json", rows)
    conflicting = service.read_contribution_page(
        directory, expected_input_id=view.input_id, limit=1
    )
    assert (
        next(
            group for group in conflicting.coverage.by_family if group.key == known["family_root"]
        ).label
        is None
    )


def test_frozen_measurement_and_adoption_survive_later_workspace_changes(tmp_path, monkeypatch):
    from grammosaic.data.measurements.store import content_reference

    directory, view, reader, _ = frozen(tmp_path, monkeypatch)
    original = reader.source.variables[0]
    identity = original.description.id
    expected_definition = original.description.model_dump(mode="json")
    expected_interpretations = [value.model_dump(mode="json") for value in original.interpretations]
    meta = service.read_input(directory, expected_input_id=view.input_id)
    expected_adoption = meta["execution_input"]
    expected_sample = meta["sample_members"]
    # Later research/preparation state cannot relabel an already frozen input.
    original.description.definition = "Later scientific definition"
    original.interpretations[0].statement = "Later adopted interpretation"
    reader.source.execution_input.materials[0].scope["family_roots"] = ["Later scope"]
    monkeypatch.setattr(
        service.FrozenPreparationReader,
        "open",
        lambda *a, **k: pytest.fail("Frozen input read reopened current preparation"),
    )
    measurement = service.read_measurement(directory, identity, expected_input_id=view.input_id)
    from grammosaic.app.relationships.contracts import AdditiveRelationshipMeasurement

    public = AdditiveRelationshipMeasurement.model_validate(measurement).model_dump(mode="json")
    assert public["measurement_ref"] == measurement["measurement_ref"]
    assert public["interpretations"] == expected_interpretations
    assert public["adoption"]["measurement"] == measurement["measurement_ref"]
    assert measurement["variable"] == expected_definition
    assert measurement["interpretations"] == expected_interpretations
    assert measurement["measurement_ref"] != content_reference(original.description).model_dump(
        mode="json"
    )
    located = service.read_location(directory, measurement["source"])["value"]
    assert located == expected_definition
    assert "source_metadata" not in located and "/private/" not in json.dumps(located)
    retained = service.read_input(directory, expected_input_id=view.input_id)
    assert retained["execution_input"] == expected_adoption
    assert retained["sample_members"] == expected_sample
    assert retained["model_scope"] == retained["specification"]["scope"]
    assert retained["bindings"]["source_preparation_id"] == view.bindings.source_preparation_id


def test_selected_input_and_stop_boundaries(tmp_path, monkeypatch):
    directory, view, _, _ = frozen(tmp_path, monkeypatch)
    for expected in ("", "another-input"):
        with pytest.raises(ValueError):
            service.fit_saved(directory, tmp_path / "run", expected_input_id=expected)
    with pytest.raises(InterruptedError):
        service.fit_saved(
            directory,
            tmp_path / "run",
            expected_input_id=view.input_id,
            stop_requested=lambda: True,
        )
    assert not (tmp_path / "run").exists()


def test_code_byte_differences_are_recorded_without_blocking_unchanged_inputs(
    tmp_path, monkeypatch
):
    directory, view, _, _ = frozen(tmp_path, monkeypatch)
    original_view = service._input_view
    monkeypatch.setattr(
        service,
        "_input_view",
        lambda *args: original_view(*args).model_copy(update={"execution_code_matches": False}),
    )
    runner = tmp_path / "runner.R"
    runner.write_text("# Synthetic executor fixture: harmless code-byte difference\n")
    monkeypatch.setattr(service, "RUNNER", runner)
    result = service.fit_saved(
        directory,
        tmp_path / "run",
        expected_input_id=view.input_id,
    )
    assert result.input.execution_code_matches is False
    evidence = json.loads((tmp_path / "run" / "authorization.json").read_text())
    assert evidence["execution_contract"] == c.CONTRACT
    assert evidence["runner_sha256"] == storage.digest(runner)
    assert evidence["execution_code"][
        "research_methods/models/binary/r/additive_runner.R"
    ] == storage.digest(runner)
    assert (
        evidence["runner_sha256"]
        != json.loads((directory / "input.json").read_text())["preparation_code"][
            "research_methods/models/binary/r/additive_runner.R"
        ]
    )


def test_saved_result_does_not_attach_to_another_input_and_result_audits_are_checked(
    tmp_path, monkeypatch
):
    directory, view, _, _ = frozen(tmp_path, monkeypatch)
    result = service.fit_saved(
        directory,
        tmp_path / "run",
        expected_input_id=view.input_id,
        authorization_note="Synthetic test only",
    )
    with pytest.raises(ValueError, match="identity"):
        service.read_result(
            tmp_path / "run", expected_input_id="input-current", expected_result_id=result.result_id
        )
    audit = json.loads((tmp_path / "run" / "weights-audit.json").read_text())
    audit["response_weights"][0], audit["response_weights"][1] = (
        0.2,
        0.05,
    )  # Same sum, different actual contribution weights.
    storage.save(tmp_path / "run" / "weights-audit.json", audit)
    manifest = storage.seal(tmp_path / "run", c.RESULT_VERSION)
    storage.save(
        tmp_path / "run" / "state.json",
        dict(status="complete", input_id=view.input_id, result_id=manifest["id"]),
    )
    with pytest.raises(ValueError, match="backend weights"):
        service.read_result(
            tmp_path / "run", expected_input_id=view.input_id, expected_result_id=manifest["id"]
        )


@pytest.mark.parametrize(
    "kinds",
    [
        ["continuous", "continuous", "continuous"],
        ["nominal", "nominal"],
        ["ordinal", "nominal", "continuous"],
    ],
)
def test_actual_r_prepare_checks_stack_constraints_priors_and_joint_lincomb_api_without_fitting(
    tmp_path, monkeypatch, kinds
):
    directory, view, _, _ = frozen(tmp_path, monkeypatch, kinds, run_r=True)
    audit = json.loads((directory / "design-audit.json").read_text())
    assert audit["verified"] and audit["fitted"] is False
    assert "actual_stack_columns" in audit["checks"]
    assert len(audit["backend"]["category_blocks"]) == sum(k != "continuous" for k in kinds)
    assert all(block["precision"] == 2 for block in audit["backend"]["category_blocks"])
    assert all(block["constraint"] for block in audit["backend"]["category_blocks"])
    assert view.sample.languages == 8 and view.sample.contributions == 16
    assert not (directory / "fit.rds").exists()


def test_codebook_reads_hash_only_the_material_they_use(tmp_path, monkeypatch):
    directory, view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    args = {"expected_input_id": view.input_id}
    variable = view.outcome.variable_id
    expected = service.read_measurement(directory, variable, **args)
    expected_all = service.read_fit_measurements(directory, **args)
    digest = storage.digest
    hashed = []

    def track(path):
        hashed.append(path.name)
        return digest(path)

    monkeypatch.setattr(storage, "digest", track)
    for name in ("prepared.rds", "contributions.json"):
        (directory / name).write_bytes(b"deliberately invalid original unconsumed by codebooks")
    assert service.read_measurement(directory, variable, **args) == expected
    assert service.read_fit_measurements(directory, **args) == expected_all
    assert set(hashed) == {"input.json", "codebooks.json"}
    with pytest.raises(ValueError, match="contributions.json"):
        service.read_input(directory, **args)
    (directory / "codebooks.json").write_bytes(b"invalid consumed codebook")
    with pytest.raises(ValueError, match="codebooks.json"):
        service.read_measurement(directory, variable, **args)
