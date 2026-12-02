"""Optional ESS on a completed relationship fit; no refitting."""

import json
from pathlib import Path

from research_methods import execution as storage
from research_methods.models.binary.ess import run_saved_ess, validate_local_ess_targets
from research_methods.models.binary.execution import RUNNER as BINARY_RUNNER

from .local_ess_types import ConditionalLocalESS

RUNNER = BINARY_RUNNER.with_name("local_ess.R")


def read_local_ess(directory, *, expected_input_id, expected_result_id):
    directory = Path(directory)
    storage.verify(directory, "conditional-local-contrast-ess-v1")
    state = json.loads((directory / "state.json").read_text())
    value = ConditionalLocalESS.model_validate_json((directory / "ess.json").read_text())
    if (
        state["status"] != "complete"
        or value.input_id != expected_input_id
        or value.result_id != expected_result_id
    ):
        raise ValueError("ESS differs from its completed original input/result binding")
    return value


def interrupt_local_ess(directory, *, expected_input_id, expected_result_id):
    directory = Path(directory)
    state_path = directory / "state.json"
    if not state_path.is_file():
        return False
    state = json.loads(state_path.read_text())
    if state["status"] == "complete":
        read_local_ess(
            directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id
        )
        return True
    request = json.loads((directory / "request.json").read_text())
    if (request["input_id"], request["result_id"]) != (expected_input_id, expected_result_id):
        raise ValueError("Interrupted ESS differs from original input/result binding")
    if state["status"] not in {"failed", "stopped"}:
        state.update(status="stopped", error="ESS process interrupted")
        storage.save(state_path, state)
    return False


def calculate_local_ess(
    input_directory,
    result_directory,
    *,
    expected_input_id,
    expected_result_id,
    stop_requested=lambda: False,
    on_process_started=None,
):
    from .additive_contracts import OBSERVATION_MODEL
    from .additive_service import read_result_view

    input_directory, result_directory = Path(input_directory), Path(result_directory)
    view = read_result_view(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
    )
    if (
        view.input.specification.family_heterogeneity is not None
        or view.input.specification.family_decomposition is not None
    ):
        raise ValueError("Family model ESS is not implemented; baseline-only ESS is invalid")
    if view.input.specification.observation_model != OBSERVATION_MODEL:
        raise ValueError(
            "Conditional local ESS requires the language-mean-linear-predictor relationship model"
        )
    output = result_directory / "ess"
    if (output / "state.json").is_file():
        prior_state = json.loads((output / "state.json").read_text())
        if prior_state["status"] == "complete":
            return read_local_ess(
                output, expected_input_id=expected_input_id, expected_result_id=expected_result_id
            )
        prior_request = json.loads((output / "request.json").read_text())
        if (
            prior_state["status"] not in {"failed", "stopped"}
            or prior_request["input_id"] != expected_input_id
            or prior_request["result_id"] != expected_result_id
        ):
            raise ValueError("ESS calculation is active or bound to another result")
    if stop_requested():
        raise InterruptedError("ESS calculation stopped before numerical reads")
    if not output.exists():
        storage.new_directory(output)
    state = dict(status="queued")
    storage.save(
        output / "request.json",
        dict(
            input_id=expected_input_id,
            result_id=expected_result_id,
            result_directory=str(result_directory.resolve()),
            definition="conditional-local-contrast-ess-v1",
            calculation_code={
                path.name: storage.digest(path)
                for path in (
                    RUNNER,
                    RUNNER.with_name("local_ess_core.R"),
                    RUNNER.with_name("language_projection.R"),
                    RUNNER.parents[3] / "dependence/components.R",
                    Path(__file__),
                    RUNNER.parent.parent / "ess.py",
                    RUNNER.parent.parent / "ess_types.py",
                    RUNNER.parent.parent / "schema.py",
                )
            },
        ),
    )
    storage.save(output / "state.json", state)
    try:
        run_saved_ess(
            input_directory,
            output,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        value = ConditionalLocalESS.model_validate_json((output / "ess.json").read_text())
        if value.input_id != expected_input_id or value.result_id != expected_result_id:
            raise ValueError("ESS calculation changed original input/result binding")
        validate_local_ess_targets(value, view.input, view.parameters)
        if stop_requested():
            raise InterruptedError("ESS calculation stopped before saving")
        storage.seal(output, value.version)
        state.update(status="complete")
        storage.save(output / "state.json", state)
        return read_local_ess(
            output, expected_input_id=expected_input_id, expected_result_id=expected_result_id
        )
    except BaseException as error:
        state.update(
            status="stopped"
            if isinstance(error, (InterruptedError, KeyboardInterrupt))
            else "failed",
            error=str(error),
        )
        storage.save(output / "state.json", state)
        raise
