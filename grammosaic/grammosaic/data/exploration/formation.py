"""Build the immutable membership audit from the same candidates as the common sample."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from math import fsum

from grammosaic.data.exploration.observation_evidence import (
    direct_input_evidence,
    exclusion_details,
    in_measurement_domain,
    observation_evidence,
)
from grammosaic.data.exploration.sampling import has_source_record, reason

FORMATION_VERSION = "sample-formation-v1"
LANGUAGE = "original_language_record"
SOCIETY = "original_society_record"


def _id(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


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
        society_area=row.society_area,
        object_key=row.object_key,
    )


def _record(card, row):
    evidence = observation_evidence(card, row)
    direct = []
    if evidence.record_kind == "derived":
        for item in direct_input_evidence(card, row):
            original = item.observation
            direct.append(
                dict(
                    measurement_id=original.variable_id,
                    measurement_ref=item.measurement_ref.model_dump()
                    if item.measurement_ref
                    else None,
                    kind=item.record_kind,
                    object_key=original.object_key,
                    observation_id=original.observation_id,
                    source=dict(source=original.source, version=original.source_version),
                    location=item.location.model_dump(mode="json") if item.location else None,
                    uploaded_file=item.uploaded_file,
                    execution_ref=item.execution_ref,
                )
            )
    return dict(
        id=_id("record", card.column_id, row.object_key, row.ordinal, row.observation_id),
        kind=evidence.record_kind,
        source=dict(source=row.source, version=row.source_version),
        location=evidence.location.model_dump(mode="json") if evidence.location else None,
        uploaded_file=evidence.uploaded_file,
        execution_ref=evidence.execution_ref,
        object_key=row.object_key,
        observation_id=row.observation_id,
        status=row.status,
        **({"transform_reason": row.transform_reason} if row.transform_reason else {}),
        value=row.value,
        raw_code=row.model_dump(mode="json", include={"raw_code"})["raw_code"],
        selection_eligible=row.selection_eligible,
        inputs=direct,
    )


def _applicable(rows):
    # An unobserved original remains in the denominator. A saved measurement
    # that never covered it, or originals all explicitly inapplicable, do not.
    return any(in_measurement_domain(row) for row in rows)


def _stage(stage, unit, rows, **fields):
    return dict(
        stage=stage,
        unit=unit,
        count=len(rows),
        language_count=len({r["language_key"] for r in rows} - {None}),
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


def build_sample_formation(population, sample):
    """Return the compact denominator summary and separately pageable immutable members."""
    columns = sorted(sample["sample_column_ids"])
    cards = {card.column_id: card for card in population.variables}
    indexed = {column: defaultdict(list) for column in columns}
    for row in population.observations:
        if row.column_id in indexed:
            indexed[row.column_id][row.object_key].append(row)
    stages = []
    joint_stages = (
        ("candidate_pairs", "actual_correspondence", "joint_usable")
        if len(columns) > 1
        else ("joint_usable",)
    )
    ledger = {stage: [] for stage in ("source_records", "applicable_population", *joint_stages)}
    material_records = defaultdict(dict)
    material_causes = defaultdict(dict)
    for column in columns:
        card = cards[column]
        source = []
        applicable = []
        refs_by_id = {}
        for key, rows in sorted(indexed[column].items()):
            ordered = sorted(rows, key=lambda row: (row.ordinal or 0, row.observation_id or ""))
            refs = [_record(card, row) for row in ordered]
            refs_by_id.update((ref["id"], ref) for ref in refs)
            causes = material_causes[column][key] = _row_reasons(rows)
            material_records[column][key] = refs
            if _applicable(rows):
                applicable.append(
                    dict(
                        **_endpoint(ordered[0]),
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
                _id("record", column, row.object_key, row.ordinal, row.observation_id)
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
        ledger["applicable_population"].extend(applicable)
        stages.extend(
            (
                _stage("source_records", "source_observation_record", source, column_id=column),
                _stage(
                    "applicable_population",
                    card.unit,
                    applicable,
                    column_id=column,
                    basis=card.population_basis,
                ),
            )
        )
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
        weighting=sample["basis"],
        stages=stages,
    ), ledger
