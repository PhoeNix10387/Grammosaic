"""Owned result comparison and explicit common-sample execution."""

import logging
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from pydantic import Field, model_validator
from sqlalchemy import text

from grammosaic.app.preparations.contracts import PreparationOut, PrepareCurrentSelection
from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.app.preparations.review_contracts import BindDesignRequest
from grammosaic.app.relationships.contracts import (
    PrepareInput,
    SaveSpecification,
    StartRelationshipAnalysis,
    StopJob,
)
from grammosaic.app.storage import PreparationRow, ReceiptRecord, RelationshipJobRow
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Operation
from grammosaic.research.operation_receipts import read_receipt, request_digest

log = logging.getLogger(__name__)


class ModelResultReference(Model):
    result_id: str
    input_id: str
    content_result_id: str


class ModelComparisonRequest(Model):
    left: ModelResultReference
    right: ModelResultReference


class CommonSamplePlan(Model):
    plan_id: str
    expected_version: int = Field(ge=1)


class StartCommonSample(Operation):
    plans: list[CommonSamplePlan] | None = Field(
        default=None, min_length=2, description="Ordered saved plans. First is the baseline."
    )
    left_plan_id: str | None = None
    right_plan_id: str | None = None
    left_expected_version: int | None = Field(default=None, ge=1)
    right_expected_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def complete_request(self):
        pair = (
            self.left_plan_id,
            self.right_plan_id,
            self.left_expected_version,
            self.right_expected_version,
        )
        if self.plans is None and any(field is None for field in pair):
            raise ValueError("Supply plans or both legacy plan IDs and versions")
        if self.plans is not None and any(field is not None for field in pair):
            raise ValueError("Use one common-sample request format")
        return self

    def members(self):
        return (
            self.plans
            if self.plans is not None
            else [
                CommonSamplePlan(
                    plan_id=self.left_plan_id, expected_version=self.left_expected_version
                ),
                CommonSamplePlan(
                    plan_id=self.right_plan_id, expected_version=self.right_expected_version
                ),
            ]
        )


class FreezeObservations(Operation):
    plans: list[CommonSamplePlan] = Field(min_length=2)

    def members(self):
        return self.plans


class FixedObservationRead(Model):
    preparation_job_id: str


class CommonSampleStartOut(Model):
    preparation: PreparationOut
    plans: list[CommonSamplePlan] = Field(default_factory=list)


def start_common_sample(research, owner, research_id, command, *, task_context=None):
    fixed = isinstance(command, FreezeObservations)
    digest = request_digest(
        "fixed_observations" if fixed else "common_sample",
        research_id,
        None,
        command.model_dump(mode="json", exclude_none=True),
    )
    with research.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = research.owned(session, owner, research_id)
        source_task = research.check_task(session, research_id, task_context)
        previous = read_receipt(session, owner, command.operation_id, digest)
        if previous is not None:
            return previous
        members = command.members()
        identities = [member.plan_id for member in members]
        if len(set(identities)) != len(identities):
            raise ConflictError("共同样本比较需要各不相同的已保存方案。")
        plans = [deepcopy(research.plan_from_record(record, identity)) for identity in identities]
        from grammosaic.research.autoresearch import active_for_task

        active_for_task(record, source_task)
        if [p["version"] for p in plans] != [member.expected_version for member in members]:
            raise ConflictError("比较方案已修改，请读取当前方案后开始。")
        definitions = [p["definition"] for p in plans]
        responses = {definition["y_id"] for definition in definitions}
        if None in responses or (len(responses) < 2 if fixed else len(responses) != 1):
            raise ConflictError("共同观察冻结需要不同 Y。" if fixed else "同样本比较需要相同 Y。")
        designs = [research.execution_design(plan) for plan in plans]
        if not fixed and any(design.y_codes != designs[0].y_codes for design in designs[1:]):
            raise ConflictError("同样本比较需要相同的 Y 事件方向。")
        collections = {
            d.society_collection_id for d in designs if d.society_collection_id is not None
        }
        if len(collections) > 1:
            raise ConflictError("同样本比较需要同一社会集合。")
        variables = list(
            dict.fromkeys(
                [
                    *[definition["y_id"] for definition in definitions],
                    *[
                        term["variable_id"]
                        for definition in definitions
                        for term in definition["terms"]
                    ],
                ]
            )
        )
        from grammosaic.research.materials import same_material, saved_materials

        selected = {}
        for plan in plans:
            required = {
                plan["definition"]["y_id"],
                *[term["variable_id"] for term in plan["definition"]["terms"]],
            }
            for material in plan["variables"]:
                identity = material["measurement"]["id"]
                if identity not in required:
                    continue
                if identity in selected and not same_material(selected[identity], material):
                    raise ConflictError("同样本比较的同一测量必须采用同一材料解释和范围。")
                selected[identity] = material
        materials = [selected[identity] for identity in variables]
        current = saved_materials(record.payload, [material["id"] for material in materials])
        if any(not same_material(a, b) for a, b in zip(materials, current, strict=True)):
            raise ConflictError("比较方案的材料采用已改变，请读取当前材料并更新方案。")
        job, created = research.preparations.create_in_session(
            session,
            owner,
            research_id,
            PrepareCurrentSelection(
                operation_id=str(uuid4()),
                variables=variables,
                material_ids=[material["id"] for material in materials],
                response_variable_id=definitions[0]["y_id"],
                society_collection_id=next(iter(collections), None),
            ),
        )
        session.flush()
        row = session.get(PreparationRow, job["id"])
        row.binding = {
            **row.binding,
            "common_sample": {
                "plans": plans,
                "designs": [d.model_dump(mode="json") for d in designs],
                **({"fixed_observations": True} if fixed else {}),
            },
        }
        row.payload = {**row.payload, "analysis_requested": True}
        if not fixed:
            from grammosaic.app.research.user_messages import read_user_message
            from grammosaic.research.delegations import begin_comparison

            message = (
                read_user_message(session, source_task)
                if source_task and source_task.payload.get("user_message_event_id")
                else None
            )
            begin_comparison(session, record, plans, row, source=source_task, message=message)
        result = {
            "preparation": row.payload,
            "plans": [member.model_dump(mode="json") for member in members],
        }
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=result,
            )
        )
        session.commit()
    if created:
        research.preparations.dispatch(result["preparation"])
    return result


def resume_common_sample(actions, identity, generation):
    """Freeze support once, then bind each ordered member to the same sample."""
    preparations = actions.relationships.preparations
    try:
        with actions.database.session() as session:
            row = session.get(PreparationRow, identity)
            if not eligible(row, generation):
                return
            owner, research_id = row.owner_id, row.research_id
            request = deepcopy(row.binding["common_sample"])
            paths = row.binding
            frozen = dict(
                source_preparation_id=row.payload["source_preparation_id"],
                preparation_id=row.payload["preparation_id"],
                expected_generation=generation,
            )
        bounds = [
            actions.research.frozen_reviews.bind_design(
                owner, research_id, identity, BindDesignRequest(**frozen, design=design)
            )
            for design in request["designs"]
        ]
        from grammosaic.data.samples.frozen_review import FrozenPreparationReader
        from grammosaic.modeling.methods.model_comparison import (
            common_sample,
            fixed_observation_samples,
        )
        from grammosaic.modeling.methods.relationship_sources import SupportFailure

        specifications = [bound.specification.model_dump(mode="json") for bound in bounds]
        reader = FrozenPreparationReader.open(
            preparations._path(paths, "ordinary"),
            Path(paths["catalog"]),
            expected_preparation_id=frozen["source_preparation_id"],
        )
        fixed = request.get("fixed_observations", False)
        try:
            sample = (
                fixed_observation_samples(reader, specifications)
                if fixed
                else common_sample(reader, specifications)
            )
        except SupportFailure as error:
            raise ConflictError(error.message) from error
        except ValueError as error:
            raise ConflictError(str(error)) from error
        with actions.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = preparations._owned(session, owner, research_id, identity)
            if not eligible(row, generation):
                return
            if row.binding["common_sample"] != request:
                raise ConflictError("共同比较请求已改变。")
            row.binding = {**row.binding, "common_sample": {**request, "sample": sample}}
            jobs = []
            fixed_input_plans = {}
            for index, (bound, plan) in enumerate(zip(bounds, request["plans"], strict=True)):
                if fixed:
                    saved = actions.relationships.save_in_session(
                        session,
                        owner,
                        research_id,
                        SaveSpecification(
                            operation_id=str(uuid4()),
                            preparation=bound.preparation,
                            specification=bound.specification,
                        ),
                        workspace_plan=plan,
                    )
                    fixed_input_plans[saved["id"]] = {"index": index, "revision": saved["revision"]}
                    row.binding = {**row.binding, "fixed_input_plans": dict(fixed_input_plans)}
                    queued, _ = actions.relationships.enqueue_in_session(
                        session,
                        owner,
                        research_id,
                        saved["id"],
                        PrepareInput(
                            operation_id=str(uuid4()), expected_revision=saved["revision"]
                        ),
                        kind="input",
                    )
                    job_id = queued["id"]
                else:
                    started, _ = actions.relationships.start_in_session(
                        session,
                        owner,
                        research_id,
                        StartRelationshipAnalysis(
                            operation_id=str(uuid4()),
                            preparation=bound.preparation,
                            specification=bound.specification,
                        ),
                        workspace_plan=plan,
                        authorization_note=(
                            "用户明确请求在共同样本上拟合两个方案"
                            if len(bounds) == 2
                            else "用户明确请求在同一冻结样本上拟合整组方案"
                        ),
                    )
                    job_id = started["job"]["id"]
                job = session.get(RelationshipJobRow, job_id)
                if not fixed:
                    job.binding = {
                        **job.binding,
                        **(
                            {"delegation_id": row.binding["delegation_id"]}
                            if row.binding.get("delegation_id")
                            else {}
                        ),
                        "common_sample": {
                            "member_index": index,
                            "preparation_job_id": identity,
                            "sample_id": sample["id"],
                        },
                    }
                jobs.append(job.payload)
            contributions = (
                sample["members"][0]["contributions"] if fixed else sample["contributions"]
            )
            row.payload = {
                **row.payload,
                "analysis_input_job_id": jobs[0]["id"],
                "analysis_error": None,
                "comparison_input_job_ids": [job["id"] for job in jobs],
                "comparison_sample_id": sample["id"],
                "comparison_contribution_count": len(contributions),
                "comparison_language_count": len(
                    {item["language_object_key"] for item in contributions}
                ),
            }
            session.commit()
        for job in jobs:
            actions.relationships.dispatch(job)
    except Exception as error:
        log.exception("Common sample continuation failed for %s", identity)
        with actions.database.session() as session:
            row = session.get(PreparationRow, identity)
            if eligible(row, generation):
                if isinstance(error, ConflictError):
                    public_message = str(error)
                elif isinstance(error, FrozenAccessError):
                    public_message = "；".join(issue.message for issue in error.issues)
                else:
                    public_message = "共同样本输入准备未完成。"
                row.payload = {**row.payload, "analysis_error": public_message}
                session.commit()


def read_fixed_observations(research, owner, research_id, identity):
    with research.database.session() as session:
        row = research.preparations._owned(session, owner, research_id, identity)
        binding = row.binding.get("common_sample", {})
        if not binding.get("fixed_observations"):
            raise NotFoundError("没有此共同观察冻结任务。")
        payload = row.payload
        sample = binding.get("sample")
        jobs = payload.get("comparison_input_job_ids", [])
        if jobs and len(jobs) != len(binding["plans"]):
            raise ConflictError("共同观察冻结记录的成员数量不一致。")
        members = []
        for index, plan in enumerate(binding["plans"]):
            job = session.get(RelationshipJobRow, jobs[index]) if index < len(jobs) else None
            if jobs and (
                job is None
                or job.research_id != research_id
                or sample is None
                or job.binding.get("common_sample", {}).get("sample_id") != sample["id"]
                or job.binding.get("common_sample", {}).get("member_index") != index
                or job.binding.get("common_sample", {}).get("preparation_job_id") != row.id
            ):
                raise ConflictError("共同观察冻结记录的成员绑定不一致。")
            members.append(
                {
                    "plan_id": plan["id"],
                    "expected_version": plan["version"],
                    "y_id": plan["definition"]["y_id"],
                    "input_job": job.payload if job else None,
                }
            )
        return {
            "preparation_job_id": row.id,
            "preparation_status": row.status,
            "error": (
                payload.get("analysis_error")
                or "；".join(issue["message"] for issue in payload.get("public_issues", []))
                or payload.get("error")
            ),
            "sample_id": sample["id"] if sample else None,
            "contributions": payload.get("comparison_contribution_count"),
            "languages": payload.get("comparison_language_count"),
            "members": members,
        }


def eligible(row, generation):
    return (
        row is not None
        and row.generation == generation
        and row.status == "ready"
        and bool(row.binding.get("common_sample"))
        and not row.payload.get("analysis_stopped")
        and not row.payload.get("analysis_input_job_id")
    )


def stop_common_sample(actions, session, row, operation_id):
    if not row.binding.get("common_sample"):
        return
    row.payload = {**row.payload, "analysis_stopped": True}
    for identity in row.payload.get("comparison_input_job_ids", []):
        job = actions.relationships._job(session, row.owner_id, row.research_id, identity)
        actions.relationships.stop_in_session(
            session,
            row.owner_id,
            row.research_id,
            identity,
            StopJob(operation_id=str(uuid4()), expected_generation=job.generation),
        )
