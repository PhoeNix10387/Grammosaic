"""Build the immutable membership audit from the same candidates as the common sample."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from math import fsum

from research_data.observation_context import observation_context

from grammosaic.data.exploration.observation_evidence import (
    direct_input_evidence,
    exclusion_details,
    observation_evidence,
)
from grammosaic.data.exploration.sampling import has_source_record, reason
from grammosaic.data.observation_units import LANGUAGE, SOCIETY

FORMATION_VERSION = "sample-formation-v5"


def member_order(row):
    """The member position used by the table, code input and observation lookup."""
    return row["language_key"] or "", row["society_key"] or ""


def pair_coverage(sample):
    """Count the same candidate records that form the immutable correspondence stage."""
    if sample["basis"] != "language_equal_paired":
        return None
    counts = Counter()
    languages = set()
    for row in sample["candidates"]:
        if row["actual_correspondence"]:
            counts["pairs"] += 1
            languages.add(row["language_key"])
        elif row["society_key"] is not None:
            # A society's assigned language may be outside the selected materials.
            counts["unpaired_societies"] += 1
        else:
            counts["unpaired_languages"] += 1
    return dict(
        pairs=counts["pairs"],
        paired_languages=len(languages),
        unpaired_languages=counts["unpaired_languages"],
        unpaired_societies=counts["unpaired_societies"],
    )


def _id(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def source_record_id(column_id, object_key, ordinal, observation_id):
    return _id("record", column_id, object_key, ordinal, observation_id)


def _row_reasons(rows):
    return {why for why, _ in exclusion_details(rows, reason(rows))}


def _exclusions(causes):
    return [
        {"column_id": column, "reason": why}
        for column, why in sorted(set(causes), key=lambda item: (item[0] or "", item[1]))
    ]


def _endpoint(row):
    return dict(
        language_key=row.object_key if row.unit == LANGUAGE else None,
        society_key=row.object_key if row.unit == SOCIETY else None,
        label=row.name or row.object_id,
        glottocode=row.glottocode,
        family_root=row.family_root,
        family_name=row.family_name,
        source_groups=row.source_groups,
        latitude=row.latitude,
        longitude=row.longitude,
        society_area=row.society_area,
        object_key=row.object_key,
    )


def _observation_metadata(row):
    """Use only the fields explicitly associated with the observation."""
    raw = row.raw_record
    if row.source == "uploaded" and raw and raw.get("scope_columns"):
        record = raw["record"]
        return {
            "reported_scope": {
                role: {"column": column, "value": record[column]}
                for role, column in raw["scope_columns"].items()
            }
        }
    return getattr(row, "source_context", {}) or observation_context(row.source, raw)


def _reading(row):
    """Keep the interpretation in force when the value was read, including partial knowledge."""
    return row.model_dump(
        mode="json",
        exclude_none=True,
        include={
            "physical_state", "semantic", "support", "semantic_reason",
            "known_information", "unresolved_information",
        },
    )


def _record(card, row):
    evidence = observation_evidence(card, row)
    direct = []
    if evidence.record_kind == "derived":
        roles = defaultdict(list)
        for use in (row.raw_record or {}).get("origins", []):
            for role, field in (("anchor", "anchor_indices"), ("calculation", "record_indices")):
                for index in use.get(field, []):
                    roles[use["variable_id"], index].append(role)
        positions = Counter()
        for item in direct_input_evidence(card, row):
            original = item.observation
            key = (original.variable_id, positions[original.variable_id])
            positions[original.variable_id] += 1
            direct.append(
                dict(
                    measurement_id=original.variable_id,
                    measurement_ref=item.measurement_ref.model_dump()
                    if item.measurement_ref
                    else None,
                    kind=item.record_kind,
                    **({"roles": roles[key]} if roles[key] else {}),
                    object_key=original.object_key,
                    observation_id=original.observation_id,
                    **original.model_dump(mode="json", include={"raw_code", "raw_value"}),
                    **_reading(original),
                    **_observation_metadata(original),
                    source=dict(source=original.source, version=original.source_version),
                    location=item.location.model_dump(mode="json") if item.location else None,
                    uploaded_file=item.uploaded_file,
                    execution_ref=item.execution_ref,
                )
            )
    return dict(
        id=source_record_id(card.column_id, row.object_key, row.ordinal, row.observation_id),
        kind=evidence.record_kind,
        source=dict(source=row.source, version=row.source_version),
        location=evidence.location.model_dump(mode="json") if evidence.location else None,
        uploaded_file=evidence.uploaded_file,
        execution_ref=evidence.execution_ref,
        object_key=row.object_key,
        observation_id=row.observation_id,
        status=row.status,
        **_reading(row),
        **_observation_metadata(row),
        **({"transform_reason": row.transform_reason} if row.transform_reason else {}),
        value=row.value,
        **row.model_dump(mode="json", include={"raw_code", "raw_value"}),
        selection_eligible=row.selection_eligible,
        inputs=direct,
        **(
            {"origins": row.raw_record["origins"]}
            if evidence.record_kind == "derived" and (row.raw_record or {}).get("origins")
            else {}
        ),
    )


def _applicability(rows):
    """Absence from a source does not settle whether the construction is possible."""
    if any(row.support == "conflicting" for row in rows):
        return "conflict"
    actual = {row.status for row in rows if has_source_record(row)}
    if "not_applicable" in actual:
        return "conflict" if "usable" in actual else "not_applicable"
    return "attested" if "usable" in actual else "unknown"


def _object_links(sample, columns):
    """Index positions, without copying observations or deciding a later estimator's weights."""
    links = {column: defaultdict(list) for column in columns}
    members = {column: defaultdict(list) for column in columns}
    if len(columns) > 1:
        for index, row in enumerate(sample["candidates"]):
            for column in columns:
                for endpoint in row["variable_members"][column]:
                    links[column][endpoint["object_key"]].append(index)
    for index, row in enumerate(sorted(sample["members"], key=member_order)):
        for column in columns:
            members[column][row["object_keys"][column]].append(index)
    return links, members


def _object_counts(rows):
    """All counts use the column's own roster. Repeated pairs never expand this denominator."""
    return dict(
        with_record=sum(bool(row["records"]) for row in rows),
        with_value=sum(any(r["status"] == "usable" for r in row["records"]) for row in rows),
        eligible=sum(not row["exclusions"] for row in rows),
        contributing=sum(bool(row["member_indices"]) for row in rows),
    )


def scoped_language_key(row):
    """Keep out-of-scope assignments for replay without counting them as endpoints."""
    if any(
        item.get("column_id") is None and item["reason"] == "fixed_language_outside_scope"
        for item in row.get("exclusions", ())
    ):
        return None
    return row.get("language_key")


def language_object_level(row):
    """Only a published level for this exact anchor may qualify the language key."""
    key = row.get("language_key")
    if not key:
        return None
    source = key.partition(":")[0]
    return row.get("language_object_level") or (row.get("source_groups") or {}).get(
        f"{source}.languages.level"
    )


def language_level_counts(rows):
    """Count each original key once even when it contributes to several pairs."""
    levels = {}
    for row in rows:
        if key := scoped_language_key(row):
            value = language_object_level(row)
            if value or key not in levels:
                levels[key] = value
    if not any(levels.values()):
        return {}
    return {"language_object_levels": dict(Counter(v or "unknown" for v in levels.values()))}


def _stage(stage, unit, rows, **fields):
    return dict(
        stage=stage,
        unit=unit,
        count=len(rows),
        language_count=len({scoped_language_key(r) for r in rows} - {None}),
        **language_level_counts(rows),
        society_count=len({r["society_key"] for r in rows} - {None}),
        total_weight=fsum(r["weight"] for r in rows if r["weight"] is not None)
        if stage == "joint_usable"
        else None,
        exclusion_counts=dict(
            sorted(
                Counter(
                    reason
                    for row in rows
                    for reason in {item["reason"] for item in row["exclusions"]}
                ).items()
            )
        ),
        **fields,
    )


def _classification_paths(topology):
    """Freeze real classification branches without treating each code as a unique observation."""
    nodes = {node.id: node for node in topology.nodes}
    paths = {}
    for language in topology.languages:
        if language.state != "mapped":
            continue
        node = nodes.get(language.node_id)
        branch = []
        while node:
            item = dict(id=node.glottocode, name=node.name or node.glottocode, level=node.level)
            if node.pseudo_root is not None:
                item["pseudo_root"] = node.pseudo_root
            branch.append(item)
            node = nodes.get(node.parent_id)
        paths[language.object_key] = list(reversed(branch))
    return paths


def build_sample_formation(population, sample):
    """Return the compact denominator summary and separately pageable immutable members."""
    columns = sorted(sample["sample_column_ids"])
    cards = {card.column_id: card for card in population.variables}
    indexed = {column: defaultdict(list) for column in columns}
    for row in population.observations:
        if row.column_id in indexed:
            indexed[row.column_id][row.object_key].append(row)
    paths = _classification_paths(population.topology)
    links, members = _object_links(sample, columns)
    single_positions = (
        {
            (row["language_key"] or row["society_key"]): index
            for index, row in enumerate(sample["sample_sites"])
        }
        if len(columns) == 1
        else {}
    )
    stages = []
    joint_stages = (
        ("candidate_pairs", "actual_correspondence", "joint_usable")
        if len(columns) > 1
        else ("joint_usable",)
    )
    ledger = {stage: [] for stage in ("source_records", "enumerated_population", *joint_stages)}
    material_records = defaultdict(dict)
    material_causes = defaultdict(dict)
    for column in columns:
        card = cards[column]
        source = []
        enumerated = []
        refs_by_id = {}
        for key, rows in sorted(indexed[column].items()):
            ordered = sorted(rows, key=lambda row: (row.ordinal or 0, row.observation_id or ""))
            refs = [_record(card, row) for row in ordered]
            refs_by_id.update((ref["id"], ref) for ref in refs)
            causes = material_causes[column][key] = _row_reasons(rows)
            material_records[column][key] = refs
            if any(not row.outside_measurement_scope for row in rows):
                enumerated.append(
                    dict(
                        **_endpoint(ordered[0]),
                        classification_path=paths.get(key, []),
                        **(
                            {"site_index": single_positions[key]} if key in single_positions else {}
                        ),
                        applicability=_applicability(rows),
                        member_indices=members[column].get(key, []),
                        **(
                            {"candidate_indices": links[column].get(key, [])}
                            if len(columns) > 1 else {}
                        ),
                        id=_id("object", column, key),
                        column_id=column,
                        records=[ref for ref in refs if ref["kind"] != "gap"],
                        weight=None,
                        exclusions=_exclusions((column, why) for why in causes),
                    )
                )
        input_rows = population.formation_source_rows.get(column)
        if input_rows is None:
            input_rows = [row for rows in indexed[column].values() for row in rows]
        observed_rows = sorted(
            (row for row in input_rows if has_source_record(row)),
            key=lambda row: (row.object_key, row.ordinal or 0, row.observation_id or ""),
        )
        for row in observed_rows:
            ref = refs_by_id.get(
                source_record_id(column, row.object_key, row.ordinal, row.observation_id)
            )
            if ref is None:
                ref = _record(card, row)
                causes = {"outside_material_scope", *_row_reasons([row])}
            else:
                causes = material_causes[column][row.object_key]
            source.append(
                dict(
                    **_endpoint(row),
                    column_id=column,
                    weight=None,
                    exclusions=_exclusions((column, why) for why in causes),
                    **{k: v for k, v in ref.items() if k != "object_key"},
                )
            )
        ledger["source_records"].extend(source)
        ledger["enumerated_population"].extend(enumerated)
        stages.extend(
            (
                _stage("source_records", "source_observation_record", source, column_id=column),
                _stage(
                    "enumerated_population",
                    card.unit,
                    enumerated,
                    applicability_counts=dict(
                        sorted(Counter(r["applicability"] for r in enumerated).items())
                    ),
                    column_id=column,
                    basis=card.population_basis,
                    object_counts=_object_counts(enumerated),
                ),
            )
        )
    levels = {
        entry["language_key"]: level
        for entry in ledger["enumerated_population"]
        if (level := language_object_level(entry))
    }
    for candidate in sample["candidates"]:
        if len(columns) == 1 and candidate["common_usable"] is not True:
            continue
        language, society = candidate["language_key"], candidate["society_key"]
        causes = [
            (column if column != "__link__" else None, why)
            for column, why in candidate["reasons"].items()
        ]
        materials = {}
        for column in columns:
            keys = sorted(member["object_key"] for member in candidate["variable_members"][column])
            records = []
            for key in keys:
                records.extend(material_records[column][key])
                causes.extend((column, why) for why in material_causes[column][key])
            materials[column] = dict(object_keys=keys, records=records)
        row = dict(
            id=_id("candidate", language, society),
            language_key=language,
            society_key=society,
            label=candidate["name"],
            weight=candidate["weight"],
            exclusions=_exclusions(causes),
            materials=materials,
            actual_correspondence=candidate["actual_correspondence"],
            fixed_match=candidate["fixed_match"],
            common_usable=candidate["common_usable"],
        )
        if language in levels:
            row["language_object_level"] = levels[language]
        if "candidate_pairs" in ledger:
            ledger["candidate_pairs"].append(row)
            if row["actual_correspondence"]:
                ledger["actual_correspondence"].append(row)
        if row["common_usable"] is True:
            ledger["joint_usable"].append(row)
    for stage in joint_stages:
        unit = sample["candidate_unit"]
        if sample["matching"] and stage != "candidate_pairs":
            unit = "language_society_pair"
        stages.append(_stage(stage, unit, ledger[stage]))
    return dict(
        version=FORMATION_VERSION,
        glottolog_source=population.topology.glottolog_source.model_dump(mode="json")
        if population.topology.glottolog_source
        else None,
        weighting=sample["basis"],
        stages=stages,
    ), ledger
