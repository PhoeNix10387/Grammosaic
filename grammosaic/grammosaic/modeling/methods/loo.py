"""Saved PSIS-LOO for one Bernoulli observation per language."""

from typing import Literal

from pydantic import model_validator
from research_methods.models.binary.execution import RUNNER as BINARY_RUNNER
from research_methods.models.binary.loo import (
    LOONumbers,
    SavedLOO,
    read_saved_loo,
    run_saved_loo,
    validate_loo_sample,
)

from grammosaic.modeling.methods import relationship_runtime as source_binding
from grammosaic.modeling.methods.relationship_types import ArtifactLocation, ViewModel


class LOOSummary(LOONumbers):
    source: ArtifactLocation


class LOOAvailability(ViewModel):
    status: Literal["uncomputed", "complete"] = "uncomputed"
    result: LOOSummary | None = None

    @model_validator(mode="after")
    def check_status(self):
        if (self.status == "complete") != (self.result is not None):
            raise ValueError("LOO status differs from saved computation")
        return self


SIDECAR_VERSION = "relationship-loo-v1"


def read_loo(directory, *, expected_input_id, expected_result_id, binding):
    """Read a sealed attached calculation; never calculate while reading."""
    import json
    from pathlib import Path

    from research_methods import execution as storage
    from research_methods.models.binary.posterior import read_shared_posterior

    directory = Path(directory)
    output = directory / "loo"
    if not output.exists():
        return None
    # Directory creation and atomic state publication are separate steps. Readers
    # may arrive between them; only a published state participates in reading.
    try:
        state = json.loads((output / "state.json").read_text())
    except FileNotFoundError:
        return None
    if (state.get("input_id"), state.get("result_id")) != (expected_input_id, expected_result_id):
        raise ValueError("LOO state binding differs")
    if state["status"] != "complete":
        if state["status"] not in {"running", "failed", "stopped"}:
            raise ValueError("Unknown LOO calculation state")
        return None
    manifest = storage.verify(output, SIDECAR_VERSION)
    if not {"request.json", "loo.json"} <= set(manifest["files"]):
        raise ValueError("LOO calculation artifacts incomplete")
    request = json.loads((output / "request.json").read_text())
    if (
        request.get("input_id") != expected_input_id
        or request.get("result_id") != expected_result_id
        or binding is None
        or request.get("joint_posterior") != binding.model_dump()
    ):
        raise ValueError("LOO source binding differs")
    meta = json.loads((directory / "input-summary.json").read_text())
    rows = json.loads((directory / "input-contributions.json").read_text())
    material = read_shared_posterior(
        directory,
        input_id=expected_input_id,
        binding=binding,
        contributions=rows,
        specification=meta["specification"],
    )
    value = read_saved_loo(
        output / "loo.json",
        contributions=rows,
        draws=material["draws"],
        seed=material["sampling_seed"],
    )
    return value


def calculate_loo(
    result_directory,
    *,
    expected_input_id,
    expected_result_id,
    stop_requested=lambda: False,
    on_process_started=None,
):
    """Host-authorized PSIS calculation from all existing joint draws, without fitting."""
    import json
    from pathlib import Path

    from research_methods import execution as storage
    from research_methods.models.binary.posterior import read_shared_posterior

    from . import additive_service as service

    directory = Path(result_directory)
    original = service.read_result(
        directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
    )
    if original.loo is not None:
        raise ValueError("LOO already saved for this result")
    if stop_requested():
        raise InterruptedError("LOO stopped before reading shared draws")
    rows = json.loads((directory / "input-contributions.json").read_text())
    meta = json.loads((directory / "input-summary.json").read_text())
    material = read_shared_posterior(
        directory,
        input_id=expected_input_id,
        binding=original.joint_posterior,
        contributions=rows,
        specification=meta["specification"],
    )
    output = storage.new_directory(directory / "loo")
    storage.save(
        output / "request.json",
        dict(
            input_id=expected_input_id,
            result_id=expected_result_id,
            joint_posterior=original.joint_posterior.model_dump(),
            execution_code={
                "research_methods/validation.R": storage.digest(
                    source_binding.code_path("research_methods/validation.R")
                ),
                **{
                    name: storage.digest(
                        BINARY_RUNNER.with_name(name)
                        if name.endswith(".R")
                        else Path(__file__).with_name(name)
                    )
                    for name in ("loo.py", "loo.R", "loo_runner.R")
                },
                **{
                    f"research_methods/models/binary/{name}": storage.digest(
                        BINARY_RUNNER.parent.parent / name
                    )
                    for name in ("loo.py", "posterior.py", "schema.py")
                },
            },
        ),
    )
    state = dict(status="running", input_id=expected_input_id, result_id=expected_result_id)
    storage.save(output / "state.json", state)
    try:
        run_saved_loo(
            directory,
            output,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        value = SavedLOO.model_validate_json((output / "loo.json").read_text())
        validate_loo_sample(value, rows)
        if value.draws != material["draws"] or value.seed != material["sampling_seed"]:
            raise ValueError("LOO differs from shared posterior sampling")
        if stop_requested():
            raise InterruptedError("LOO stopped before commit")
        storage.seal(output, SIDECAR_VERSION)
        state.update(status="complete")
        storage.save(output / "state.json", state)
    except BaseException as error:
        state.update(
            status="stopped" if isinstance(error, InterruptedError) else "failed", error=str(error)
        )
        storage.save(output / "state.json", state)
        raise
    return read_loo(
        directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        binding=original.joint_posterior,
    )
