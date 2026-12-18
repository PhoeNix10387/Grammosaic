"""An original task reference is an identity, never an access grant."""

from typing import Literal

from pydantic import Field, JsonValue

from grammosaic.app.research.contracts.continuity import ReadingPosition
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import RecordTarget


class NavigationRequest(Model):
    task_id: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    return_to: ReadingPosition | None = None


class NavigationOut(Model):
    version: Literal["owned-reference-navigation-v1"] = "owned-reference-navigation-v1"
    research_id: str
    task_id: str
    reference: str
    status: Literal["resolved", "unknown"]
    reason: str | None = None
    target: ReadingPosition | None = None
    origins: list[RecordTarget] = Field(default_factory=list)
    return_to: ReadingPosition | None = None
    value: JsonValue = None
