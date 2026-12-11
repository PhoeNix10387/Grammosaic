"""Named membership of the preparation and model denominators."""

from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from typing import Literal

from pydantic import Field, model_validator

from grammosaic.data.measurements.models import SourceLocation
from grammosaic.data.samples.frozen_review import pointer_part
from grammosaic.data.samples.frozen_review_types import FrozenLocation, ReviewModel

Stage = Literal["wide_rows", "candidates", "included"]
Unit = Literal["wide_record", "language", "language_society_pair"]
MEMBERSHIP_FILE = "sample-membership.sqlite"


class Exclusion(ReviewModel):
    reason: str
    variable_id: str | None = None


class CellOrigin(ReviewModel):
    wide_cell: FrozenLocation
    source_record: SourceLocation | None = None
    derived_observation: FrozenLocation | None = None


class Member(ReviewModel):
    language_object_key: str
    society_object_key: str | None = None
    original_language_id: str
    original_society_id: str | None = None
    language_name: str | None = None
    society_name: str | None = None
    family_root: str | None = None
    society_area: str | None = None
    wide_record_ids: list[str]
    correspondence_ids: list[str]
    origin_rows: list[FrozenLocation]
    cell_origins: dict[str, list[CellOrigin]]
    exclusions: list[Exclusion]
    weight: float | None = None


class StageSummary(ReviewModel):
    stage: Stage
    unit: Unit
    count: int = Field(ge=0)
    language_count: int = Field(ge=0)
    society_count: int = Field(ge=0)
    total_weight: float | None = None
    exclusion_counts: dict[str, int]


class SampleFormationSummary(ReviewModel):
    version: Literal["model-sample-formation-v1"] = "model-sample-formation-v1"
    source_preparation_id: str
    stages: list[StageSummary]

    @model_validator(mode="after")
    def complete_stages(self):
        if [stage.stage for stage in self.stages] != ["wide_rows", "candidates", "included"]:
            raise ValueError("Sample formation requires every ordered model stage")
        return self


class SampleMembershipPage(ReviewModel):
    input_id: str
    source_preparation_id: str
    denominator: StageSummary
    offset: int
    limit: int
    next_offset: int | None = None
    rows: list[Member]


def build_membership(reader, selected, dispositions, contributions, *, needs_social):
    """Project exactly the rows scanned and kept by model preparation."""
    products = reader.source.derived_products
    definitions = {v.description.id: v.description for v in reader.source.variables}
    derived_indexes = {
        vid: {(o.object_id, o.ordinal): i for i, o in enumerate(products[vid].observations)}
        for vid in selected
        if vid in products
    }

    def member(index, row, *, exclusions, weight=None, society=True):
        origins = {}
        for vid in selected:
            ordinal = row.get(vid + "__observation_ordinal")
            bindings = definitions[vid].bindings
            source, derived = None, None
            if vid in derived_indexes and vid + "__observation_ordinal" in row:
                object_field = (
                    "language_id" if definitions[vid].object_kind == "language" else "society_id"
                )
                native = row[object_field]
                derived_index = derived_indexes[vid].get((native, ordinal))
                if derived_index is not None:
                    derived = reader.location(
                        f"/derived_products/{pointer_part(vid)}/observations/{derived_index}"
                    )
            elif (
                vid not in products and type(ordinal) is int and ordinal > 0 and len(bindings) == 1
            ):
                binding = bindings[0]
                source = SourceLocation(
                    source=binding.source,
                    table=binding.table,
                    ordinal=ordinal,
                    path=binding.value_path,
                )
            origins[vid] = [
                CellOrigin(
                    wide_cell=reader.location(f"/rows/{index}/{pointer_part(vid)}"),
                    source_record=source,
                    derived_observation=derived,
                )
            ]
        return Member(
            language_object_key=row["language_object_key"],
            society_object_key=row["society_object_key"] if society else None,
            original_language_id=row["language_id"],
            original_society_id=row["society_id"] if society else None,
            language_name=row["language_name"],
            society_name=row["society_name"] if society else None,
            family_root=row["family_root"],
            society_area=row["society_area"] if society else None,
            wide_record_ids=[row["record_id"]],
            correspondence_ids=row.get("correspondence_ids", []) if society else [],
            origin_rows=[reader.location(f"/rows/{index}")],
            cell_origins=origins,
            exclusions=exclusions,
            weight=weight,
        )

    wide_rows, by_record, candidates = [], {}, {}
    weights = {
        (r["language_object_key"], r["society_object_key"]): r["weight"]
        for r in contributions
    }
    for index, (row, reasons) in enumerate(zip(reader.source.rows, dispositions, strict=True)):
        identity = (row["language_object_key"], row["society_object_key"] if needs_social else None)
        wide_reasons = reasons or (("duplicate_expansion",) if identity in candidates else ())
        exclusions = [Exclusion(reason=reason) for reason in wide_reasons]
        if "collapsed_to_language" not in reasons:
            for vid in selected:
                status = row.get(vid + "__status", "usable")
                if status == "usable" and row[vid] is None:
                    status = "null_value"
                elif status == "usable" and row[vid] == "":
                    status = "empty_value"
                if status != "usable":
                    exclusions.append(Exclusion(reason=status, variable_id=vid))
        raw = member(index, row, exclusions=exclusions)
        wide_rows.append(raw)
        by_record[row["record_id"]] = raw
        if reasons:
            continue
        if identity in candidates:
            kept = candidates[identity]
            kept.wide_record_ids.extend(raw.wide_record_ids)
            kept.origin_rows.extend(raw.origin_rows)
            kept.correspondence_ids = list(
                dict.fromkeys(kept.correspondence_ids + raw.correspondence_ids)
            )
            for vid in selected:
                kept.cell_origins[vid].extend(raw.cell_origins[vid])
        else:
            candidates[identity] = member(
                index,
                row,
                exclusions=exclusions,
                weight=weights.get(identity),
                society=needs_social,
            )

    included = []
    for contribution in contributions:
        identity = (contribution["language_object_key"], contribution["society_object_key"])
        exact = [by_record[record_id] for record_id in contribution["wide_record_ids"]]
        included.append(
            candidates[identity].model_copy(
                update={
                    "wide_record_ids": contribution["wide_record_ids"],
                    "correspondence_ids": list(dict.fromkeys(contribution["correspondence_ids"])),
                    "origin_rows": [
                        location for record in exact for location in record.origin_rows
                    ],
                    "cell_origins": {
                        vid: [origin for record in exact for origin in record.cell_origins[vid]]
                        for vid in selected
                    },
                },
            )
        )
    stages = dict(wide_rows=wide_rows, candidates=list(candidates.values()), included=included)
    unit = "language_society_pair" if needs_social else "language"
    summary = SampleFormationSummary(
        source_preparation_id=reader.source.id,
        stages=[
            StageSummary(
                stage=stage,
                unit="wide_record" if stage == "wide_rows" else unit,
                count=len(members),
                language_count=len({r.language_object_key for r in members}),
                society_count=len({r.society_object_key for r in members if r.society_object_key}),
                total_weight=sum(r.weight for r in members) if stage == "included" else None,
                exclusion_counts=dict(
                    Counter(
                        f"{e.variable_id}:{e.reason}" if e.variable_id else e.reason
                        for r in members
                        for e in r.exclusions
                    )
                ),
            )
            for stage, members in stages.items()
        ],
    )
    return summary, stages


def write_membership(path, stages):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            """CREATE TABLE member (
                stage TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (stage, position)
            ) WITHOUT ROWID"""
        )
        db.executemany(
            "INSERT INTO member VALUES (?, ?, ?)",
            (
                (stage, i, row.model_dump_json())
                for stage, members in stages.items()
                for i, row in enumerate(members)
            ),
        )


def read_membership_page(path, *, input_id, summary, stage, offset, limit):
    denominator = next(item for item in summary.stages if item.stage == stage)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = [
                Member.model_validate_json(payload)
                for (payload,) in db.execute(
                    "SELECT payload FROM member WHERE stage = ? AND position >= ? AND position < ? "
                    "ORDER BY position",
                    (stage, offset, offset + limit),
                )
            ]
    except sqlite3.DatabaseError as error:
        raise ValueError("Frozen sample membership cannot be read") from error
    if len(rows) != min(limit, max(0, denominator.count - offset)):
        raise ValueError("Frozen sample formation differs from its denominator")
    return SampleMembershipPage(
        input_id=input_id,
        source_preparation_id=summary.source_preparation_id,
        denominator=denominator,
        offset=offset,
        limit=limit,
        next_offset=offset + limit if offset + limit < denominator.count else None,
        rows=rows,
    )
