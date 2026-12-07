"""Research-owned, immutable membership of an evaluated common sample."""

import hashlib
import json
import zlib
from collections import Counter
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from grammosaic.app.storage import CommonSampleRow
from grammosaic.data.exploration.types import DescriptiveCell, SampleMatchingBinding
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model


class CommonSampleRead(Model):
    sample_ref: str = Field(
        min_length=1,
        description="Exact common sample returned by coverage, exploration or an attachment.",
    )
    view: Literal["overview", "members", "table"] = "overview"
    column_ids: list[str] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        description="Row and column for a categorical table. Optional for a two-column sample.",
    )
    exact_only: bool = Field(
        default=False,
        description="Restrict a paired sample to its already assigned exact Glottocode matches.",
    )
    weighting: Literal["members", "equal_language"] = "members"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)


class SampleColumn(Model):
    measurement_id: str
    name: str
    kind: str
    unit: str
    source_measurement: dict[str, str] | None
    definition: dict[str, str] | None
    interpretations: list[dict[str, str]]
    adoption: dict[str, str] | None
    scope: dict[str, JsonValue] | None
    included_codes: list[JsonValue] | None


class SampleCell(DescriptiveCell):
    members: int


class SampleTable(Model):
    axes: list[str]
    row_labels: dict[str, str]
    column_labels: dict[str, str]
    cells: list[SampleCell]


class CommonSampleView(Model):
    sample_ref: str
    unit: Literal["original_language", "original_society", "language_society_pair"]
    read_assets_id: str
    selection: dict[str, JsonValue]
    matching: SampleMatchingBinding | None
    match_filter: Literal["exact_glottocode"] | None
    count: int
    language_count: int
    society_count: int
    weighting: Literal["members", "equal_language"]
    columns: dict[str, SampleColumn]
    members: list[dict[str, JsonValue]] | None = None
    offset: int | None = None
    table: SampleTable | None = None


def freeze(service, owner, study, population, sample):
    """Persist just the participating rows and the scientific basis for their inclusion."""
    columns = {}
    for v in population.variables:
        if v.column_id not in sample["sample_column_ids"]:
            continue
        columns[v.column_id] = {
            "measurement_id": v.variable_id,
            "name": v.column_name or (v.measurement.name if v.measurement else v.variable_id),
            "kind": v.distribution_kind,
            "unit": v.unit,
            "source_measurement": v.source_measurement,
            "definition": content_reference(v.measurement).model_dump() if v.measurement else None,
            "interpretations": [
                content_reference(i).model_dump()
                for i in (
                    v.adopted_interpretations or ([v.interpretation] if v.interpretation else [])
                )
            ],
            "adoption": v.adoption.model_dump(mode="json") if v.adoption else None,
            "scope": v.scope,
            "included_codes": v.included_codes,
            "categories": {
                str(c.code): (
                    c.description
                    if c.description and (not c.label or c.label.isnumeric())
                    else c.label
                )
                or str(c.code)
                for c in v.measurement.value_domain.categories
            }
            if v.measurement
            else {},
        }
    qualifications = sample.get("pair_qualifications", {})
    names = {row.object_key: row.name for row in population.observations if row.name}
    members = []
    for row in sample["members"]:
        member = {k: v for k, v in row.items() if k != "weight"}
        member.update(
            language_name=names.get(row["language_key"]), society_name=names.get(row["society_key"])
        )
        if sample["matching"]:
            member["qualification"] = qualifications.get(row["society_key"])
        members.append(member)
    members.sort(key=lambda row: (row["language_key"] or "", row["society_key"] or ""))
    body = {
        "read_assets_id": population.read_assets_id,
        "columns": columns,
        "selection": population.query.model_dump(
            include={
                "society_collection_id",
                "matching_language_source",
                "society_areas",
                "excluded_society_areas",
                "excluded_family_roots",
                "family_roots",
                "glottocodes",
            },
            exclude_none=True,
        ),
        "matching": sample["matching"],
        "unit": {
            "language_equal": "original_language",
            "society_equal": "original_society",
            "language_equal_paired": "language_society_pair",
        }[sample["basis"]],
    }

    def canonical(value):
        return json.dumps(
            value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode()

    rows = canonical(members)
    digest = hashlib.sha256(canonical(body) + b"\n")
    digest.update(rows)
    ref = "sample:" + digest.hexdigest()
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        if (
            session.scalar(
                select(CommonSampleRow.ref).where(
                    CommonSampleRow.research_id == study, CommonSampleRow.ref == ref
                )
            )
            is None
        ):
            counts = {"all": member_counts(members)}
            if body["matching"] and all(row.get("qualification") is not None for row in members):
                counts["exact_glottocode"] = member_counts(
                    [row for row in members if row["qualification"] == "exact_glottocode"]
                )
            session.execute(
                insert(CommonSampleRow)
                .values(
                    research_id=study,
                    ref=ref,
                    basis={**body, "counts": counts},
                    members=zlib.compress(rows),
                )
                .on_conflict_do_nothing()
            )
            session.commit()
    return ref


def member_counts(rows):
    return {
        "count": len(rows),
        "language_count": len({r["language_key"] for r in rows if r["language_key"] is not None}),
        "society_count": len({r["society_key"] for r in rows if r["society_key"] is not None}),
    }


def materialize(
    service,
    owner,
    study,
    sample_ref,
    *,
    exact_only=False,
    weighting="members",
    include_members=True,
):
    root, sep, restriction = sample_ref.partition("/")
    if sep and restriction != "exact_glottocode":
        raise InvalidInputError("Unknown common-sample selection")
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        fields = [CommonSampleRow.basis]
        if include_members:
            fields.append(CommonSampleRow.members)
        saved = session.execute(
            select(*fields).where(CommonSampleRow.research_id == study, CommonSampleRow.ref == root)
        ).one_or_none()
    if saved is None:
        raise NotFoundError("共同样本不属于当前研究或已不存在。")
    body = saved.basis
    counts = body.pop("counts")
    exact = exact_only or bool(sep)
    if exact and "exact_glottocode" not in counts:
        raise InvalidInputError(
            "This sample does not identify the qualification of its fixed pairs."
        )
    if weighting == "equal_language" and body["unit"] == "original_society":
        raise InvalidInputError("Language weights require identified language members.")
    value = {
        **body,
        **counts["exact_glottocode" if exact else "all"],
        "sample_ref": root + ("/exact_glottocode" if exact else ""),
        "match_filter": "exact_glottocode" if exact else None,
        "weighting": weighting,
    }
    if include_members:
        members = json.loads(zlib.decompress(saved.members))
        if exact:
            members = [r for r in members if r["qualification"] == "exact_glottocode"]
        languages = (
            Counter(r["language_key"] for r in members) if weighting == "equal_language" else {}
        )
        for row in members:
            row["weight"] = 1 / languages[row["language_key"]] if languages else 1
        value["members"] = members
    return value


def read_sample(service, owner, study, query):
    value = materialize(
        service,
        owner,
        study,
        query.sample_ref,
        exact_only=query.exact_only,
        weighting=query.weighting,
        include_members=query.view != "overview",
    )
    members = value.pop("members", [])
    columns = value.pop("columns")
    value["columns"] = {
        key: {k: v for k, v in column.items() if k != "categories"}
        for key, column in columns.items()
    }
    if query.view == "members":
        value.update(
            members=members[query.offset : query.offset + query.limit], offset=query.offset
        )
    elif query.view == "table":
        axes = query.column_ids or list(columns)
        if len(axes) != 2 or len(set(axes)) != 2 or any(axis not in columns for axis in axes):
            raise InvalidInputError(
                "Choose two distinct column_ids from this sample for the table."
            )
        if any(columns[a]["kind"] == "continuous" for a in axes):
            raise InvalidInputError(
                "Cross-tabulations require categorical columns. Read members for continuous values."
            )
        from research_methods import weighted_contingency

        row_key, col_key = axes
        observations = [
            (str(r["values"][row_key]), str(r["values"][col_key]), r["weight"]) for r in members
        ]
        counts = Counter((x, y) for x, y, _ in observations)

        def labels(axis, observed):
            declared = columns[axis]["categories"]
            return {c: declared.get(c, c) for c in sorted(observed)}

        row_labels = labels(row_key, {x for x, _, _ in observations})
        column_labels = labels(col_key, {y for _, y, _ in observations})
        cells = weighted_contingency(observations, row_order=row_labels, column_order=column_labels)
        value["table"] = {
            "axes": list(axes),
            "row_labels": row_labels,
            "column_labels": column_labels,
            "cells": [{**c, "members": counts[c["row"], c["column"]]} for c in cells],
        }
    return value
