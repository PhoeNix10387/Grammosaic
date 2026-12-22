"""Explicit variants of one program and one input boundary, never a persistent interpreter."""

import json
from typing import Annotated, Literal

from pydantic import Field, StrictInt, field_validator

from grammosaic.errors import NotFoundError
from grammosaic.platform.contracts import Model

CaseKey = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]


class CalculationCase(Model):
    key: CaseKey
    parameters_json: str = Field(description="JSON object of settings passed to run_case.")
    seed: StrictInt | None = Field(
        default=None,
        ge=0,
        le=2_147_483_647,
        description="Pass this seed to each stochastic routine in the script.",
    )

    @field_validator("parameters_json")
    @classmethod
    def validate_parameters(cls, text):
        parameters = json.loads(text)
        if not isinstance(parameters, dict):
            raise ValueError("Case parameters must be a JSON object.")
        return json.dumps(parameters, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class CaseOutcome(Model):
    key: CaseKey
    status: Literal["succeeded", "failed", "interrupted", "not_run"]
    elapsed_ms: StrictInt | None = Field(default=None, ge=0)


def freeze(root, cases):
    items = [
        {"key": item.key, "seed": item.seed, "parameters": json.loads(item.parameters_json)}
        for item in cases
    ]
    (root / "cases.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    (root / "work/cases.json").touch()
    (root / "work/case-status").mkdir()


def outcomes(root, cases):
    """Only an exited interpreter can register products. Script progress is informational."""
    from grammosaic.research.code import _safe_file

    for case in cases:
        state = "not_run"
        elapsed = None
        try:
            file = _safe_file(root / "work/case-status", case.key + ".json")
            if file.stat().st_size > 4096:
                raise ValueError
            item = CaseOutcome.model_validate_json(file.read_bytes())
            if item.key != case.key:
                raise ValueError
            state, elapsed = item.status, item.elapsed_ms
        except NotFoundError:
            pass
        except (ValueError, OSError):
            state = "interrupted"
        yield CaseOutcome(key=case.key, status=state, elapsed_ms=elapsed)


def collect(root, run):
    run.case_results = list(outcomes(root, run.cases))
    completed = {result.key for result in run.case_results if result.status == "succeeded"}
    missing = [case.key for case in run.cases if case.key not in completed]
    if missing and run.status in {"succeeded", "failed"}:
        run.status = "failed"
        if not run.error:
            run.error = "Cases without a completed result: " + ", ".join(missing)
    return completed
