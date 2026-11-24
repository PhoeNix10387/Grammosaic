"""Standalone numerical artifacts need no application source or account objects."""

import csv
import json

import pytest
from scipy.io import mmread

from research_methods import execution as storage
from research_methods.models.binary.execution import fit_input, prepare_input


def inputs():
    return dict(
        specification=dict(
            intercept_prior=dict(center=0, sd=2),
            terms=[],
            family_decomposition=None,
            parameters=dict(phylogeny=None, spatial=None),
            observation_model="language-mean-linear-predictor-v1",
        ),
        terms=[],
        design=dict(
            columns=["alpha"],
            matrix=[[1.0], [1.0]],
            prior_precision_diagonal=[0.25],
            constraints=[],
        ),
        contributions=[
            dict(
                language_object_key=f"l{i}",
                society_object_key=f"s{i}",
                family_root="family",
                y=i,
                weight=1.0,
                n_societies=1,
                latitude=None,
                longitude=None,
            )
            for i in range(2)
        ],
    )


def fake_r(action, source, output, **kwargs):
    assert kwargs["runner"].is_file()
    if action == "prepare":
        (output / "prepared.rds").write_bytes(b"synthetic prepared state")
        storage.save(output / "prepared-summary.json", {"synthetic": True})
    else:
        assert (source / "prepared.rds").is_file()
        meta = json.loads((source / "input.json").read_text())
        auth = json.loads((output / "authorization.json").read_text())
        assert meta["backend"]["fixed"][0]["prior"] == dict(center=0, sd=2)
        assert meta["counts"]["contributions"] == 2
        assert meta["bindings"] == {}
        assert meta["specification"]["observation_model"] == "language-mean-linear-predictor-v1"
        assert auth["input_id"]
        storage.save(
            output / "result.json",
            dict(
                version="wide-relationship-result-v3",
                contract=meta["contract"],
                input_id=auth["input_id"],
                specification=meta["specification"],
                counts=meta["counts"],
                bindings=meta["bindings"],
                parameters=[dict(parameter="alpha", mean=0.0)],
                contrasts=[],
            ),
        )
        (output / "fit.rds").write_bytes(b"synthetic fit")


def test_standalone_prepare_and_fit(tmp_path):
    prepared = prepare_input(tmp_path / "input", **inputs(), run_r=fake_r)
    assert prepared["metadata"]["counts"]["contributions"] == 2
    assert mmread(tmp_path / "input/design.mtx", spmatrix=False).toarray().tolist() == [
        [1.0],
        [1.0],
    ]
    with (tmp_path / "input/data.csv").open() as stream:
        assert [r["Intercept"] for r in csv.DictReader(stream)] == ["1.0", "1.0"]
    fitted = fit_input(
        tmp_path / "input",
        tmp_path / "fit",
        expected_input_id=prepared["manifest"]["id"],
        run_r=fake_r,
    )
    assert fitted["result"]["parameters"][0]["parameter"] == "alpha"
    assert fitted["result"]["input_id"] == prepared["manifest"]["id"]
    storage.verify(tmp_path / "fit", "wide-relationship-result-v3", fitted["manifest"]["id"])
    assert json.loads((tmp_path / "fit/input-summary.json").read_text())["contract"]


def test_modified_input_is_rejected_before_execution(tmp_path):
    prepared = prepare_input(tmp_path / "input", **inputs(), run_r=fake_r)
    (tmp_path / "input/data.csv").write_text("changed")
    with pytest.raises(ValueError, match="bytes changed"):
        fit_input(
            tmp_path / "input",
            tmp_path / "fit",
            expected_input_id=prepared["manifest"]["id"],
            run_r=fake_r,
        )
    assert not (tmp_path / "fit").exists()


def test_stop_after_executor_prevents_success(tmp_path):
    stopped = False

    def executor(*args, **kwargs):
        nonlocal stopped
        fake_r(*args, **kwargs)
        stopped = True

    with pytest.raises(InterruptedError):
        prepare_input(
            tmp_path / "input", **inputs(), run_r=executor, stop_requested=lambda: stopped
        )
    assert not (tmp_path / "input/manifest.json").exists()
    assert json.loads((tmp_path / "input/state.json").read_text())["status"] == "stopped"


def test_backend_between_gaussian_and_full_category_indicators():
    from research_methods.models.binary.execution import backend_definition

    spec = dict(
        intercept_prior=dict(center=0, sd=2),
        family_decomposition=dict(between_prior=dict(center=0, sd=1)),
    )
    terms = [
        dict(parameter="beta", prior=dict(center=0, sd=1)),
        dict(
            variable_id="category",
            prior=dict(pairwise_log_odds_sd=2),
            index_variable_mapping=[dict(parameter="a"), dict(parameter="b")],
        ),
    ]
    design = dict(
        columns=["alpha", "beta", "a", "b", "between"],
        family_decomposition=dict(between_parameters=["between"]),
    )
    backend = backend_definition(spec, terms, design)
    assert [p["column_index"] for p in backend["fixed"]] == [0, 1, 4]
    assert backend["category_blocks"][0]["column_indices"] == [2, 3]
    assert backend["category_blocks"][0]["precision"] == 0.5


def test_unsealed_fit_awaits_host_validation(tmp_path):
    prepare_input(tmp_path / "input", **inputs(), run_r=fake_r)
    fitted = fit_input(tmp_path / "input", tmp_path / "fit", run_r=fake_r, seal=False)
    assert fitted["state"]["status"] == "awaiting_validation"
    assert fitted["manifest"] is None
    assert not (tmp_path / "fit/manifest.json").exists()


def test_real_r_prepare_without_application_or_fit(tmp_path):
    prepared = prepare_input(tmp_path / "input", **inputs())
    audit = json.loads((tmp_path / "input/design-audit.json").read_text())
    assert audit["verified"] is True and audit["fitted"] is False
    assert "source_preparation_id" not in prepared["metadata"]["specification"]
    assert not (tmp_path / "input/fit.rds").exists()


@pytest.mark.parametrize("kind", ["continuous", "nominal"])
def test_scientific_preview_terms_feed_numerical_files(tmp_path, kind):
    from research_methods.models.binary.design import construct_preview
    from research_methods.models.binary.execution import freeze_files
    from research_methods.models.binary.schema import CandidateRow, ConstructionRequest

    term = dict(
        variable_id="X",
        kind=kind,
        prior=dict(center=0, sd=1),
        unit="unit",
        scale=dict(kind="language_weighted_sd"),
    )
    if kind == "nominal":
        term = dict(
            variable_id="X",
            kind=kind,
            levels=[dict(code_id="a"), dict(code_id="b")],
            prior=dict(pairwise_log_odds_sd=1),
        )
    request = ConstructionRequest(
        y_id="Y", y_codes={"0": 0, "1": 1}, terms=[term], intercept_prior=dict(center=0, sd=1.5)
    )
    rows = [
        CandidateRow(
            language_object_key=f"l{i}",
            society_object_key=f"s{i}",
            cells={
                "Y": dict(status="usable", value=str(i % 2), code_id=str(i % 2)),
                "X": dict(
                    status="usable",
                    value=i if kind == "continuous" else "ab"[i % 2],
                    code_id=None if kind == "continuous" else "ab"[i % 2],
                ),
            },
        )
        for i in range(4)
    ]
    preview = construct_preview(request, rows)
    assert preview.status == "candidate"
    meta = freeze_files(
        tmp_path,
        specification={
            **request.model_dump(),
            "parameters": dict(phylogeny=None, spatial=None),
            "observation_model": "language-mean-linear-predictor-v1",
        },
        terms=preview.model_terms,
        design=preview.design,
        contributions=[
            dict(row, family_root=None, n_societies=1, latitude=None, longitude=None)
            for row in preview.contributions
        ],
        metadata=dict(planned_contrasts=preview.planned_contrasts),
    )
    if kind == "continuous":
        assert meta["backend"]["fixed"][1]["parameter"] == "beta:X"
    else:
        assert len(meta["backend"]["category_blocks"][0]["mapping"]) == 2
