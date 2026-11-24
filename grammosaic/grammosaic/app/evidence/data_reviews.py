"""Return saved wide/inclusion citations to their original scientific request."""

from pydantic import ValidationError

from grammosaic.app.preparations import wide_contracts as w
from grammosaic.app.relationships import inclusion_contracts as i
from grammosaic.app.research.contracts.continuity import DataPosition
from grammosaic.app.research.contracts.data_discussions import InclusionDiscussion, WideDiscussion
from grammosaic.app.storage import PreparationRow, RelationshipJobRow
from grammosaic.errors import ConflictError

OUTPUTS = {
    "data.wide_schema": w.OwnedWideSchema,
    "data.wide_summary": w.OwnedWideSummary,
    "data.wide_page": w.OwnedWidePage,
    "data.availability": w.OwnedAvailability,
    "inclusion.result": i.OwnedInclusion,
    "inclusion.members": i.OwnedInclusionMembers,
    "inclusion.source": i.OwnedInclusionSource,
    "inclusion.predictive": i.OwnedInclusionPredictive,
}


def position(session, research_id, task, artifact):
    tool = artifact["tool"]
    try:
        output = OUTPUTS[tool].model_validate(artifact["data"]["value"])
    except ValidationError as exc:
        raise ConflictError("Saved evidence does not match its result contract") from exc
    args = artifact["input"]
    if artifact["research_id"] != research_id or task.research_id != research_id:
        raise ConflictError("Evidence belongs to another research")
    if tool.startswith("data."):
        row = session.get(PreparationRow, output.preparation_job_id)
        if (
            row is None
            or row.research_id != research_id
            or row.status != "ready"
            or row.generation != output.generation
        ):
            raise ConflictError("Original preparation is no longer readable")
        saved = row.payload
        content_id = (
            output.value.get("preparation_id")
            if isinstance(output.value, dict)
            else getattr(output.value, "preparation_id", None)
        )
        if content_id is not None and content_id != saved["preparation_id"]:
            raise ConflictError("Original wide content differs")
        binding = getattr(output.value, "binding", None)
        if binding and binding.source_preparation_id != saved["source_preparation_id"]:
            raise ConflictError("Original preparation content differs")
        request = WideDiscussion(
            preparation_job_id=row.id,
            read=w.WidePageRequest(
                source_preparation_id=saved["source_preparation_id"],
                preparation_id=saved["preparation_id"],
                expected_generation=row.generation,
                query=args.get("query") or {},
                offset=args.get("offset", 0),
                limit=args.get("limit", 50),
            ),
        )
    else:
        identity = output.job.id if isinstance(output, i.OwnedInclusion) else output.job_id
        row = session.get(RelationshipJobRow, identity)
        if (
            row is None
            or row.research_id != research_id
            or row.kind != "inclusion"
            or row.status != "succeeded"
        ):
            raise ConflictError("Original inclusion result is no longer readable")
        saved = row.payload
        if tool != "inclusion.source" and args.get("job_id") != row.id:
            raise ConflictError("Original inclusion request differs")
        value = output.value
        if isinstance(output, i.OwnedInclusion):
            valid = output.job == type(output.job).model_validate(saved)
        elif isinstance(output, i.OwnedInclusionMembers):
            valid = (
                value.input_id == saved["inclusion_input_id"]
                and value.result_id == saved["content_result_id"]
            )
        elif isinstance(output, i.OwnedInclusionPredictive) and value is not None:
            valid = value.input.input_id == saved["inclusion_input_id"] and value.result_id == (
                saved["content_result_id"] if value.kind == "posterior" else None
            )
        else:
            valid = True
        if not valid:
            raise ConflictError("Original inclusion content differs")
        request = InclusionDiscussion(
            job_id=identity,
            read=i.InclusionMembersRequest(
                inclusion_input_id=saved["inclusion_input_id"],
                content_result_id=saved["content_result_id"],
                query=args.get("query") or {},
                offset=args.get("offset", 0),
                limit=args.get("limit", 50),
            ),
            prediction_kind=args.get("kind") if tool == "inclusion.predictive" else None,
        )
    return DataPosition(request=request)
