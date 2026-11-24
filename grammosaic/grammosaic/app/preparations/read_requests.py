"""Shared original coverage requests without owned response dependencies."""

from pydantic import ConfigDict, Field, StrictInt

from grammosaic.data.samples.analysis_wide_reader import WideQuery
from grammosaic.modeling.methods.additive_contracts import Specification
from grammosaic.platform.contracts import Model


class FrozenRead(Model):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    source_preparation_id: str = Field(min_length=1)
    preparation_id: str | None = Field(default=None, min_length=1)
    expected_generation: StrictInt = Field(ge=1)


class WideRead(FrozenRead):
    query: WideQuery = Field(default_factory=WideQuery)


class WideSummaryRequest(WideRead):
    specification: Specification | None = None


class WidePageRequest(WideRead):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)


class ClassificationRequest(WideRead):
    language_ids: list[str] | None = None
