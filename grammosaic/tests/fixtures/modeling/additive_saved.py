"""Synthetic frozen/executor lifecycle; actual R prepare tested separately, never real fitting."""

import json
import math

import numpy as np
import pytest
from scipy.io import mmwrite
from scipy.sparse import csr_matrix

from grammosaic.data.samples.analysis_wide import write_analysis_wide
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods import additive_service as service
from grammosaic.modeling.methods import relationship_runtime as storage
from research_methods.models.binary.posterior import component_coverage
from tests.fixtures.modeling.additive import reader_and_spec


def fake_bm(reader):
    n = len(reader.source.rows)
    return dict(
        shape=[n, 2],
        entries=[(i, 0 if i % 8 < 4 else 1, 1.0) for i in range(n)],
        method="synthetic_unit_diagonal_not_research_tree",
    )


def mock_prepare_files(directory):
    meta = json.loads((directory / "input.json").read_text())
    (directory / "prepared.rds").write_bytes(b"synthetic mock RDS, never use as inference evidence")
    storage.save(
        directory / "prepared-summary.json",
        dict(contributions=meta["counts"]["contributions"], runtime={"fixture": "mock"}),
    )
    storage.save(directory / "mesh.json", dict(fixture="mock_not_geographical_mesh"))
    n = meta["counts"]["contributions"]
    mmwrite(directory / "spatial_projection.mtx", csr_matrix(np.eye(n)))
    storage.save(
        directory / "design-audit.json",
        dict(
            verified=True,
            free_global_intercept=True,
            backend=meta["backend"],
            constraints=meta["design"]["constraints"],
            design_sha256=storage.digest(directory / "design.mtx"),
            precision_sha256=storage.digest(directory / "prior_kernel_precision.mtx"),
            constraints_sha256=storage.digest(directory / "constraints.mtx"),
            fixture="synthetic audit shape, not an actual backend check",
        ),
    )


def mock_fit_files(source, output):
    meta = json.loads((output / "input-summary.json").read_text())
    contributions = json.loads((source / "contributions.json").read_text())
    outcomes = dict(sorted((row["language_object_key"], row["y"]) for row in contributions))
    posterior_path = output / "joint-posterior.json"
    storage.save(
        posterior_path,
        dict(
            version="relationship-joint-posterior-v1",
            input_id=meta["input_id"],
            observation_model=c.OBSERVATION_MODEL,
            component_coverage=sorted(component_coverage(meta["specification"])),
            language_keys=list(outcomes),
            observed_y=list(outcomes.values()),
            draws=2000,
            sampling_seed=20261021,
            linear_predictors=[[0.0] * len(outcomes) for _ in range(2000)],
            focal_global_coefficients={
                kind: {
                    name: [0.0] * 2000
                    for name in meta["design"]["columns"]
                    if name.startswith(prefixes)
                }
                for kind, prefixes in (
                    ("continuous", ("beta:", "beta_between:")),
                    ("category", ("u:", "u_between:")),
                )
            },
            hyperparameter_draws={"names": [], "values": [[] for _ in range(2000)]},
            sampling={
                "method": "INLA_joint_configuration_posterior",
                "predictor_block": "APredictor",
                "fixture": "synthetic shape only; no actual posterior sampling",
            },
            runtime={"fixture": "synthetic"},
        ),
    )
    parameters = {
        name: dict(mean=0.0, sd=0.1, q025=-0.196, median=0.0, q975=0.196)
        for name in meta["design"]["columns"]
    }
    contrasts = []
    for definition in meta["planned_contrasts"]:
        log = dict(mean=0.0, sd=0.2, q025=-0.392, median=0.0, q975=0.392)
        odds = dict(
            mean=math.exp(0.02),
            sd=math.sqrt(math.exp(0.04) * (math.exp(0.04) - 1)),
            q025=math.exp(log["q025"]),
            median=1.0,
            q975=math.exp(log["q975"]),
        )
        contrasts.append(dict(definition=definition, log_odds=log, odds_ratio=odds))
    positive = dict(mean=1.0, sd=0.2, q025=0.7, median=1.0, q975=1.3)
    value = dict(
        version=c.RESULT_VERSION,
        contract=c.CONTRACT,
        input_id=meta["input_id"],
        specification=meta["specification"],
        counts=meta["counts"],
        bindings=meta["bindings"],
        parameters=parameters,
        contrasts=contrasts,
        phylogeny_sigma=positive,
        spatial=dict(sigma=positive, range_km=positive),
        diagnostics=dict(
            ok=True, mode_status=0, backend_weights_verified=True, fit_seconds=0.0, warnings=[]
        ),
        runtime={"fixture": "synthetic executor without inference"},
        interpretation="Synthetic shape only, not a fitted posterior",
        joint_posterior=dict(file=posterior_path.name, sha256=storage.digest(posterior_path)),
    )
    storage.save(output / "result.json", value)
    (output / "fit.rds").write_bytes(b"synthetic mock, not a numerical fit")
    storage.save(output / "progress.json", dict(fixture="mock", fit_seconds=0.0))
    storage.save(
        output / "weights-audit.json",
        dict(
            verified=True, response_weights=[1.0] * meta["counts"]["languages"], fixture="mock only"
        ),
    )
    storage.save(
        output / "model-audit.json",
        dict(verified=True, backend=meta["backend"], fixture="mock only"),
    )


def frozen(
    tmp_path,
    monkeypatch,
    kinds=("nominal", "continuous", "ordinal"),
    *,
    run_r=False,
    decomposition=False,
):
    reader, spec = reader_and_spec(kinds)
    if decomposition:
        focal = next((term for term in spec.terms if term.kind == "continuous"), spec.terms[0])
        spec = c.Specification.model_validate(
            {
                **spec.model_dump(mode="json"),
                "family_heterogeneity": None,
                "family_decomposition": dict(
                    focal_variable_id=focal.variable_id,
                    between_prior=focal.prior.model_dump(mode="json"),
                ),
            }
        )
    source = tmp_path / "source"
    write_analysis_wide(reader.header, reader.table, source)
    types = tmp_path / "types.ini"
    types.write_text("synthetic, not classification evidence\n")
    monkeypatch.setattr(FrozenPreparationReader, "open", lambda *a, **k: reader)
    monkeypatch.setattr(storage, "build_phylogeny", lambda *a, **k: (fake_bm(reader), {}, types))
    if not run_r:

        def run(action, input_dir, output_dir, **kwargs):
            if kwargs["stop_requested"]():
                raise InterruptedError("Stopped before mock release")
            if action == "prepare":
                mock_prepare_files(output_dir)
            else:
                mock_fit_files(input_dir, output_dir)

        monkeypatch.setattr(storage, "_run_r", run)
    view = service.prepare_saved(
        source, tmp_path / "catalog", spec, tmp_path / "input", resources=None
    )
    return tmp_path / "input", view, reader, spec


@pytest.fixture
def saved(tmp_path, monkeypatch):
    with monkeypatch.context() as setup_patch:
        directory, view, _, _ = frozen(tmp_path, setup_patch, kinds=("nominal",))
        run = tmp_path / "run"
        result = service.fit_saved(directory, run, expected_input_id=view.input_id)
    return directory, run, view.input_id, result.result_id
