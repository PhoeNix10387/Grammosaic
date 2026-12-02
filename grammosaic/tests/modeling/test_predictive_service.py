import json
import shutil

import numpy as np
import pytest

from grammosaic.modeling.methods import predictive_service as service
from grammosaic.modeling.methods.additive_contracts import OBSERVATION_MODEL
from grammosaic.modeling.methods.predictive_service import shared_language_replications
from tests.fixtures.modeling.additive import reader_and_spec


@pytest.mark.parametrize(
    "artifact,field",
    [
        ("state", "input_id"),
        ("state", "result_id"),
        ("request", "expected_input_id"),
        ("request", "expected_result_id"),
        ("request", "kind"),
    ],
)
def test_predictive_status_rejects_wrong_saved_binding(tmp_path, artifact, field):
    records = dict(
        state=dict(status="complete", input_id="input", result_id="result"),
        request=dict(
            kind="posterior",
            expected_input_id="input",
            expected_result_id="result",
            result_directory=str(tmp_path.resolve()),
        ),
    )
    records[artifact][field] = "other"
    for name, value in records.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(value))
    with pytest.raises(ValueError, match="binding"):
        service.read_predictive_status(
            tmp_path,
            kind="posterior",
            expected_input_id="input",
            expected_result_id="result",
        )


@pytest.mark.parametrize("wrong_identity", [None, "input", "result"])
def test_relocated_predictive_status_verifies_actual_result_without_rewriting_provenance(
    tmp_path, monkeypatch, wrong_identity
):
    from grammosaic.modeling.methods import additive_service
    from tests.fixtures.modeling.additive_saved import frozen

    directory, view, _, _ = frozen(tmp_path, monkeypatch, ("nominal",))
    original = tmp_path / "original-result"
    fitted = additive_service.fit_saved(
        directory,
        original,
        expected_input_id=view.input_id,
        authorization_note="Synthetic unit test only",
    )
    target = original / "predictive" / "posterior"
    target.mkdir(parents=True)
    input_id = "wrong" if wrong_identity == "input" else view.input_id
    result_id = "wrong" if wrong_identity == "result" else fitted.result_id
    (target / "state.json").write_text(
        json.dumps(
            dict(
                status="complete",
                input_id=input_id,
                result_id=result_id,
            )
        )
    )
    (target / "request.json").write_text(
        json.dumps(
            dict(
                kind="posterior",
                expected_input_id=input_id,
                expected_result_id=result_id,
                result_directory=str(original.resolve()),
            )
        )
    )
    relocated = tmp_path / "relocated-result"
    shutil.copytree(original, relocated)
    before = {p.relative_to(relocated): p.read_bytes() for p in relocated.rglob("*") if p.is_file()}
    args = dict(
        kind="posterior",
        expected_input_id=input_id,
        expected_result_id=result_id,
    )
    if wrong_identity:
        with pytest.raises(ValueError):
            additive_service.read_result_view(
                directory,
                relocated,
                expected_input_id=input_id,
                expected_result_id=result_id,
            )
    else:
        assert (
            service.read_predictive_status(relocated / "predictive" / "posterior", **args)
            == "complete"
        )
        assert (
            additive_service.read_result_view(
                directory,
                relocated,
                expected_input_id=input_id,
                expected_result_id=result_id,
            ).diagnostics.posterior_predictive
            == "complete"
        )
    assert before == {
        p.relative_to(relocated): p.read_bytes() for p in relocated.rglob("*") if p.is_file()
    }
    assert all((original / name).read_bytes() == content for name, content in before.items())


def test_shared_language_bernoulli_replication():
    rows = [
        dict(language_object_key="a", y=1, weight=0.5),
        dict(language_object_key="a", y=1, weight=0.5),
        dict(language_object_key="b", y=0, weight=1.0),
    ]
    # Every retained contribution of a language shares its model probability.
    p = np.tile([0.5, 0.5, 0.0], (40, 1))
    actual = shared_language_replications(rows, p, seed=42)
    expected = np.random.default_rng(42).binomial(1, np.tile([0.5, 0.0], (40, 1)))
    np.testing.assert_array_equal(actual, expected)
    assert actual.shape == (40, 2)
    np.testing.assert_array_equal(
        shared_language_replications(rows[::-1], p[:, ::-1], seed=42), actual
    )
    rows[1]["y"] = 0
    with pytest.raises(ValueError, match="must be shared"):
        shared_language_replications(rows, p, seed=42)


def test_predictive_stop_retry_and_completed_read_do_not_refit(tmp_path, monkeypatch):
    _, spec = reader_and_spec(("nominal",))
    meta = dict(specification=spec.model_dump(mode="json"), terms=[], bindings={})
    source = tmp_path / "input"
    source.mkdir()
    rows = [
        dict(language_object_key="a", society_object_key="s1", y=1, weight=0.5),
        dict(language_object_key="a", society_object_key="s2", y=1, weight=0.5),
        dict(language_object_key="b", society_object_key="s3", y=0, weight=1.0),
    ]
    (source / "contributions.json").write_text(json.dumps(rows))
    (source / "codebooks.json").write_text("[]")
    monkeypatch.setattr(service, "read_input", lambda *a, **k: meta)
    calls = []

    def run(kind, input_directory, output_directory, **kwargs):
        calls.append(kind)
        if len(calls) == 1:
            raise InterruptedError("Synthetic stop; no R process or sampling")
        service.storage.save(
            output_directory / "probability-draws.json",
            dict(
                input_id="input",
                result_id=None,
                phase=kind,
                seed=42,
                draws=2,
                observation_model=OBSERVATION_MODEL,
                complete_joint=True,
                component_coverage=["fixed", "phylogeny", "spatial"],
                probabilities=[[0.4, 0.4, 0.2], [0.8, 0.8, 0.3]],
                sampling={"synthetic": True},
                actual_priors={},
                conditioning={},
                runtime={},
            ),
        )

    monkeypatch.setattr(service.storage, "run_r", run)
    output = tmp_path / "prior"
    args = dict(kind="prior", expected_input_id="input", draws=2, seed=42)
    with pytest.raises(InterruptedError):
        service.calculate_predictive_review(source, output, **args)
    assert json.loads((output / "state.json").read_text())["status"] == "stopped"
    with pytest.raises(ValueError, match="incomplete"):
        service.read_predictive_review(output, expected_input_id="input")
    value = service.calculate_predictive_review(source, output, **args)
    assert value.status == "replicated_data_check"
    assert value.language_count == 2
    assert value.groups[0].event_fraction.observed == 0.5
    assert service.calculate_predictive_review(source, output, **args) == value
    assert calls == ["prior", "prior"]
    with pytest.raises(ValueError, match="different request"):
        service.calculate_predictive_review(source, output, **{**args, "seed": 43})
    with pytest.raises(ValueError, match="overwrite"):
        service.calculate_predictive_review(source, source, **args)
    with pytest.raises(ValueError, match="binding"):
        service.read_predictive_review(output, expected_input_id="other")


def test_explicit_saved_summary_derivation_never_samples_and_preserves_original_arrays(
    tmp_path, monkeypatch
):
    from tests.fixtures.modeling.predictive_review import request

    review = request()
    directory = tmp_path / "predictive"
    directory.mkdir()
    input_directory = tmp_path / "input"
    input_directory.mkdir()
    (input_directory / "codebooks.json").write_text("[]")
    rows = list(review.contributions)
    (input_directory / "contributions.json").write_text(json.dumps(rows))
    monkeypatch.setattr(service, "read_input", lambda *a, **k: dict(terms=[]))
    monkeypatch.setattr(
        service, "read_predictive_review", lambda *a, **k: review.model_copy(update={"checks": ()})
    )

    def forbidden(*a, **k):
        raise AssertionError("Must not sample or call R")

    monkeypatch.setattr(service, "shared_language_replications", forbidden)
    monkeypatch.setattr(service.storage, "run_r", forbidden)
    updated = service.derive_saved_predictive_summaries(
        input_directory,
        directory,
        expected_input_id=review.input_id,
        expected_result_id=review.result_id,
    )
    assert updated.checks
    assert updated.replicated_language_y == review.replicated_language_y
    assert updated.joint_probability_draws == review.joint_probability_draws
    assert updated.provenance["check_summaries"]["source"] == "saved_replicated_language_y"
    assert json.loads((directory / "review.json").read_text())["input_id"] == review.input_id
    with pytest.raises(InterruptedError):
        service.derive_saved_predictive_summaries(
            input_directory,
            directory,
            expected_input_id=review.input_id,
            expected_result_id=review.result_id,
            stop_requested=lambda: True,
        )


def test_continuous_frozen_codebook_has_explicit_empty_categories(tmp_path):
    from tests.fixtures.transforms import source_definition

    definition = source_definition(identifier="X")
    definition.value_domain.unit = "years"
    (tmp_path / "codebooks.json").write_text(json.dumps([definition.model_dump(mode="json")]))
    values = service._summary_inputs(
        tmp_path,
        dict(terms=[dict(variable_id="X", kind="continuous", transform="identity")]),
        [dict(values={"X": 3.0})],
    )
    assert values["continuous_terms"]["X"] == dict(values=[3.0], transform="identity", unit="years")
    assert values["nominal_labels"] == {"X": {}}


def test_overview_keeps_exact_prior_edition_and_reads_only_sidecar_on_reopen(tmp_path, monkeypatch):
    from pathlib import Path
    from tests.fixtures.modeling.predictive_review import request
    from grammosaic.assistant.workflows.predictive_feedback import predictive_overview

    review = request()
    binding = {"kind": review.kind, "expected_input_id": review.input_id,
               "expected_result_id": review.result_id}
    service.storage.save(tmp_path / "request.json", {**binding, "result_directory": "frozen",
        "draws": review.draw_count, "seed": review.seed, "replication_law": review.replication_law,
        "replication_version": review.replication_version})
    service.storage.save(tmp_path / "state.json", {"status": "complete", "input_id": review.input_id,
                                                  "result_id": review.result_id})
    source = tmp_path / "review.json"
    service.storage.save(source, review.model_dump(mode="json"))
    status, first = service.read_predictive_overview(tmp_path, projection=predictive_overview, **binding)
    assert status == "complete"
    archive = tmp_path / f"review-{first['edition']}.json"
    assert source.samefile(archive)
    original = Path.open

    def check_open(path, *args, **kwargs):
        assert path not in (archive, source)
        return original(path, *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "open", check_open)
        assert service.read_predictive_overview(tmp_path, projection=predictive_overview, **binding) == (status, first)
    revised = review.model_copy(update={"provenance": {**review.provenance, "edition": 2}})
    service.storage.save(source, revised.model_dump(mode="json"))
    _, second = service.read_predictive_overview(tmp_path, projection=predictive_overview, **binding)
    assert first["edition"] != second["edition"]
    for receipt, expected in ((first, review), (second, revised)):
        assert service.read_predictive_edition(
            tmp_path, receipt["edition"], review.kind, review.input_id, review.result_id
        ) == expected.model_dump(mode="json")
