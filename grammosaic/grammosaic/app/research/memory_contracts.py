"""Host memory snapshots: a content CAS is distinct from the manual event revision."""


from pydantic import ConfigDict, Field

from grammosaic.research.memory_contracts import CorrectMemory, ResearchMemory


class MemorySnapshot(ResearchMemory):
    snapshot_token: str = Field(pattern=r"^memory-snapshot-v1:[0-9a-f]{64}$")
class MemoryCorrection(CorrectMemory):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    snapshot_token: str = Field(pattern=r"^memory-snapshot-v1:[0-9a-f]{64}$")
