"""Source identities and fixed matching endpoints used by the current data pipeline."""

from typing import Any, Literal

from grammosaic.platform.contracts import Model


class SourceIdentity(Model):
    snapshot: str
    version: str | None
    archive_sha256: str | None = None


class CorrespondenceObject(Model):
    database: str
    table: str
    object_id: str
    glottocode: str
    level: Literal["language", "dialect", "family"] | None = None
    language_level_codes: list[str]
    classification_consistent: bool
    classification_issues: list[str]
    classification: dict[str, Any]


class ObjectCorrespondence(Model):
    id: str
    language: CorrespondenceObject
    society: CorrespondenceObject
    method: Literal[
        "exact_glottocode",
        "language_to_dialect",
        "dialect_to_language",
        "shared_language",
        "nested_dialect",
        "coarse_group",
        "classification_conflict",
        "classification_unavailable",
    ]
    status: Literal["adopted", "candidate"]
    parent_language_code: str | None
    reason: str
