"""Validate retained matching identities and references without rerunning selection."""

import hashlib
import json

from grammosaic.data.samples.alignment import (
    GLOTTOLOG_ALIGNMENT_RULE,
)
from grammosaic.data.samples.analysis_scope import validate_language_scope
from grammosaic.data.samples.matching_types import (
    LanguageMatching,
    MatchingPopulation,
)
from grammosaic.data.samples.readable_utils import object_key


def content_id(model) -> str:
    payload = json.dumps(
        model.model_dump(mode="json", exclude={"id"}),
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def validate_population(population: MatchingPopulation) -> None:
    MatchingPopulation.model_validate(population.model_dump(mode="python"))
    validate_language_scope(population.language_source, population.languages)
    if population.id != content_id(population):
        raise ValueError("Matching population changed after freezing")
    expected_rule = GLOTTOLOG_ALIGNMENT_RULE
    if population.eligibility_rule != expected_rule:
        raise ValueError("Population version and eligibility rule differ")
    sources = {population.language_source, "dplace", "glottolog"}
    if set(population.sources) != sources or set(population.source_content_ids) != sources:
        raise ValueError("Matching population requires all three frozen source bindings")
    for objects, source in (
        (population.languages, population.language_source),
        (population.societies, "dplace"),
    ):
        if len({o.object_id for o in objects}) != len(objects):
            raise ValueError("Duplicate native object IDs in matching population")
        if len({o.object_key for o in objects}) != len(objects):
            raise ValueError("Duplicate source object keys in matching population")
        for obj in objects:
            if obj.object_key != object_key(
                source,
                population.sources[source],
                obj.table,
                obj.object_id,
            ):
                raise ValueError("Object identity differs from frozen source/table/native ID")
            if obj.endpoint and (
                obj.endpoint.object_id != obj.object_id
                or obj.endpoint.database != source
                or obj.endpoint.table != obj.table
            ):
                raise ValueError("Matching endpoint differs from its native object")
            if obj.endpoint:
                _validate_working_endpoint(obj.endpoint)
    languages = {o.object_id: o for o in population.languages}
    societies = {o.object_id: o for o in population.societies}
    seen = set()
    for link in population.correspondences:
        pair = link.language.object_id, link.society.object_id
        if pair in seen or pair[0] not in languages or pair[1] not in societies:
            raise ValueError("Invalid or duplicate correspondence endpoints")
        seen.add(pair)
        if (
            link.language != languages[pair[0]].endpoint
            or link.society != societies[pair[1]].endpoint
        ):
            raise ValueError("Correspondence does not refer to frozen population endpoints")


def _validate_working_endpoint(endpoint):
    classification = endpoint.classification
    working, glottolog = classification.get("working", {}), classification.get("glottolog", {})
    if working.get("rule") != GLOTTOLOG_ALIGNMENT_RULE or not endpoint.glottocode:
        raise ValueError("Current endpoint lacks primary-code working classification binding")
    if working.get("state") == "glottolog":
        if endpoint.level != glottolog.get(
            "level"
        ) or endpoint.language_level_codes != glottolog.get("language_level_codes"):
            raise ValueError("Working classification differs from fixed Glottolog evidence")
    elif working.get("state") != "primary_code_not_in_glottolog" or endpoint.level is not None:
        raise ValueError("Unknown primary code was given an adopted working level")


def validate_matching(population: MatchingPopulation, matching: LanguageMatching) -> None:
    """Check saved decisions against their frozen population, preserving original choices."""
    validate_population(population)
    LanguageMatching.model_validate(matching.model_dump(mode="python"))
    if matching.id != content_id(matching) or matching.population_id != population.id:
        raise ValueError("Matching identity differs from frozen population")
    societies = {obj.object_key: obj for obj in population.societies}
    languages = {obj.object_id: obj for obj in population.languages}
    society_keys = {obj.object_id: obj.object_key for obj in population.societies}
    links = {}
    for link in population.correspondences:
        key = society_keys[link.society.object_id]
        links.setdefault(key, {})[link.id] = link
    if len(matching.societies) != len(societies) or {
        row.society_object_key for row in matching.societies
    } != set(societies):
        raise ValueError("Matching must preserve every frozen society exactly once")
    for row in matching.societies:
        expected = links.get(row.society_object_key, {})
        if len(row.candidates) != len(expected) or {
            c.correspondence_id for c in row.candidates
        } != set(expected):
            raise ValueError("Matching candidates differ from frozen correspondences")
        selected = []
        for candidate in row.candidates:
            link = expected[candidate.correspondence_id]
            qualification = link.method if link.status == "adopted" else None
            if (
                candidate.language_object_key != languages[link.language.object_id].object_key
                or candidate.qualification != qualification
            ):
                raise ValueError("Candidate differs from its frozen correspondence")
            if candidate.selected:
                if qualification is None or not candidate.reason.startswith("selected_"):
                    raise ValueError("Selected candidate lacks adopted correspondence")
                selected.append(candidate.language_object_key)
            elif candidate.reason.startswith("selected_"):
                raise ValueError("Candidate selection reason differs from saved flag")
        if row.state == "matched":
            if selected != [row.language_object_key]:
                raise ValueError("Saved selected candidate differs from society assignment")
        elif selected or row.language_object_key is not None:
            raise ValueError("Unmatched society has a selected language")
        lottery = row.random_tie_break
        if lottery is not None:
            keys = lottery.candidate_language_keys
            candidate_keys = {c.language_object_key for c in row.candidates if c.qualification}
            if (
                len(keys) < 2
                or len(set(keys)) != len(keys)
                or not set(keys) <= candidate_keys
                or lottery.selected_index >= len(keys)
                or keys[lottery.selected_index] != row.language_object_key
                or row.state != "matched"
            ):
                raise ValueError("Saved tie record differs from selected candidate")
