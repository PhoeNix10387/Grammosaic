"""Conditional local ESS over explicit saved design and fit material.

The R backend fixes dependence hyperparameters at saved medians, uses logistic
of the saved language predictor mean, and removes only cross-language covariance
for its independent reference. It adds neither fixed prior precision nor jitter.
Family heterogeneity and within/between targets remain unsupported.
"""

import json
from pathlib import Path

from research_methods import execution as storage

from .ess_types import ConditionalLocalESS
from .execution import INPUT_VERSION, RESULT_VERSION
from .execution import RUNNER as BINARY_RUNNER

RUNNER = BINARY_RUNNER.with_name("local_ess.R")


def validate_local_ess_targets(value, input_view, parameters):
    """Check explicit original design, target weights, observation count and parameters.

    input_view may be a mapping or a model with specification, design.columns,
    planned_contrasts and sample.languages. It contains numerical design facts;
    no reader or mutable research state is accessed.
    """
    import numpy as np

    from .execution import _plain

    value, original, parameters = _plain(value), _plain(input_view), _plain(parameters)
    if original["specification"].get("family_decomposition") is not None:
        raise ValueError("Within/between ESS estimands are not defined")
    columns = original["design"]["columns"]
    if (
        [item["definition"] for item in value["estimates"]] != original["planned_contrasts"]
        or value["language_observations"] != original["sample"]["languages"]
        or value["conditions"]["full_columns"] != columns
    ):
        raise ValueError("ESS changed original design, targets or observations")
    fields = ("parameter", "variable_id", "code_id", "role")
    if [tuple(item[f] for f in fields) for item in value["parameter_estimates"]] != [
        tuple(item[f] for f in fields) for item in parameters
    ]:
        raise ValueError("ESS parameter mapping differs from the original result")
    transform = np.asarray(value["conditions"]["coordinate_transform"])
    if transform.shape != (len(columns), len(value["conditions"]["coordinate_labels"])):
        raise ValueError("ESS full-rank coordinates have inconsistent dimensions")
    for item in [*value["estimates"], *value["parameter_estimates"]]:
        coefficients = (
            [item["definition"]["parameter_weights"].get(column, 0.0) for column in columns]
            if "definition" in item
            else [float(column == item["parameter"]) for column in columns]
        )
        if not np.allclose(
            item["full_coefficients"], coefficients, rtol=0, atol=1e-12
        ) or not np.allclose(
            item["reduced_coefficients"], transform.T @ coefficients, rtol=0, atol=1e-12
        ):
            raise ValueError("ESS contrast failed to transform with the complete design")
    pairs = {
        (
            item["definition"]["variable_id"],
            item["definition"]["numerator_code_id"],
            item["definition"]["denominator_code_id"],
        ): item
        for item in value["estimates"]
        if item["definition"]["kind"] == "category_comparison"
    }
    for (variable, numerator, denominator), item in pairs.items():
        reverse = pairs.get((variable, denominator, numerator))
        if reverse is None:
            raise ValueError("ESS category comparison is missing its planned reverse direction")
        if item["status"] != reverse["status"]:
            raise ValueError("Reverse category comparisons must share ESS availability")
        if item["status"] == "available" and any(
            not np.isclose(item[f], reverse[f], rtol=1e-10, atol=0)
            for f in ("variance_dep", "variance_ind", "ess")
        ):
            raise ValueError("Reverse category comparisons must share the same ESS")


def read_saved_ess(path):
    """Validate complete numerical ESS, retaining optional caller metadata."""
    value = json.loads(Path(path).read_text())
    value.pop("display_label", None)
    return ConditionalLocalESS.model_validate(value)


def run_saved_ess(
    input_directory,
    output_directory,
    *,
    stop_requested=lambda: False,
    on_process_started=None,
    state=None,
):
    """Calculate from explicit saved numerical input/fit files without refitting.

    request.json in output_directory names result_directory and its immutable
    input_id/result_id. Input and result must include the prepared/fit RDS files
    and manifests produced by binary execution. No application reader is used.
    """
    input_directory, output_directory = Path(input_directory), Path(output_directory)
    request = json.loads((output_directory / "request.json").read_text())
    storage.verify(input_directory, INPUT_VERSION, request["input_id"])
    storage.verify(Path(request["result_directory"]), RESULT_VERSION, request["result_id"])
    meta = json.loads((input_directory / "input.json").read_text())
    spec = meta["specification"]
    if spec.get("family_heterogeneity") is not None or spec.get("family_decomposition") is not None:
        raise ValueError("Family model ESS is not implemented; baseline-only ESS is invalid")
    if spec["observation_model"] != "language-mean-linear-predictor-v1":
        raise ValueError("Conditional local ESS requires language-mean linear predictors")
    storage._run_r(
        "calculate",
        Path(input_directory),
        Path(output_directory),
        runner=RUNNER,
        state=state,
        stop_requested=stop_requested,
        on_process_started=on_process_started,
    )
    return read_saved_ess(Path(output_directory) / "ess.json")
