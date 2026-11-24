"""Frozen analytical society assignments; source eligibility remains data-owned."""

from typing import Literal

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr

from grammosaic.data.samples.preparation_types import (
    CorrespondenceObject,
    ObjectCorrespondence,
    SourceIdentity,
)
from grammosaic.platform.contracts import Model

Scalar = StrictStr | StrictBool | StrictInt | StrictFloat | None

MATCHING_RULE = "qualification-first-nearest-language-v2"
Qualification = Literal["exact_glottocode", "language_to_dialect"]
CandidateReason = Literal[
    "selected_unique_eligible",
    "selected_nearest",
    "not_adopted",
    "lower_qualification",
    "farther",
    "selected_random_tie",
    "not_selected_random_tie",
    "coordinate_unresolved",
]
MatchingState = Literal[
    "matched", "missing_society_code", "no_eligible_candidate", "coordinate_unresolved"
]


class MatchingObject(Model):
    object_key: StrictStr
    object_id: StrictStr
    table: StrictStr
    name: StrictStr | None
    latitude: Scalar
    longitude: Scalar
    endpoint: CorrespondenceObject | None


class MatchingPopulation(Model):
    version: Literal["language-matching-population-v2"] = "language-matching-population-v2"
    id: StrictStr = ""
    language_source: Literal["grambank", "wals"]
    society_collection_id: StrictStr
    # SourceIdentity dictionaries plus complete source-store byte identities.
    sources: dict[str, SourceIdentity]
    source_content_ids: dict[str, StrictStr]
    eligibility_rule: StrictStr
    languages: tuple[MatchingObject, ...]
    societies: tuple[MatchingObject, ...]
    correspondences: tuple[ObjectCorrespondence, ...]


class MatchCandidate(Model):
    correspondence_id: StrictStr
    language_object_key: StrictStr
    qualification: Qualification | None
    point_state: Literal["valid", "missing", "invalid"]
    distance_km: StrictFloat | None = Field(default=None, ge=0)
    selected: StrictBool = False
    reason: CandidateReason


class RandomTieBreak(Model):
    candidate_language_keys: tuple[StrictStr, ...]
    # SHA256-derived independent PRNG seed for this society; hexadecimal integer.
    draw_seed: StrictStr
    selected_index: StrictInt = Field(ge=0)


class SocietyLanguageMatch(Model):
    society_object_key: StrictStr
    language_object_key: StrictStr | None = None
    state: MatchingState
    society_point_state: Literal["valid", "missing", "invalid"]
    nearest_distance_km: StrictFloat | None = None
    second_distance_km: StrictFloat | None = None
    distance_gap_km: StrictFloat | None = None
    random_tie_break: RandomTieBreak | None = None
    candidates: tuple[MatchCandidate, ...]


class LanguageMatching(Model):
    version: Literal["society-language-matching-v3"] = "society-language-matching-v3"
    id: StrictStr = ""
    population_id: StrictStr
    rule: Literal["qualification-first-nearest-language-v2"] = MATCHING_RULE
    earth_radius_km: Literal[6371.0088] = 6371.0088
    numerical_tie_tolerance_km: Literal[1e-9] = 1e-9
    tie_break_method: Literal["sha256-society-seeded-mt19937-v1"] = (
        "sha256-society-seeded-mt19937-v1"
    )
    tie_break_seed: StrictInt = Field(default=0, ge=0)
    societies: tuple[SocietyLanguageMatch, ...]
