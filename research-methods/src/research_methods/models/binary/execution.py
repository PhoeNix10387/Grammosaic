"""Independent binary model preparation and raw numerical fitting.

Inputs are explicit scientific dictionaries; host provenance may be carried as metadata.
"""

from __future__ import annotations

import csv
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from scipy.io import mmwrite
from scipy.sparse import csr_matrix

from research_methods import execution as storage

from ..bayesian_regression.frozen_input import BernoulliLogit, freeze_language_outcome

CONTRACT = "wide-additive-binary-relationship-v3"
INPUT_VERSION = "wide-relationship-numeric-input-v3"
RESULT_VERSION = "wide-relationship-result-v3"
RUNNER = Path(__file__).with_name("r") / "additive_runner.R"
R_FILES = tuple(sorted(RUNNER.parent.glob("*.R")))


def _plain(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, SimpleNamespace):
        return {k: _plain(v) for k, v in vars(value).items()}
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _namespace(value):
    value = _plain(value)
    if isinstance(value, dict):
        return SimpleNamespace(**{k: _namespace(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_namespace(v) for v in value]
    return value


def backend_definition(spec, terms, design):
    """Safe backend names, full indicators and explicit Gaussian kernel/constraints."""
    spec, terms = _namespace(spec), [_namespace(t) for t in terms]
    fixed = [
        dict(
            parameter="alpha",
            column="Intercept",
            column_index=0,
            prior=_plain(spec.intercept_prior),
        )
    ]
    blocks = []
    for term in terms:
        if hasattr(term, "parameter"):
            fixed.append(
                dict(
                    parameter=term.parameter,
                    column=f"slope_{len(fixed)}",
                    column_index=design["columns"].index(term.parameter),
                    prior=_plain(term.prior),
                )
            )
        else:
            blocks.append(
                dict(
                    variable_id=term.variable_id,
                    name=f"category_{len(blocks) + 1}",
                    column_indices=[
                        design["columns"].index(m.parameter) for m in term.index_variable_mapping
                    ],
                    mapping=[_plain(m) for m in term.index_variable_mapping],
                    precision=2 / term.prior.pairwise_log_odds_sd**2,
                    constraint=True,
                    scale_model=False,
                )
            )
    if getattr(spec, "family_decomposition", None):
        d = design["family_decomposition"]
        prior = spec.family_decomposition.between_prior
        if hasattr(prior, "center"):
            name = d["between_parameters"][0]
            fixed.append(
                dict(
                    parameter=name,
                    column=f"slope_{len(fixed)}",
                    column_index=design["columns"].index(name),
                    prior=_plain(prior),
                )
            )
        else:
            original = next(
                b for b in blocks if b["variable_id"] == spec.family_decomposition.focal_variable_id
            )
            mapping = [
                dict(m, parameter=n)
                for m, n in zip(original["mapping"], d["between_parameters"], strict=True)
            ]
            blocks.append(
                dict(
                    original,
                    name=f"category_{len(blocks) + 1}",
                    mapping=mapping,
                    column_indices=[design["columns"].index(n) for n in d["between_parameters"]],
                    precision=2 / prior.pairwise_log_odds_sd**2,
                )
            )
    return dict(fixed=fixed, category_blocks=blocks)


def freeze_files(
    output, *, specification, terms, design, contributions, metadata=None, bm=None, families=None
):
    """Write explicit numerical inputs; no source reader or host identity is required."""
    output = Path(output)
    specification, terms = _plain(specification), _plain(terms)
    rows = _plain(contributions)
    backend = backend_definition(specification, terms, design)
    meta = dict(metadata or {})
    meta.update(
        version=INPUT_VERSION,
        contract=CONTRACT,
        specification=specification,
        terms=terms,
        design=design,
        backend=backend,
    )
    if "y_codes" in specification and "y_id" in specification:
        declaration = BernoulliLogit(
            variable_id=specification["y_id"], codes=specification["y_codes"]
        )
        source_codes = {value: code for code, value in declaration.codes.items()}
        by_language = {}
        for row in rows:
            key, raw = row["language_object_key"], source_codes[row["y"]]
            if by_language.setdefault(key, raw) != raw:
                raise ValueError("Conflicting outcomes across contributions for the same language")
        meta["language_outcome"] = freeze_language_outcome(
            declaration, by_language, design["language_keys"]
        )
    meta.setdefault("planned_contrasts", [])
    meta.setdefault("bindings", {})
    meta.setdefault(
        "counts",
        {"contributions": len(rows), "languages": len({r["language_object_key"] for r in rows})},
    )
    meta.setdefault("numerics", dict(threads="8:1", strategy="auto", integration="auto"))
    storage.save(output / "contributions.json", rows)
    if bm is not None:
        storage.save(output / "full-tree-leaf-families.json", families)
        storage.save(output / "phylogeny.json", {k: v for k, v in bm.items() if k != "entries"})
        with (output / "phylogeny_basis.mtx").open("w") as stream:
            stream.write("%%MatrixMarket matrix coordinate real general\n")
            stream.write(f"{bm['shape'][0]} {bm['shape'][1]} {len(bm['entries'])}\n")
            for i, j, value in bm["entries"]:
                stream.write(f"{i + 1} {j + 1} {value:.17g}\n")
    matrix = np.asarray(design["matrix"], dtype=float)
    if matrix.ndim != 2 or matrix.shape[0] != len(rows) or not np.isfinite(matrix).all():
        raise ValueError("Design must contain one finite row per contribution")
    mmwrite(output / "design.mtx", csr_matrix(matrix))
    mmwrite(
        output / "prior_kernel_precision.mtx",
        csr_matrix(np.diag(design["prior_precision_diagonal"])),
    )
    constraints = np.asarray(design["constraints"]).reshape((-1, matrix.shape[1]))
    mmwrite(output / "constraints.mtx", csr_matrix(constraints))
    columns = [
        "language_object_key",
        "family_root",
        "society_object_key",
        "y",
        "weight",
        "n_societies",
        "latitude",
        "longitude",
    ]
    columns += [v["column"] for v in backend["fixed"]]
    fixed_names = {v["column"] for v in backend["fixed"]}
    with (output / "data.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for index, row in enumerate(rows):
            values = {name: row[name] for name in columns if name not in fixed_names}
            values.update({v["column"]: matrix[index, v["column_index"]] for v in backend["fixed"]})
            writer.writerow(values)
    storage.save(output / "input.json", meta)
    return meta


def _failed_state(output, state, error):
    state.update(
        status="stopped"
        if isinstance(error, (InterruptedError, KeyboardInterrupt, SystemExit))
        else "failed",
        error=str(error),
    )
    storage.save(output / "state.json", state)


def prepare_input(
    output_directory,
    *,
    specification,
    terms,
    design,
    contributions,
    metadata=None,
    bm=None,
    families=None,
    run_r=None,
    stop_requested=lambda: False,
    on_process_started=None,
    seal=True,
):
    """Prepare R dependencies from explicit data and return raw artifact metadata."""
    if stop_requested():
        raise InterruptedError("Preparation stopped before numerical files")
    output = storage.new_directory(output_directory)
    state = dict(status="queued", stage="prepare", started_at=datetime.now(UTC).isoformat())
    storage.save(output / "state.json", state)
    try:
        meta = freeze_files(
            output,
            specification=specification,
            terms=terms,
            design=design,
            contributions=contributions,
            metadata=metadata,
            bm=bm,
            families=families,
        )
        (run_r or storage.run_r)(
            "prepare",
            output,
            output,
            runner=RUNNER,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        if stop_requested():
            raise InterruptedError("Preparation stopped before sealing")
        manifest = storage.seal(output, INPUT_VERSION) if seal else None
        state.update(
            status="complete" if seal else "awaiting_validation",
            input_id=manifest["id"] if manifest else None,
        )
        storage.save(output / "state.json", state)
        return dict(metadata=meta, manifest=manifest, state=state)
    except BaseException as error:
        _failed_state(output, state, error)
        raise


def fit_input(
    input_directory,
    output_directory,
    *,
    expected_input_id=None,
    authorization=None,
    run_r=None,
    runner=None,
    stop_requested=lambda: False,
    on_process_started=None,
    seal=True,
):
    """Execute the saved numerical input and return raw R results and artifact binding."""
    if stop_requested():
        raise InterruptedError("Execution stopped before input read")
    runner = Path(runner) if runner is not None else RUNNER
    source = Path(input_directory)
    input_manifest = storage.verify(source, INPUT_VERSION, expected_input_id)
    input_id = input_manifest["id"]
    meta = json.loads((source / "input.json").read_text())
    meta["input_id"] = input_id
    output = storage.new_directory(output_directory)
    provenance = dict(
        authorized=True,
        input_id=input_id,
        note="Analysis requested by the calling host.",
        authorized_at=datetime.now(UTC).isoformat(),
        input_json_sha256=storage.digest(source / "input.json"),
        prepared_rds_sha256=storage.digest(source / "prepared.rds"),
        execution_contract=CONTRACT,
        execution_code={str(p): storage.digest(p) for p in R_FILES},
        runner_sha256=storage.digest(runner),
        runner_path=str(runner),
    )
    provenance.update(authorization or {})
    storage.save(output / "authorization.json", provenance)
    storage.save(output / "input-summary.json", meta)
    storage.save(output / "input-manifest.json", input_manifest)
    storage.save(
        output / "input-contributions.json", json.loads((source / "contributions.json").read_text())
    )
    state = dict(status="queued", input_id=input_id, started_at=datetime.now(UTC).isoformat())
    storage.save(output / "state.json", state)
    start = time.monotonic()
    try:
        (run_r or storage.run_r)(
            "fit",
            source,
            output,
            runner=runner,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        result = json.loads((output / "result.json").read_text())
        if (
            result.get("input_id") != input_id
            or result.get("contract") != CONTRACT
            or result.get("specification") != meta["specification"]
        ):
            raise ValueError("Numerical result does not match its saved input")
        if stop_requested():
            raise InterruptedError("Execution stopped before sealing")
        manifest = storage.seal(output, RESULT_VERSION) if seal else None
        state.update(
            status="complete" if seal else "awaiting_validation",
            result_id=manifest["id"] if manifest else None,
            elapsed_seconds=time.monotonic() - start,
        )
        storage.save(output / "state.json", state)
        return dict(result=result, metadata=meta, manifest=manifest, state=state)
    except BaseException as error:
        state["elapsed_seconds"] = time.monotonic() - start
        _failed_state(output, state, error)
        raise
