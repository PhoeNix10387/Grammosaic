"""Host memory snapshots: a content CAS is distinct from the manual event revision."""

from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from grammosaic.app.research.contracts.analysis import RelationshipFocus
from grammosaic.platform.contracts import Model
from grammosaic.research.memory_contracts import CorrectMemory, ResearchMemory


class MemorySnapshotRequest(Model):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    discussion_target: RelationshipFocus | None = None

    @field_validator("discussion_target", mode="before")
    @classmethod
    def strict_target(cls, value):
        if value is None:
            return None
        return RelationshipFocus.model_validate(value, strict=True)


class MemorySnapshot(ResearchMemory):
    snapshot_token: str = Field(pattern=r"^memory-snapshot-v1:[0-9a-f]{64}$")
    discussion_target: RelationshipFocus | None
    discussion_scope: Literal["explicit", "unknown"]


class MemoryCorrection(CorrectMemory, MemorySnapshotRequest):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    snapshot_token: str = Field(pattern=r"^memory-snapshot-v1:[0-9a-f]{64}$")
