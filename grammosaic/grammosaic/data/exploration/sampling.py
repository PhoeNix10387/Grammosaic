"""Inspect original-record sample membership using installed fixed correspondences.

This read leaves observations intact. Members require one uniquely usable original
for every requested variable. It performs no descriptive statistics or new matching.
"""

from collections import Counter, defaultdict
from math import fsum
from pathlib import Path
from types import SimpleNamespace

from grammosaic.data.exploration.types import SampleMatchingBinding
from grammosaic.data.samples.domain import original_language_groups
from grammosaic.data.samples.preparation import _identity, _key
from grammosaic.data.samples.preparation_selection import installed_collections
from grammosaic.data.samples.readable_utils import object_key
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.errors import InvalidInputError, SocietyCollectionRequiredError

UNRESOLVED_REASONS = {
    "multiple_observations",
    "multiple_original_observations",
    "ambiguous_language_identity",
    "uncertain",
    "undetermined",
    "unknown",
}


def object_source(variable, observations):
    """Object correspondence follows canonical member identities, not value-file origin."""
    declared = getattr(variable, "object_source", None)
    if declared is not None:
        return declared
    source = variable.object_binding.source.source
    if source != "uploaded":
        return source
    domains = {
        row.object_key.partition(":")[0]
        for row in observations
        if row.column_id == variable.column_id
    }
    if len(domains) == 1:
        return next(iter(domains))
    return source


def reason(rows):
    if len(rows) != 1:
        return "multiple_observations"
    if getattr(rows[0], "outside_measurement_scope", False):
        return "outside_saved_measurement_scope"
    if not rows[0].unit_usable:
        return rows[0].status
    return "usable" if rows[0].selection_eligible else "outside_category_selection"


def sample_variables(query):
    required = (
        query.sample_column_ids or query.sample_variables or query.column_ids or query.variables
    )
    if not set(query.column_ids or query.variables) <= set(required):
        raise InvalidInputError("sample_variables must include all displayed variables")
    return required


def has_source_record(row):
    """An original with a physical ordinal still exists if its published ID is absent."""
    return row.observation_id is not None or row.ordinal is not None


def coverage_stages(population, sample=None):
    """Summarize independent columns; a joint count requires an evaluated counterpart."""
    observed = defaultdict(set)
    repeated = defaultdict(set)
    usable = defaultdict(set)
    keyed = defaultdict(set)
    codes = defaultdict(set)
    for row in population.observations:
        col = row.column_id
        if has_source_record(row):
            observed[col].add(row.object_key)
            if row.unit_observation_count > 1:
                repeated[col].add(row.object_key)
        if not (row.selection_eligible and row.unit_usable):
            continue
        usable[col].add(row.object_key)
        if row.glottocode:
            keyed[col].add(row.object_key)
            codes[col].add(row.glottocode)
    joint = None
    if sample is not None and len(sample["sample_column_ids"]) > 1:
        columns = sample["sample_column_ids"]
        units = {v.column_id: v.unit for v in population.variables}
        joint = {
            "column_ids": columns,
            "unit": "language_society_pair" if sample["matching"] else sample["candidate_unit"],
            "column_names": {
                v.column_id: v.column_name
                or (v.measurement.name if v.measurement else v.variable_id)
                for v in population.variables
                if v.column_id in columns
            },
            "language_columns": [
                col for col in columns if units[col] == "original_language_record"
            ],
            "society_columns": [col for col in columns if units[col] == "original_society_record"],
            "matching": sample.get("matching"),
            "common_units": sample["counts"]["common_units"],
            "languages": sample["counts"]["language_count"],
            "societies": sample["counts"]["society_count"],
        }
    return {
        "columns": [
            {
                "column_id": v.column_id,
                "unit": v.unit,
                "source_observed_objects": len(observed[v.column_id]),
                "multiple_observation_objects": len(repeated[v.column_id]),
                "usable_objects": len(usable[v.column_id]),
                "usable_objects_with_glottocode": len(keyed[v.column_id]),
                "distinct_usable_glottocodes": len(codes[v.column_id]),
            }
            for v in population.variables
        ],
        "matched_sample": joint,
    }


def select_population_sample(assets, population, observations, required):
    """Apply the original query's matching settings to a complete population."""
    return select_sample(
        population.variables,
        observations,
        required,
        assets,
        society_collection_id=population.query.society_collection_id,
        matching_language_source=population.query.matching_language_source,
    )


def _joint_society_collection(cards, observations, assets, language_source, requested=None):
    """Resolve population from authoritative society identities, never measurement origin."""
    if hasattr(assets, "connections"):
        profiles = assets.connections.profiles(language_source)
        available = {row["collection_id"] for row in profiles}
        if requested is not None and requested not in available:
            raise InvalidInputError("Unknown society collection in installed D-PLACE societies")
        variables = {card.column_id for card in cards}
        keys = {o.object_key for o in observations if o.column_id in variables}
        objects = assets.connections.objects(keys) if keys else []
        collections = {row["collection_id"] for row in objects}
        collections.update(card.collection_id for card in cards if card.collection_id is not None)
        if requested is not None:
            if collections - {requested}:
                raise InvalidInputError(
                    "Sample observations fall outside the requested society collection"
                )
            return requested
        if len(collections) == 1 and collections <= available:
            return next(iter(collections))
        options = [
            dict(id=row["collection_id"], name=row["collection_id"])
            for row in profiles
            if row["collection_id"] in collections
        ]
        if options:
            raise SocietyCollectionRequiredError(options)
        raise InvalidInputError("这些材料没有可用于联合探索的已安装社会集合。")
    assets.check()
    source = SourceDatabase(Path(assets.manifest["data_root"]) / "databases/prepared/dplace")
    assets.dependency_digest(source.path)
    identity = _identity(assets.metadata("reports")["dplace"])
    objects = {}
    for table in dict.fromkeys(card.object_binding.object_table for card in cards):
        key_fields = {
            card.object_binding.object_key_fields[0]
            for card in cards
            if card.object_binding.object_table == table
        }
        if len(key_fields) != 1:
            raise ValueError("Selected variables disagree about the original object identity")
        key_field = next(iter(key_fields))
        for row in source.records(table):
            if row.get("type") != "society":
                continue
            native_id = _key(row.get(key_field))
            original_key = object_key("dplace", identity, table, native_id)
            if original_key is None or original_key in objects:
                raise ValueError("Missing or repeated original society identity")
            objects[original_key] = _key(row.get("Contribution_ID"))
    native_collections = set(objects.values()) - {None}
    if requested is not None and requested not in native_collections:
        raise InvalidInputError("Unknown society collection in installed D-PLACE societies")
    declared = {card.collection_id for card in cards} - {None}
    collections = set(declared) if requested is None else set()
    variables = {card.column_id for card in cards}
    for observation in observations:
        if observation.column_id not in variables:
            continue
        if observation.object_key not in objects:
            raise ValueError("Observation refers to an absent original society")
        collections.add(objects[observation.object_key])
    assets.check()
    if requested is not None:
        if collections - {requested}:
            raise InvalidInputError(
                "Sample observations fall outside the requested society collection"
            )
        return requested
    if len(collections) != 1 or None in collections:
        options = [
            item
            for item in installed_collections(assets, language_source)
            if item["id"] in collections and (not declared or declared == {item["id"]})
        ]
        if options:
            raise SocietyCollectionRequiredError(options)
        raise InvalidInputError("这些材料没有可用于联合探索的已安装社会集合。")
    return next(iter(collections))


def select_sample(
    cards,
    observations,
    variables,
    assets,
    *,
    society_collection_id=None,
    matching_language_source=None,
):
    """Return JSON-ready candidates, complete members, reasons and counting weights.

    Use complete source populations, rather than a paginated observation view.
    Same-source identities stay original object keys; cross-language-source
    alignment requires unambiguous published Glottocodes. Mixed-domain samples use
    only installed fixed correspondences and split each language's weight among
    its complete society contributions. Uncertain candidates remain visible.
    """
    by_id = {c.column_id: c for c in cards}
    scope_keys = {
        key: set(card.scope_object_keys) if card.scope_object_keys is not None else None
        for key, card in by_id.items()
    }
    required = list(variables)
    if not required or len(required) != len(set(required)) or not set(required) <= by_id.keys():
        raise InvalidInputError("Sample variables must be nonempty, unique, known identifiers")
    rows = {v: defaultdict(list) for v in by_id}
    for observation in observations:
        rows[observation.column_id][observation.object_key].append(observation)
    sources_by_column = {
        v: object_source(by_id[v], (row for rs in rows[v].values() for row in rs)) for v in required
    }
    languages = [v for v in required if by_id[v].unit == "original_language_record"]
    societies = [v for v in required if by_id[v].unit == "original_society_record"]
    if matching_language_source is not None and not (languages and societies):
        raise InvalidInputError("A matching language source requires a language–society sample")
    basis = (
        "language_equal_paired"
        if languages and societies
        else "language_equal"
        if languages
        else "society_equal"
    )
    candidates = []
    qualifications = {}
    fixed_matches = {}
    binding = None

    # Within a source, use original object keys. Across language sources only an
    # unambiguous published Glottocode can establish one unique source record each.
    def aligned(variables):
        if len({sources_by_column[v] for v in variables}) > 1:
            groups = original_language_groups(
                {
                    v: (
                        (key, original.glottocode)
                        for key, originals in rows[v].items()
                        for original in originals
                    )
                    for v in variables
                }
            )
            return {
                code if code is not None else "unmapped:" + unmapped: {
                    v: [(key, rows[v][key]) for key in keys] for v, keys in group.items()
                }
                for (code, unmapped), group in groups.items()
            }
        groups = defaultdict(dict)
        for v in variables:
            for key, originals in rows[v].items():
                groups[key][v] = [(key, originals)]
        return groups

    lang_groups, society_groups = aligned(languages), aligned(societies)
    language_sources = {sources_by_column[v] for v in languages}

    def ambiguous_sources(group):
        if len(language_sources) < 2:
            return set()
        keys_by_source = defaultdict(set)
        for v in languages:
            keys_by_source[sources_by_column[v]].update(key for key, _ in group.get(v, []))
        return {source for source, keys in keys_by_source.items() if len(keys) > 1}

    def unwrap(group, variables, ambiguous, language_anchor):
        values, reasons, keys, ids = {}, {}, {}, {}
        for v in variables:
            matches = group.get(v, [])
            if matches and sources_by_column[v] in ambiguous and v in languages:
                reasons[v] = "ambiguous_language_identity"
                continue
            if len(matches) != 1:
                scope = scope_keys[v]
                domain_keys = {
                    key
                    for other, entries in group.items()
                    if by_id[other].unit == by_id[v].unit
                    and sources_by_column[other] == sources_by_column[v]
                    for key, _ in entries
                }
                if language_anchor is not None and v in matching_columns:
                    domain_keys.add(language_anchor)
                reasons[v] = (
                    "ambiguous_language_identity"
                    if matches
                    else "outside_material_scope"
                    if scope is not None and domain_keys and not domain_keys.intersection(scope)
                    else "missing_glottocode"
                    if v in languages
                    and len(language_sources) > 1
                    and not domain_keys
                    and any(
                        not row.glottocode
                        for other in languages
                        for _, matches in group.get(other, [])
                        for row in matches
                    )
                    else "no_observation"
                )
                continue
            key, originals = matches[0]
            why = reason(originals)
            if why != "usable":
                reasons[v] = why
            else:
                values[v] = originals[0].value
                keys[v] = key
                ids[v] = originals[0].observation_id
        return values, reasons, keys, ids

    matching_columns = []
    if languages and societies:
        language_source = matching_language_source or next(
            (source for source in ("grambank", "wals") if source in language_sources), None
        )
        if language_source is None:
            raise InvalidInputError(
                "The selected language measurements need an explicit common object source "
                "for the installed language-society correspondence."
            )
        matching_columns = [v for v in languages if sources_by_column[v] == language_source]
        if not matching_columns:
            raise InvalidInputError(
                "Matching language source must have a selected language variable"
            )
        collection = _joint_society_collection(
            [by_id[v] for v in societies],
            observations,
            assets,
            language_source,
            society_collection_id,
        )
        if hasattr(assets, "connections"):
            saved = assets.connections.decisions(language_source, collection)
            qualifications = {
                row["society_object_id"]: row.get("qualification") for row in saved["matches"]
            }
            profile_id = saved["profile"]["profile_id"]
            fixed_matches = {
                row["society_object_id"]: {
                    "state": row["state"],
                    "selected_candidate_id": row.get("selected_candidate_id"),
                    "qualification": row.get("qualification"),
                }
                for row in saved["matches"]
            }
            population = SimpleNamespace(id=profile_id)
            matching = SimpleNamespace(
                id=profile_id,
                societies=[
                    SimpleNamespace(
                        society_object_key=row["society_object_id"],
                        language_object_key=row["language_object_id"],
                        state=row["state"],
                    )
                    for row in saved["matches"]
                ],
            )
        else:
            population, matching = assets.matching_profile(language_source, collection)
            for match in matching.societies:
                selected = next(
                    (candidate for candidate in match.candidates if candidate.selected), None
                )
                fixed_matches[match.society_object_key] = {
                    "state": match.state,
                    "correspondence_id": selected.correspondence_id if selected else None,
                    "qualification": selected.qualification if selected else None,
                }
        binding = SampleMatchingBinding(
            language_source=language_source,
            society_collection_id=collection,
            population_id=population.id,
            matching_id=matching.id,
            selection="explicit" if matching_language_source is not None else "default",
        )
        assignments = {m.society_object_key: m for m in matching.societies}
        assigned_languages = {
            m.language_object_key for m in matching.societies if m.language_object_key is not None
        }
        matching_keys = {
            identity: {key for v in matching_columns for key, _ in group.get(v, [])}
            for identity, group in lang_groups.items()
        }
        language_lookup = {}
        for identity, group in lang_groups.items():
            for key in matching_keys[identity]:
                language_lookup[key] = (identity, group)
        linked_languages = set()
        for society_key, group in society_groups.items():
            assignment = assignments.get(society_key)
            if assignment is None:
                raise InvalidInputError("Society has no decision in the installed matching")
            language_key = assignment.language_object_key
            identity, language_group = language_lookup.get(language_key, (None, {}))
            link_reason = None
            if language_key is None:
                link_reason = assignment.state
            elif not language_group:
                link_reason = "fixed_language_outside_scope"
            candidates.append((language_key, society_key, {**language_group, **group}, link_reason))
            if identity is not None:
                linked_languages.add(identity)
        for identity, group in lang_groups.items():
            if identity not in linked_languages:
                source_keys = matching_keys[identity]
                link_reason = (
                    "matching_language_record_unavailable"
                    if not source_keys
                    else "fixed_society_outside_scope"
                    if assigned_languages.intersection(source_keys)
                    else "no_fixed_pair"
                )
                language_key = next(iter(source_keys)) if len(source_keys) == 1 else identity
                candidates.append((language_key, None, group, link_reason))
    else:
        for identity, group in (lang_groups if languages else society_groups).items():
            candidates.append(
                (identity if languages else None, identity if societies else None, group, None)
            )
    patterns = Counter()
    points = []
    sample_sites = []
    inspected = []
    for language_key, society_key, group, link_reason in sorted(
        candidates, key=lambda row: (row[0] or "", row[1] or "")
    ):
        ambiguous = ambiguous_sources(group)
        anchor = language_key if binding is not None and society_key is not None else None
        values, reasons, keys, ids = unwrap(group, required, ambiguous, anchor)
        if binding is not None:
            actual_correspondence = link_reason is None
        else:
            actual_correspondence = not ambiguous and (
                {sources_by_column[v] for v in group} == language_sources if languages else True
            )
        if link_reason is not None:
            reasons["__link__"] = link_reason
        originals = sorted(
            (
                original
                for matches in group.values()
                for _, records in matches
                for original in records
            ),
            key=lambda row: (
                row.object_key,
                row.column_id,
                getattr(row, "ordinal", None) or 0,
                row.observation_id or "",
            ),
        )
        # Match the position's actual domain: a missing society coordinate never
        # falls back to the language location for an existing fixed connection.
        located = [
            original
            for original in originals
            if original.unit
            == (
                "original_society_record" if society_key is not None else "original_language_record"
            )
        ]
        language_original = next(
            (
                o
                for o in originals
                if o.unit == "original_language_record"
                and (binding is None or o.object_key == language_key)
            ),
            None,
        )
        original = (
            language_original
            if binding is not None and society_key is None
            else located[0]
            if located
            else None
        )
        location_name = (
            (original.name or original.object_id) if original else str(language_key or society_key)
        )
        if language_original and society_key is not None:
            location_name = (
                f"{language_original.name or language_original.object_id} → {location_name}"
            )
        common_usable = (
            True if not reasons else None if set(reasons.values()) <= UNRESOLVED_REASONS else False
        )
        sample_sites.append(
            dict(
                language_key=language_key,
                society_key=society_key,
                object_keys=sorted({o.object_key for o in originals}),
                reasons=reasons,
                common_usable=common_usable,
                complete_societies=None,
                weight=1.0 if not reasons else None,
                longitude=original.longitude if original else None,
                latitude=original.latitude if original else None,
                name=location_name,
            )
        )
        inspected.append(
            dict(
                site_index=len(sample_sites) - 1,
                actual_correspondence=actual_correspondence,
                fixed_match=fixed_matches.get(society_key),
                values=values,
                object_keys=keys,
                observation_ids=ids,
                reasons=reasons,
                availability={
                    v: dict(usable=v not in reasons, reason=reasons.get(v, "usable"))
                    for v in required
                },
                variable_members={
                    v: [
                        dict(object_key=key, observation_ids=[o.observation_id for o in originals])
                        for key, originals in group.get(v, [])
                    ]
                    for v in required
                },
            )
        )
        if reasons:
            patterns[tuple(sorted(reasons.items()))] += 1
        else:
            points.append(
                dict(
                    language_key=language_key,
                    society_key=society_key,
                    object_keys=keys,
                    observation_ids=ids,
                    values=values,
                    weight=1.0,
                )
            )
    counts = Counter(p["language_key"] for p in points)
    if basis == "language_equal_paired":
        for point in points:
            point["weight"] = 1 / counts[point["language_key"]]
        unknown_languages = {
            site["language_key"]
            for site in sample_sites
            if site["society_key"] is not None and site["common_usable"] is None
        }
        for site in sample_sites:
            language = site["language_key"]
            site["complete_societies"] = None if language in unknown_languages else counts[language]
            if site["common_usable"] is True:
                site["weight"] = 1 / counts[language]
    total_weight = fsum(p["weight"] for p in points)
    unit = (
        "fixed_link_or_unlinked_original"
        if languages and societies
        else "original_language"
        if languages
        else "original_society"
    )
    return dict(
        sample_variables=[by_id[v].variable_id for v in required],
        sample_column_ids=required,
        basis=basis,
        matching=binding.model_dump(mode="json") if binding is not None else None,
        candidate_unit=unit,
        missing_pattern_unit=unit,
        candidates=[
            {**sample_sites[c["site_index"]], **{k: v for k, v in c.items() if k != "site_index"}}
            for c in inspected
        ],
        members=points,
        **(
            {
                "pair_qualifications": {
                    p["society_key"]: qualifications[p["society_key"]] for p in points
                }
            }
            if qualifications
            else {}
        ),
        sample_sites=sample_sites,
        common_member_keys=sorted({key for p in points for key in p["object_keys"].values()}),
        counts=dict(
            candidate_units=len(candidates),
            common_units=len(points),
            language_count=len(
                {p["language_key"] for p in points if p["language_key"] is not None}
            ),
            society_count=len({p["society_key"] for p in points if p["society_key"] is not None}),
            contribution_count=len(points),
            total_weight=total_weight,
        ),
        missing_patterns=[dict(reasons=dict(k), units=n) for k, n in sorted(patterns.items())],
    )
