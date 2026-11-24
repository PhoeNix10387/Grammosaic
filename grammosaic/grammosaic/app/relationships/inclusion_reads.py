"""Original inclusion read requests without owned output dependencies."""

from pydantic import Field

from grammosaic.modeling.methods.inclusion_types import InclusionMemberQuery
from grammosaic.platform.contracts import Model


class InclusionRead(Model):
    inclusion_input_id: str
    content_result_id: str


class InclusionMembersRequest(InclusionRead):
    query: InclusionMemberQuery = Field(default_factory=InclusionMemberQuery)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)
