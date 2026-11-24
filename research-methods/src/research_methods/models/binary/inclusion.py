"""Explicit language-level inclusion inputs and numerical execution."""

import csv
import json
from pathlib import Path

import numpy as np
from scipy.io import mmwrite
from scipy.sparse import coo_matrix

from research_methods import execution as storage

from .execution import RUNNER as BINARY_RUNNER

INPUT_VERSION = "language-inclusion-input-v1"
RESULT_VERSION = "language-inclusion-result-v1"
RUNNER = BINARY_RUNNER.with_name("inclusion_runner.R")


def prepare_input(
    output_directory,
    *,
    rows,
    bm,
    parameters,
    priors,
    numerical_resource_path,
    metadata=None,
    stop_requested=lambda: False,
    seal=True,
):
    """Save caller-defined inclusion observations and the explicit BM/SPDE resources.

    Sample eligibility is supplied by the caller. This method neither decodes
    source measurements nor chooses which languages belong to the population.
    """
    if stop_requested():
        raise InterruptedError("Inclusion preparation stopped before saving")
    if not rows or len({r["language_object_key"] for r in rows}) != len(rows):
        raise ValueError("One nonempty inclusion row per language is required")
    if any(r["included"] not in (0, 1) or r["y"] not in (0, 1) for r in rows):
        raise ValueError("Inclusion and outcome must be binary")
    if parameters.get("phylogeny") is None or parameters.get("spatial") is None:
        raise ValueError("The current inclusion model requires both BM and SPDE")
    if bm["shape"][0] != len(rows):
        raise ValueError("BM rows must follow the supplied language observations")
    resource = Path(numerical_resource_path).resolve()
    resource_digest = storage.digest(resource)
    output = storage.new_directory(output_directory)
    with (output / "data.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    entries = np.asarray(bm["entries"])
    mmwrite(
        output / "phylogeny_basis.mtx",
        coo_matrix(
            (entries[:, 2], (entries[:, 0].astype(int), entries[:, 1].astype(int))),
            shape=bm["shape"],
        ),
    )
    meta = dict(metadata or {})
    meta.update(
        version=INPUT_VERSION,
        numerical_resource_path=str(resource),
        numerical_resource_sha256=resource_digest,
        parameters=parameters,
        phylogeny=bm["representation"],
        languages=len(rows),
        included=sum(r["included"] for r in rows),
        priors=priors,
        model="logit(P(included_l))=alpha+beta*I(Y_event)+BM_l+SPDE(language_point_l)",
    )
    storage.save(output / "input.json", meta)
    if stop_requested():
        raise InterruptedError("Inclusion preparation stopped before sealing")
    return dict(metadata=meta, manifest=storage.seal(output, INPUT_VERSION) if seal else None)


def fit_input(
    input_directory,
    output_directory,
    *,
    expected_input_id,
    run_r=None,
    stop_requested=lambda: False,
    on_process_started=None,
    seal=True,
):
    """Fit saved inclusion data and return the raw numerical result and members."""
    inp = Path(input_directory)
    storage.verify(inp, INPUT_VERSION, expected_input_id)
    meta = json.loads((inp / "input.json").read_text())
    if storage.digest(meta["numerical_resource_path"]) != meta["numerical_resource_sha256"]:
        raise ValueError("Actual frozen mesh/SPDE resource changed")
    if stop_requested():
        raise InterruptedError("Inclusion fit stopped before launch")
    output = storage.new_directory(output_directory)
    state = dict(status="queued", input_id=expected_input_id)
    storage.save(output / "state.json", state)
    storage.save(
        output / "request.json",
        dict(
            input_id=expected_input_id,
            runner_sha256=storage.digest(RUNNER),
            dependence_sha256=storage.digest(RUNNER.parents[3] / "dependence/components.R"),
            model_projection_sha256=storage.digest(RUNNER.with_name("inclusion_model.R")),
        ),
    )
    try:
        (run_r or storage.run_r)(
            "fit",
            inp,
            output,
            runner=RUNNER,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        result = json.loads((output / "result.json").read_text())
        if result["input_id"] != expected_input_id or result["mode_status"] != 0:
            raise ValueError("Inclusion result is incomplete or bound to another input")
        with (output / "members.csv").open() as handle:
            members = list(csv.DictReader(handle))
        with (inp / "data.csv").open() as handle:
            original = list(csv.DictReader(handle))
        if len(members) != len(original) or any(
            m["language_object_key"] != r["language_object_key"]
            or int(m["included"]) != int(r["included"])
            or int(m["y"]) != int(r["y"])
            for m, r in zip(members, original, strict=True)
        ):
            raise ValueError("Inclusion output differs from the supplied language observations")
        if stop_requested():
            raise InterruptedError("Inclusion fit stopped before completion")
        manifest = storage.seal(output, RESULT_VERSION) if seal else None
        if stop_requested():
            raise InterruptedError("Inclusion fit stopped before commit")
        state.update(status="complete" if seal else "awaiting_validation")
        if manifest is not None:
            state["result_id"] = manifest["id"]
        storage.save(output / "state.json", state)
        return dict(result=result, members=members, metadata=meta, manifest=manifest, state=state)
    except BaseException as error:
        state.update(
            status="stopped"
            if isinstance(error, (InterruptedError, KeyboardInterrupt))
            else "failed",
            reason=str(error),
        )
        storage.save(output / "state.json", state)
        raise
