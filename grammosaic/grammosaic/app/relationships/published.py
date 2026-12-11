"""A saved fit is readable independently of the remaining postprocessing work."""

from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from grammosaic.app.storage import RelationshipJobRow, RelationshipResultRow


def published_result_binding(run=RelationshipJobRow, result=RelationshipResultRow):
    original = aliased(RelationshipJobRow)
    owns_input = select(original.id).where(
        original.id == result.payload["input_job_id"].as_string(),
        original.research_id == run.research_id,
        original.plan_id == run.plan_id,
        original.kind == "input",
        original.status == "ready",
        original.payload["input_id"].as_string() == result.payload["input_id"].as_string(),
    ).correlate(run, result).exists()
    return and_(
        run.kind == "run",
        run.status.in_(("running", "succeeded", "failed", "stopped", "interrupted")),
        result.run_id == run.id,
        result.id == run.payload["result_handle"].as_string(),
        result.payload["generation"].as_integer() == run.generation,
        *(run.payload[key].as_string() == result.payload[key].as_string()
          for key in ("input_job_id", "input_id", "content_result_id")),
        owns_input,
    )


def published_result_matches(session, run, result):
    return session.scalar(select(RelationshipResultRow.id)
                          .join(RelationshipJobRow, published_result_binding())
                          .where(RelationshipResultRow.id == result.id,
                                 RelationshipJobRow.id == run.id)) is not None
