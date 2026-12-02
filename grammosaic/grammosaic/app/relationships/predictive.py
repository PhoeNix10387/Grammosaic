"""Predictive checks and explicit retries on original inputs and fitted results."""

import logging
from contextlib import contextmanager, suppress
from time import monotonic

from sqlalchemy import text

from grammosaic.app.storage import RelationshipJobRow
from grammosaic.assistant.workflows.predictive_feedback import predictive_overview
from grammosaic.modeling.methods.additive_contracts import OBSERVATION_MODEL, frozen_specification
from grammosaic.modeling.methods.predictive_service import calculate_predictive_review

log = logging.getLogger(__name__)


@contextmanager
def predictive_timer(identity, generation, kind):
    started = monotonic()
    try:
        yield
    finally:
        log.info(
            "Predictive check run=%s generation=%s kind=%s elapsed_seconds=%.3f",
            identity,
            generation,
            kind,
            monotonic() - started,
        )


def calculate_for_run(service, identity, generation, binding, payload, directory, result_id):
    request = payload.get("predictive")
    if (
        not request
        or frozen_specification(binding["plan"]["specification"]).observation_model
        != OBSERVATION_MODEL
    ):
        return
    input_directory = service._path(binding["input_directory"])
    kind = "posterior"
    if service.cancelled(identity, generation):
        raise InterruptedError("Run stopped before predictive check")
    _state(service, identity, generation, kind, "running")
    output = directory / "predictive" / kind
    try:
        with predictive_timer(identity, generation, kind):
            calculate_predictive_review(
                input_directory,
                output,
                kind=kind,
                expected_input_id=payload["input_id"],
                result_directory=directory,
                expected_result_id=result_id,
                draws=None,
                seed=request["seed"],
                stop_requested=lambda: service.cancelled(identity, generation),
                overview_projection=predictive_overview,
                on_process_started=lambda pid: service.record_process(
                    identity, generation, pid
                ),
            )
        status, error = "available", None
    except InterruptedError:
        _state(service, identity, generation, kind, "stopped", "预测检查已停止。")
        raise
    except Exception:
        log.exception("Predictive %s check failed for run %s", kind, identity)
        status, error = "failed", "预测检查未完成；模型拟合结果仍保留。"
    if service.cancelled(identity, generation):
        raise InterruptedError("Run stopped during predictive check")
    _state(service, identity, generation, kind, status, error)


def retry_active(row, generation, kind):
    return (
        row is not None
        and row.kind == "run"
        and row.status == "succeeded"
        and row.generation == generation
        and (row.payload.get("predictive") or {}).get(kind) == "running"
    )


def retry_cancelled(service, identity, generation, kind):
    with service.database.session() as session:
        row = session.get(RelationshipJobRow, identity)
        if not retry_active(row, generation, kind):
            return True
        service.research.owned(session, row.binding["owner"], row.research_id)
        return False


def retry_for_run(service, identity, generation, kind):
    with service.database.session() as session:
        row = session.get(RelationshipJobRow, identity)
        if not retry_active(row, generation, kind):
            return
        binding, payload = dict(row.binding), dict(row.payload)
    input_directory = service._path(binding["input_directory"])
    directory = service._path(binding["directory"])
    request = payload["predictive"]
    try:
        with predictive_timer(identity, generation, kind):
            calculate_predictive_review(
                input_directory,
                (input_directory if kind == "prior" else directory) / "predictive" / kind,
                kind=kind,
                expected_input_id=payload["input_id"],
                result_directory=directory if kind == "posterior" else None,
                expected_result_id=payload["content_result_id"] if kind == "posterior" else None,
                draws=request["draws"] if kind == "prior" else None,
                seed=request["seed"],
                stop_requested=lambda: retry_cancelled(service, identity, generation, kind),
                overview_projection=predictive_overview,
                on_process_started=lambda pid: service.record_process(
                    identity, generation, pid, predictive_kind=kind
                ),
            )
        _state(service, identity, generation, kind, "available", retry=True)
    except InterruptedError:
        # Record an interruption only while this retry is still active; an
        # existing stop or recovery state always wins over a late worker.
        with suppress(InterruptedError):
            _state(service, identity, generation, kind, "stopped", "预测检查已停止。", retry=True)
        return
    except Exception:
        log.exception("Predictive %s retry failed for run %s", kind, identity)
        with suppress(InterruptedError):
            _state(
                service,
                identity,
                generation,
                kind,
                "failed",
                "预测检查未完成；模型拟合结果仍保留。",
                retry=True,
            )


def _state(service, identity, generation, kind, status, error=None, *, retry=False):
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        row = session.get(RelationshipJobRow, identity)
        if (
            not retry_active(row, generation, kind)
            if retry
            else row is None or row.status != "running" or row.generation != generation
        ):
            raise InterruptedError("Predictive run is no longer active")
        prediction = {**row.payload["predictive"], kind: status}
        if error:
            prediction["errors"] = {**prediction["errors"], kind: error}
        else:
            prediction["errors"] = {
                key: value for key, value in prediction["errors"].items() if key != kind
            }
        service._update(row, row.status, predictive=prediction)
        context = row.binding.get("predictive_retry_contexts", {}).get(kind, {}) if retry else {}
        if retry and status in {"available", "failed", "stopped"}:
            from grammosaic.research.background_work import mark

            mark(row, context.get("delegation_id"), predictive_kind=kind)
        owner, research_id = row.binding.get("owner"), row.research_id
        session.commit()
    if retry and status in {"available", "failed", "stopped"} and context.get("task_context"):
        from grammosaic.research.background_work import deliver

        deliver(service.research, owner, research_id)
