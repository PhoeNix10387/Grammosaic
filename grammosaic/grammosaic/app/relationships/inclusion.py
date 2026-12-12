"""Inclusion work on the existing numerical queue, with independent saved identities."""

import json
import logging
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from grammosaic.app.relationships import inclusion_contracts as c
from grammosaic.app.relationships.contracts import JobOut, OwnedInput, RunPredictiveProgress
from grammosaic.app.relationships.service import guard_jobs
from grammosaic.app.storage import RelationshipJobRow
from grammosaic.data.samples.foundation_context import open_analysis_context
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.errors import ConflictError, StaleVersionError
from grammosaic.modeling.methods import inclusion_predictive, inclusion_service
from grammosaic.research.operation_receipts import read_receipt
from grammosaic.research.workspace import now

log = logging.getLogger(__name__)


class InclusionService:
    def __init__(self, relationships):
        self.relationships = relationships
        self.database = relationships.database

    def start(self, owner, research_id, command):
        s = self.relationships
        digest = s._digest("inclusion", research_id, command.relationship_input_job_id, command)
        # Scientific input reads happen outside the write transaction.
        original = s.input(
            owner, research_id, command.relationship_input_job_id, command.relationship_input_id
        )
        original = OwnedInput.model_validate(original)
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            previous = read_receipt(session, owner, command.operation_id, digest)
            if previous is not None:
                return previous
            s._plan(session, owner, research_id, original.plan.id)
            parent = s._job(session, owner, research_id, command.relationship_input_job_id, "input")
            if (
                parent.status != "ready"
                or parent.payload["input_id"] != command.relationship_input_id
                or parent.generation != original.job.generation
            ):
                raise ConflictError("原关系输入或执行代次已改变。")
            guard_jobs(
                session,
                research_id,
                plan_id=original.plan.id,
                revision=original.plan.revision,
                kind="inclusion",
                input_id=command.relationship_input_id,
                request=command.model_dump(mode="json", exclude={"operation_id"}),
            )
            preparation = s._preparation(
                session, owner, research_id, original.plan.preparation, original.plan.specification
            )
            identity = str(uuid4())
            job = JobOut(
                id=identity,
                research_id=research_id,
                plan_id=original.plan.id,
                revision=original.plan.revision,
                kind="inclusion",
                status="queued",
                generation=1,
                created_at=now(),
                updated_at=now(),
                input_job_id=parent.id,
                input_id=command.relationship_input_id,
                predictive=RunPredictiveProgress(draws=command.draws, seed=command.seed)
                if command.predictive
                else None,
            ).model_dump(mode="json")
            session.add(
                RelationshipJobRow(
                    id=identity,
                    research_id=research_id,
                    plan_id=original.plan.id,
                    kind="inclusion",
                    status="queued",
                    generation=1,
                    payload=job,
                    binding={
                        "owner": owner,
                        "plan": original.plan.model_dump(mode="json"),
                        "ordinary": preparation.binding["ordinary"],
                        "catalog": preparation.binding["catalog"],
                        "relationship_input_directory": parent.binding["directory"],
                        "request": command.model_dump(mode="json"),
                    },
                )
            )
            s._save_receipt(session, owner, command, digest, job)
            session.commit()
        s.dispatch(job)
        return job

    def work(self, identity, generation):
        s = self.relationships
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(RelationshipJobRow, identity)
            if row is None or row.status != "queued" or row.generation != generation:
                return
            s._update(row, "running")
            binding, payload = deepcopy(row.binding), deepcopy(row.payload)
            session.commit()
        relative = Path("relationships") / identity / str(generation)
        root = s.config.runtime_root / relative

        def stop():
            return s.cancelled(identity, generation)

        def process(pid):
            return s.record_process(identity, generation, pid)

        try:
            if stop():
                raise InterruptedError("Inclusion stopped before preparation")
            request = binding["request"]
            if binding.get("checks_only"):
                input_directory = s._path(binding["inclusion_input_directory"])
                result_directory = s._path(binding["inclusion_result_directory"])
                catalog = open_analysis_context(s._path(binding["catalog"]))
                input_id, result_id = payload["inclusion_input_id"], payload["content_result_id"]
            else:
                reader = FrozenPreparationReader.open(
                    s._path(binding["ordinary"]),
                    s._path(binding["catalog"]),
                    expected_preparation_id=binding["plan"]["preparation"]["source_preparation_id"],
                )
                catalog = reader.catalog
                inp = inclusion_service.prepare_inclusion_saved(
                    reader,
                    s._path(binding["relationship_input_directory"]),
                    root / "input",
                    expected_relationship_input_id=payload["input_id"],
                    resources=s.config,
                    intercept_prior=request["intercept_prior"],
                    y_prior=request["y_prior"],
                    stop_requested=stop,
                )
                self._progress(
                    identity,
                    generation,
                    inclusion_input_id=inp.input_id,
                    paths={"inclusion_input_directory": str(relative / "input")},
                )
                result = inclusion_service.fit_inclusion_saved(
                    root / "input",
                    root / "run",
                    expected_input_id=inp.input_id,
                    catalog=catalog,
                    stop_requested=stop,
                    on_process_started=process,
                )
                self._progress(
                    identity,
                    generation,
                    content_result_id=result.result_id,
                    paths={"inclusion_result_directory": str(relative / "run")},
                )
                input_directory, result_directory = root / "input", root / "run"
                input_id, result_id = inp.input_id, result.result_id
            if payload.get("predictive"):
                from grammosaic.app.relationships.predictive import _state

                for kind in (
                    ("prior", "posterior")
                    if request.get("kind") == "both"
                    else (request.get("kind", "posterior"),)
                ):
                    if stop():
                        raise InterruptedError("Inclusion checks stopped")
                    _state(s, identity, generation, kind, "running")
                    try:
                        inclusion_predictive.calculate_inclusion_predictive(
                            input_directory,
                            catalog=catalog,
                            kind=kind,
                            expected_input_id=input_id,
                            expected_relationship_input_id=payload["input_id"],
                            result_directory=result_directory if kind == "posterior" else None,
                            expected_result_id=result_id if kind == "posterior" else None,
                            draws=request["draws"],
                            seed=request["seed"],
                            stop_requested=stop,
                            on_process_started=process,
                        )
                        _state(s, identity, generation, kind, "available")
                    except InterruptedError:
                        raise
                    except Exception:
                        log.exception("Inclusion %s predictive check failed: %s", kind, identity)
                        _state(
                            s, identity, generation, kind, "failed", "预测检查失败；拟合已保存。"
                        )
            if stop():
                raise InterruptedError("Inclusion stopped before commit")
            self._progress(identity, generation, status="succeeded", result_handle=identity)
        except Exception as error:
            log.exception("Inclusion job failed: %s", identity)
            with self.database.session() as session:
                session.execute(text("BEGIN IMMEDIATE"))
                row = session.get(RelationshipJobRow, identity)
                if row is not None and row.status == "running" and row.generation == generation:
                    s._update(
                        row,
                        "stopped" if isinstance(error, InterruptedError) else "failed",
                        error="纳入模型执行未完成；已保存输入和公开状态。",
                    )
                    session.commit()

    def _progress(self, identity, generation, *, paths=None, status="running", **fields):
        s = self.relationships
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(RelationshipJobRow, identity)
            if row is None or row.status != "running" or row.generation != generation:
                raise InterruptedError("Inclusion generation stopped")
            s.research.owned(session, row.binding["owner"], row.research_id)
            if paths:
                row.binding = {**row.binding, **paths}
            s._update(row, status, **fields)
            session.commit()

    def _snapshot(self, owner, research_id, identity, command):
        with self.database.session() as session:
            row = self.relationships._job(session, owner, research_id, identity, "inclusion")
            if (
                row.status != "succeeded"
                or row.payload.get("inclusion_input_id") != command.inclusion_input_id
                or row.payload.get("content_result_id") != command.content_result_id
            ):
                raise ConflictError("纳入结果尚未完成或原身份不匹配。")
            return deepcopy((row.generation, row.payload, row.binding))

    def read(self, owner, research_id, identity, command, operation="result"):
        s = self.relationships
        before = self._snapshot(owner, research_id, identity, command)
        _, job, binding = before
        reader = s._read(
            inclusion_service.open_inclusion,
            s._path(binding["inclusion_input_directory"]),
            s._path(binding["inclusion_result_directory"]),
            catalog=s._read(open_analysis_context, s._path(binding["catalog"])),
            expected_input_id=command.inclusion_input_id,
            expected_result_id=command.content_result_id,
            expected_relationship_input_id=job["input_id"],
        )
        if operation == "result":
            value = c.OwnedInclusion(
                job=job, relationship_input_id=job["input_id"], value=s._read(reader.result_view)
            )
        elif operation == "members":
            value = c.OwnedInclusionMembers(
                job_id=identity,
                value=s._read(
                    reader.page, command.query, offset=command.offset, limit=command.limit
                ),
            )
        elif operation == "source":
            value = c.OwnedInclusionSource(
                job_id=identity, value=s._read(reader.read_location, command.location)
            )
        elif operation == "predictive":
            directory = (
                s._path(
                    binding["inclusion_input_directory"]
                    if command.kind == "prior"
                    else binding["inclusion_result_directory"]
                )
                / "predictive"
                / command.kind
            )
            prediction = (
                s._read(
                    inclusion_predictive.read_inclusion_predictive,
                    directory,
                    expected_input_id=command.inclusion_input_id,
                    expected_result_id=command.content_result_id
                    if command.kind == "posterior"
                    else None,
                )
                if directory.exists()
                else None
            )
            value = c.OwnedInclusionPredictive(
                job_id=identity,
                status="complete" if prediction else "not_performed",
                value=c.InclusionPredictiveReview.model_validate_json(json.dumps(prediction))
                if prediction
                else None,
            )
        else:
            raise ValueError("Unknown inclusion read")
        if before != self._snapshot(owner, research_id, identity, command):
            raise StaleVersionError("纳入结果状态在读取期间改变。")
        return value

    def start_checks(self, owner, research_id, identity, command):
        """Explicit checks of a saved fit; reuses the same queue and never refits."""
        s = self.relationships
        before = self._snapshot(owner, research_id, identity, command)
        _, original, binding = before
        digest = s._digest("inclusion_checks", research_id, identity, command)
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = s._job(session, owner, research_id, identity, "inclusion")
            previous = read_receipt(session, owner, command.operation_id, digest)
            if previous is not None:
                return previous
            if before != (row.generation, row.payload, row.binding):
                raise ConflictError("原纳入结果已改变。")
            guard_jobs(
                session,
                research_id,
                plan_id=row.plan_id,
                revision=original["revision"],
                kind="inclusion",
                input_id=original["input_id"],
                request=command.model_dump(mode="json", exclude={"operation_id"}),
            )
            new_id = str(uuid4())
            job = JobOut.model_validate(
                {
                    **original,
                    "id": new_id,
                    "status": "queued",
                    "generation": 1,
                    "created_at": now(),
                    "updated_at": now(),
                    "result_handle": None,
                    "predictive": RunPredictiveProgress(draws=command.draws, seed=command.seed),
                }
            ).model_dump(mode="json")
            session.add(
                RelationshipJobRow(
                    id=new_id,
                    research_id=research_id,
                    plan_id=row.plan_id,
                    kind="inclusion",
                    status="queued",
                    generation=1,
                    payload=job,
                    binding={
                        **{k: v for k, v in binding.items() if k != "process"},
                        "checks_only": True,
                        "source_job_id": identity,
                        "request": command.model_dump(mode="json"),
                    },
                )
            )
            s._save_receipt(session, owner, command, digest, job)
            session.commit()
        s.dispatch(job)
        return job
