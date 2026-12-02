"""Validate saved review evidence against its original owned objects, without recomputing it."""

import json

from pydantic import ValidationError

from grammosaic.app.preparations import review_contracts as c
from grammosaic.app.relationships.assistance import freeze_focus
from grammosaic.app.relationships.contracts import OwnedPredictiveOverview, OwnedPredictiveReview, PlanOut
from grammosaic.app.research.contracts.analysis import RelationshipFocus
from grammosaic.app.storage import (
    PreparationRow,
    RelationshipJobRow,
    RelationshipRevisionRow,
    ResearchRecord,
)
from grammosaic.data.samples.frozen_review_types import FrozenLocation
from grammosaic.errors import ConflictError, NotFoundError

REVIEW_ARTIFACTS = {
    "analysis.predictive": (None, OwnedPredictiveReview, "input_job_id"),
    "data.binding": (c.FrozenRead, c.OwnedBinding, "preparation_job_id"),
    "data.options": (c.OptionsRequest, c.OwnedOptions, "preparation_job_id"),
    "data.source": (c.SourceLocationRequest, c.OwnedSourceLocation, "preparation_job_id"),
    "analysis.support": (c.SupportReviewRequest, c.OwnedSupportReview, "plan_id"),
}


def _require(condition, message):
    if not condition:
        raise ConflictError(message)


def validate_review_artifact(session, research_id, task, artifact):
    """Shared by reference navigation and memory correction; no current-page fallback."""
    try:
        return _validate(session, research_id, task, artifact)
    except (ValidationError, KeyError, TypeError, AttributeError) as error:
        raise ConflictError("Original frozen-review evidence is incomplete or malformed") from error


def _validate(session, research_id, task, artifact):
    tool = artifact["tool"]
    request_type, output_type, identity_field = REVIEW_ARTIFACTS[tool]
    frozen = task.payload["input"]
    _require(
        task.research_id == research_id
        and frozen["id"] == research_id
        and artifact["research_id"] == research_id
        and artifact["status"] == "ok",
        "Original review is not successful evidence for this research",
    )
    args = artifact["input"]
    if tool == "analysis.predictive":
        return _predictive(session, research_id, args, artifact)
    identity = args[identity_field]
    _require(isinstance(identity, str) and bool(identity), "Original review identity is missing")
    command = request_type.model_validate(
        {
            key: value
            for key, value in args.items()
            if key not in {identity_field, "preparation_job_id"}
        },
        strict=True,
    )
    output = output_type.model_validate(artifact["data"]["value"], strict=True)
    focus, plan = None, None
    if tool == "analysis.support":
        focus = RelationshipFocus(
            analysis_plan=identity,
            analysis_revision=command.revision,
            analysis_contract=output.plan.specification.version,
        )
        revision = freeze_focus(session, research_id, focus.model_dump())
        plan = PlanOut.model_validate(revision.payload, strict=True)
        _require(plan.research_id == research_id, "Original review plan belongs to another study")
        preparation_id = plan.preparation.preparation_job_id
    else:
        preparation_id = identity
    _require(bool(preparation_id), "Original review has no frozen preparation")
    preparation = session.get(PreparationRow, preparation_id)
    research = session.get(ResearchRecord, research_id)
    if (
        preparation is None
        or research is None
        or preparation.research_id != research_id
        or preparation.owner_id != research.owner_id
    ):
        raise NotFoundError("Original owned review preparation not found")
    saved = preparation.payload
    _require(
        preparation.status == saved["status"] == "ready"
        and preparation.generation == saved["generation"] == command.expected_generation
        and output.generation == command.expected_generation
        and output.preparation_job_id == preparation.id
        and saved["source_preparation_id"] == command.source_preparation_id
        and saved["preparation_id"] == command.preparation_id,
        "Original review preparation identity or generation changed",
    )
    if plan:
        _require(
            all(
                getattr(plan.preparation, key) == saved.get(key)
                for key in ("source_preparation_id", "preparation_id", "catalog_context_id")
            ),
            "Original review preparation differs from its saved specification",
        )
    if identity_field == "preparation_job_id":
        _require(identity == preparation.id, "Review request targets a different preparation")

    value = output.value
    binding = value if tool == "data.binding" else getattr(value, "binding", None)
    if binding is not None:
        _require(
            all(
                getattr(binding, key) == saved["frozen_binding"][key]
                for key in (
                    "source_preparation_id",
                    "population_id",
                    "matching_id",
                    "catalog_context_id",
                )
            ),
            "Saved review facts belong to a different frozen preparation",
        )
    if tool == "analysis.support":
        _require(
            focus is not None
            and args["preparation_job_id"] == preparation.id
            and identity == focus.analysis_plan
            and command.revision == focus.analysis_revision
            and output.plan == plan
            and value.specification == plan.specification,
            "Saved support review differs from its original specification",
        )
    elif tool == "data.options":
        _require(
            all(code.variable_id in command.variable_ids for code in value.codes),
            "Saved options differ from the requested variables",
        )
    elif tool == "data.source":
        _require(
            output.location == command.location, "Saved source differs from its requested locator"
        )

    def locations(part):
        if isinstance(part, dict):
            if {"source_preparation_id", "artifact", "pointer"} <= part.keys():
                location = FrozenLocation.model_validate(part, strict=True)
                _require(
                    location.source_preparation_id == command.source_preparation_id
                    and location.catalog_context_id
                    == (
                        saved.get("catalog_context_id") if location.artifact == "catalog" else None
                    ),
                    "Saved source locator belongs to a different preparation or catalog",
                )
            else:
                for child in part.values():
                    locations(child)
        elif isinstance(part, list):
            for child in part:
                locations(child)

    # Source content itself is opaque; only its declared locator is an authority binding.
    locations(
        output.location.model_dump() if tool == "data.source" else value.model_dump(mode="json")
    )
    return focus


def _predictive(session, research_id, args, artifact):
    from grammosaic.assistant.tools.handlers.analysis import PredictiveInput

    command = PredictiveInput.model_validate(args, strict=True)
    focus = original_relationship_focus(session, research_id, artifact)
    model = OwnedPredictiveOverview if "edition" in artifact["data"]["value"] else OwnedPredictiveReview
    value = model.model_validate_json(
        json.dumps(artifact["data"]["value"]), strict=True
    )
    posterior = command.kind == "posterior"
    handle = focus.analysis_result if posterior else None
    content = focus.analysis_content_result_id if posterior else None
    _require(
        command.input_job_id == value.input_job_id == focus.analysis_input_job
        and value.input_id == focus.analysis_input_id
        and value.kind == command.kind
        and command.result_id == value.result_handle == handle
        and value.content_result_id == content
        and (not posterior or bool(handle and content))
        and (value.status == "complete") == (value.value is not None),
        "Predictive evidence differs from its original input or result",
    )
    if value.value is not None:
        check = value.value if isinstance(value.value, dict) else value.value.model_dump()
        _require(
            check["input_id"] == focus.analysis_input_id
            and check["result_id"] == content
            and check["kind"] == command.kind,
            "Predictive values belong to another input or result",
        )
    return focus


def original_relationship_focus(session, research_id, artifact):
    """Resolve one tool artifact's original objects without consulting a page or task target."""
    try:
        from grammosaic.app.research.discussions import artifact_binding

        tool, args, data = artifact["tool"], artifact["input"], artifact["data"]
        value = data["value"]
        binding = artifact_binding(artifact)
        if tool == "analysis.result":
            focus = RelationshipFocus.model_validate(binding, strict=True)
            _require(
                args["result_id"] == focus.analysis_result,
                "Result request differs from its original binding",
            )
            _require(
                value["input"]["input_id"] == focus.analysis_input_id
                and value["input"]["contract"] == focus.analysis_contract
                and value["result_id"] == focus.analysis_content_result_id,
                "Result values differ from their original binding",
            )
        elif tool == "analysis.plan":
            plan = value["plan"]
            _require("input_binding" in value, "Plan evidence omits its declared input binding")
            _require(
                plan["id"] == args["plan_id"]
                and plan["research_id"] == research_id
                and (args.get("revision") is None or args["revision"] == plan["revision"]),
                "Plan evidence differs from its original request",
            )
            focus = RelationshipFocus.model_validate(binding, strict=True)
        elif tool == "analysis.input":
            focus = RelationshipFocus.model_validate(binding, strict=True)
            _require(
                args["input_job_id"] == value["job"]["id"] == focus.analysis_input_job
                and value["job"]["input_id"] == focus.analysis_input_id
                and value["job"]["plan_id"] == value["plan"]["id"]
                and value["job"]["revision"] == value["plan"]["revision"]
                and value["job"]["research_id"] == research_id
                and value["value"]["input_id"] == focus.analysis_input_id
                and value["value"]["contract"] == focus.analysis_contract,
                "Input evidence differs from its original request or specification",
            )
        else:
            job = session.get(RelationshipJobRow, args["input_job_id"])
            if job is None or job.research_id != research_id:
                raise NotFoundError("Original owned input job not found")
            revision = session.get(RelationshipRevisionRow, (job.plan_id, job.payload["revision"]))
            if revision is None:
                raise ConflictError("Original input specification is unavailable")
            _require(
                value["input_id"] == job.payload["input_id"],
                "Read values differ from their original input",
            )
            result_handle, content_id = None, None
            if tool == "analysis.predictive":
                result_handle = args["result_id"]
                content_id = value["content_result_id"]
            elif tool == "analysis.location":
                location = args["location"]
                _require(
                    location["input_id"] == value["input_id"]
                    and location == value["location"]
                    and location["result_id"] == value["result_id"],
                    "Read location differs from its original input or result",
                )
                content_id = location["result_id"]
                if content_id is not None:
                    result_handle = args["result_id"]
            focus = RelationshipFocus(
                analysis_contract=revision.payload["specification"]["version"],
                analysis_plan=job.plan_id,
                analysis_revision=job.payload["revision"],
                analysis_input_job=job.id,
                analysis_input_id=job.payload["input_id"],
                analysis_result=result_handle,
                analysis_content_result_id=content_id,
            )
        revision = freeze_focus(session, research_id, focus.model_dump())
        if tool == "analysis.result":
            _require(
                value["input"]["specification"] == revision.payload["specification"],
                "Result numerical specification differs from its original revision",
            )
        return focus
    except (ValidationError, KeyError, TypeError, AttributeError) as error:
        raise ConflictError(
            "Original analysis artifact binding is incomplete or malformed"
        ) from error
