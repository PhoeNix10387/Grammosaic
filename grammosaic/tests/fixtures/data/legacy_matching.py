"""Synthetic retained-format fixture builder, copied from retired matching implementation.

Inputs are dictionaries with language_source, languages, societies and correspondences.
Objects supply object_id, object_key, point (latitude/longitude or None), point_state,
and endpoint presence. Correspondences supply id, language/society object_id, status
and method. No eligibility, source alignment or scientific values are inferred here.
"""

import hashlib
import json
import math
import random
from collections import defaultdict
from types import SimpleNamespace

from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.matching import content_id, validate_population
from grammosaic.data.samples.matching_types import LanguageMatching, MatchingPopulation

MATCHING_RULE = "qualification-first-nearest-language-v2"


def _record(value):
    if isinstance(value, dict):
        return SimpleNamespace(**{key: _record(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return [_record(item) for item in value]
    return value


def _plain(value):
    if isinstance(value, SimpleNamespace):
        return {key: _plain(item) for key, item in vars(value).items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _candidate(**fields):
    return SimpleNamespace(selected=False, **fields)


def great_circle_km(first, second) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*first, *second))
    h = math.sin((lat2 - lat1) / 2) ** 2 + (
        math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    h = min(1.0, max(0.0, h))
    return 6371.0088 * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def select_candidates(population: dict, *, tie_break_seed: int = 0) -> list[dict]:
    """Rank data-owned adopted candidates. Values, Y and filters are not inputs."""
    population = _record(population)
    if type(tie_break_seed) is not int or tie_break_seed < 0:
        raise ValueError("Tie-break seed must be a nonnegative integer")
    languages = {o.object_id: o for o in population.languages}
    by_society = defaultdict(list)
    for link in population.correspondences:
        by_society[link.society.object_id].append(link)
    matches = []
    priorities = {"exact_glottocode": 0, "language_to_dialect": 1}
    for society in population.societies:
        point, point_state = society.point, society.point_state
        candidates = []
        for link in sorted(by_society[society.object_id], key=lambda row: row.id):
            language = languages[link.language.object_id]
            loc, loc_state = language.point, language.point_state
            adopted = link.status == "adopted" and link.method in priorities
            if link.status == "adopted" and not adopted:
                raise ValueError("Unknown adopted candidate method")
            candidates.append(
                _candidate(
                    correspondence_id=link.id,
                    language_object_key=language.object_key,
                    qualification=link.method if adopted else None,
                    point_state=loc_state,
                    distance_km=great_circle_km(point, loc) if point and loc else None,
                    reason="coordinate_unresolved" if adopted else "not_adopted",
                )
            )
        eligible = [c for c in candidates if c.qualification is not None]
        state = "no_eligible_candidate" if society.endpoint else "missing_society_code"
        selected = None
        tie_break = None
        distances = []
        if eligible:
            best = min(priorities[c.qualification] for c in eligible)
            top = [c for c in eligible if priorities[c.qualification] == best]
            for c in eligible:
                if c not in top:
                    c.reason = "lower_qualification"
            distances = sorted(c.distance_km for c in top if c.distance_km is not None)
            if len(top) == 1:
                selected = top[0]
                selected.reason = "selected_unique_eligible"
                state = "matched"
            elif point is None or any(c.distance_km is None for c in top):
                state = "coordinate_unresolved"
                # Known partial distances cannot establish a nearest/runner-up pair.
                distances = []
            else:
                tied = [
                    c
                    for c in top
                    if math.isclose(
                        c.distance_km,
                        distances[0],
                        rel_tol=0,
                        abs_tol=1e-9,
                    )
                ]
                for c in top:
                    c.reason = "not_selected_random_tie" if c in tied else "farther"
                if len(tied) == 1:
                    selected = tied[0]
                    selected.reason = "selected_nearest"
                else:
                    # Sorted keys fix the lottery population, never the winning ID.
                    # Separate streams keep other societies and iteration order out of this draw.
                    lottery = sorted(tied, key=lambda c: c.language_object_key)
                    draw_seed = hashlib.sha256(
                        json.dumps(
                            {
                                "rule": MATCHING_RULE,
                                "seed": tie_break_seed,
                                "language_source": population.language_source,
                                "society_object_key": society.object_key,
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).hexdigest()
                    selected_index = random.Random(int(draw_seed, 16)).randrange(len(lottery))
                    selected = lottery[selected_index]
                    selected.reason = "selected_random_tie"
                    tie_break = SimpleNamespace(
                        candidate_language_keys=tuple(c.language_object_key for c in lottery),
                        draw_seed=draw_seed,
                        selected_index=selected_index,
                    )
                state = "matched"
        if selected:
            selected.selected = True
        matches.append(
            SimpleNamespace(
                society_object_key=society.object_key,
                language_object_key=selected.language_object_key if selected else None,
                state=state,
                society_point_state=point_state,
                nearest_distance_km=distances[0] if distances else None,
                second_distance_km=distances[1] if len(distances) > 1 else None,
                distance_gap_km=distances[1] - distances[0] if len(distances) > 1 else None,
                random_tie_break=tie_break,
                candidates=tuple(candidates),
            )
        )
    return [_plain(match) for match in matches]


def match_languages(population: MatchingPopulation, *, tie_break_seed: int = 0) -> LanguageMatching:
    """Validate frozen inputs and adapt them to independent candidate selection."""
    validate_population(population)
    payload = population.model_dump(mode="json")
    for collection in ("languages", "societies"):
        for obj in payload[collection]:
            obj["point"], obj["point_state"] = valid_area_point(obj["latitude"], obj["longitude"])
    result = LanguageMatching(
        version="society-language-matching-v3",
        population_id=population.id,
        tie_break_seed=tie_break_seed,
        societies=select_candidates(payload, tie_break_seed=tie_break_seed),
    )
    result.id = content_id(result)
    return result
