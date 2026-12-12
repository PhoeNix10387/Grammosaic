"""Language-level PSIS-LOO numerical results over explicit saved material."""

import math
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from .schema import ScientificModel as _ScientificModel


class ScientificModel(_ScientificModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class LOOPoint(ScientificModel):
    language_object_key: str
    y: Literal[0, 1]
    looic: float
    elpd_loo: float
    p_loo: float
    pareto_k: float | None
    psis_ess: float | None = Field(ge=0)


class LOONumbers(ScientificModel):
    looic: float
    elpd_loo: float
    p_loo: float
    observations: int = Field(gt=0)
    draws: int = Field(gt=1)
    seed: int = Field(gt=0)
    pareto_k_threshold: float
    bad_pareto_k_count: int = Field(ge=0)
    nonfinite_pareto_k_count: int = Field(ge=0)
    reliable: bool
    mcse_elpd_loo: float | None = Field(ge=0)
    observation_unit: Literal["language"] = "language"
    method: Literal["psis_loo"] = "psis_loo"
    posterior_approximation: Literal["INLA_joint_configuration_posterior"]
    relative_efficiency: Literal[1] = 1
    loo_version: str


class SavedLOO(LOONumbers):
    pointwise: list[LOOPoint]

    @model_validator(mode="after")
    def check_points(self):
        if (
            len(self.pointwise) != self.observations
            or len({p.language_object_key for p in self.pointwise}) != self.observations
        ):
            raise ValueError("LOO requires one contribution per language")
        for field in ("looic", "elpd_loo", "p_loo"):
            if not math.isclose(
                getattr(self, field),
                math.fsum(getattr(p, field) for p in self.pointwise),
                rel_tol=1e-8,
                abs_tol=1e-8,
            ):
                raise ValueError("LOO total differs from pointwise contributions")
        if not math.isclose(self.looic, -2 * self.elpd_loo, rel_tol=1e-8, abs_tol=1e-8):
            raise ValueError("LOOIC differs from elpd_loo")
        threshold = min(1 - 1 / math.log10(self.draws), 0.7)
        missing = sum(p.pareto_k is None for p in self.pointwise)
        bad = sum(
            p.pareto_k is None or p.pareto_k >= self.pareto_k_threshold for p in self.pointwise
        )
        if (
            not math.isclose(self.pareto_k_threshold, threshold)
            or self.nonfinite_pareto_k_count != missing
            or self.bad_pareto_k_count != bad
            or self.reliable != (bad == 0)
        ):
            raise ValueError("LOO reliability differs from pointwise Pareto diagnostics")
        return self


def validate_loo_sample(loo, rows):
    if loo is None:
        return
    outcomes = {}
    for row in rows:
        key, y = row["language_object_key"], row["y"]
        if key in outcomes and outcomes[key] != y:
            raise ValueError("LOO language has inconsistent original outcome")
        outcomes[key] = y
    if [(p.language_object_key, p.y) for p in loo.pointwise] != sorted(outcomes.items()):
        raise ValueError("LOO observation identities differ from original language sample")


def read_saved_loo(path, *, contributions, draws, seed):
    value = SavedLOO.model_validate_json(Path(path).read_text())
    validate_loo_sample(value, contributions)
    if value.draws != draws or value.seed != seed:
        raise ValueError("LOO differs from shared posterior sampling")
    return value


def run_saved_loo(
    result_directory,
    output_directory,
    *,
    stop_requested=lambda: False,
    on_process_started=None,
    state=None,
):
    """Execute PSIS from sealed joint draws using an explicit saved request.

    The output directory must contain request.json with input_id, result_id and
    joint_posterior file/checksum. The result directory supplies manifest.json,
    result.json and the immutable joint posterior. No fitting or resampling occurs.
    """
    from research_methods import execution

    from .execution import RUNNER

    execution.run_r(
        "loo",
        Path(result_directory),
        Path(output_directory),
        runner=RUNNER.with_name("loo_runner.R"),
        state=state,
        stop_requested=stop_requested,
        on_process_started=on_process_started,
    )
