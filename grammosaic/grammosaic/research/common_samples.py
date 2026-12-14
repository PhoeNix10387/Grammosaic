"""Research-owned, immutable membership of an evaluated common sample."""

import hashlib
import json
from math import fsum
import zlib
from collections import Counter, defaultdict
from typing import Literal

from pydantic import Field, JsonValue, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from grammosaic.app.storage import CommonSampleRow, SampleFormationPage
from grammosaic.data.exploration.types import DescriptiveCell, SampleMatchingBinding
from grammosaic.data.measurements.store import content_reference
from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model


class CommonSampleRead(Model):
    sample_ref: str = Field(
        min_length=1,
        description="Exact common sample returned by coverage, exploration or an attachment.",
    )
    view: Literal["overview", "members", "table", "formation", "levels"] = "overview"
    stage: str | None = Field(
        default=None,
        min_length=1,
        description="Stage from formation.stages; omit to read just the denominators.",
    )
    column_id: str | None = Field(
        default=None, min_length=1, description="Frozen column for levels or a per-material formation stage."
    )
    column_ids: list[str] | None = Field(
        default=None,
        min_length=2,
        max_length=2,
        description="Row and column for a categorical table. Optional for a two-column sample.",
    )
    cell: tuple[str, str] | None = Field(
        default=None, description="Row and column codes. Read the cell or its members with original weights."
    )
    exact_only: bool = Field(
        default=False,
        description="Restrict a paired sample to its already assigned exact Glottocode matches.",
    )
    weighting: Literal["members", "equal_language"] = "members"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)

    @model_validator(mode="after")
    def formation_selection(self):
        if self.cell and self.view not in {"members", "table"}:
            raise ValueError("Read a table cell or its members.")
        if self.view == "levels" and self.column_id and not self.stage:
            return self
        if self.view == "levels":
            raise ValueError("Choose one frozen column_id for its levels.")
        if (self.stage or self.column_id) and self.view != "formation":
            raise ValueError("Stage and column_id select a formation page.")
        if self.column_id and not self.stage:
            raise ValueError("Choose the stage for this column.")
        if self.view == "formation" and (self.exact_only or "/" in self.sample_ref):
            raise ValueError(
                "Read the original sample_ref to inspect formation before filtering."
            )
        return self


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


class SelectedCell(SampleCell):
    row_total: float
    column_total: float
    total: float


class SampleTable(Model):
    axes: list[str]
    row_labels: dict[str, str]
    column_labels: dict[str, str]
    cells: list[SampleCell]


class SampleFormationStage(Model):
    stage: str
    column_id: str | None = None
    unit: str
    count: int
    language_count: int
    society_count: int
    basis: str | None = None
    total_weight: float | None = None
    exclusion_counts: dict[str, int] = Field(default_factory=dict)


class SampleFormationStages(Model):
    version: str
    weighting: str
    stages: list[SampleFormationStage]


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
    total_weight: float
    selected_cell: SelectedCell | None = None
    member_indices: list[int] | None = Field(default=None, exclude_if=lambda v: v is None)
    selected_axes: tuple[str, str] | None = Field(default=None, exclude_if=lambda v: v is None)
    levels: dict[str, str] | None = None
    members: list[dict[str, JsonValue]] | None = None
    offset: int | None = None
    table: SampleTable | None = None
    formation: SampleFormationStages | None = None
    formation_rows: list[dict[str, JsonValue]] | None = None


def language_source_keys(member):
    """Return original language objects, keeping a paired sample's fixed anchor."""
    language = member["language_key"]
    if language is None:
        return ()
    if member["society_key"] is not None:
        return (language,)
    # For a cross-source join, language_key is a Glottocode, not an object key.
    # Use the same stable source order as the exploration's site labels.
    return tuple(sorted(set(member["object_keys"].values())))


def freeze(service, owner, study, population, sample):
    """Freeze the selected members and the evidence explaining how they were selected."""
    from grammosaic.data.exploration.formation import build_sample_formation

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
    names = {}
    for row in population.observations:
        if row.name and row.column_id in columns:
            names[row.object_key] = min(names.get(row.object_key, row.name), row.name)
    members = []
    for row in sample["members"]:
        member = {k: v for k, v in row.items() if k != "weight"}
        member.update(
            language_name=next((names[k] for k in language_source_keys(row) if k in names), None),
            society_name=names.get(row["society_key"]),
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

    formation, stage_rows = build_sample_formation(population, sample)
    if sample["matching"]:
        # Index society decisions separately so a quality audit need not read every observation.
        stage_rows["pairing_societies"] = [
            dict(
                society_key=r["society_key"], society_name=names.get(r["society_key"]),
                language_key=r["language_key"], language_name=names.get(r["language_key"]),
                fixed_match=r["fixed_match"], actual_correspondence=r["actual_correspondence"],
                common_usable=r["common_usable"],
            )
            for r in stage_rows["candidate_pairs"] if r["society_key"]
        ]
    body["formation"] = formation
    rows = canonical(members)
    digest = hashlib.sha256(canonical(body) + b"\n")
    digest.update(rows)
    pages = []
    for stage, entries in sorted(stage_rows.items()):
        by_column = defaultdict(list)
        for entry in entries:
            by_column[entry.get("column_id") or ""].append(entry)
        for column_id, group in sorted(by_column.items()):
            for start in range(0, len(group), _FORMATION_PAGE_SIZE):
                content = canonical(group[start : start + _FORMATION_PAGE_SIZE])
                digest.update(
                    canonical([stage, column_id, start, hashlib.sha256(content).hexdigest()])
                )
                pages.append((stage, column_id, start, zlib.compress(content)))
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
            from grammosaic.research.measurement_interpretations import store_for

            store = store_for(session)
            for variable in population.variables:
                if variable.column_id in columns and variable.measurement and not variable.measurement.derivation:
                    store.save_definition(variable.measurement)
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
            if pages:
                session.execute(
                    insert(SampleFormationPage).on_conflict_do_nothing(),
                    [
                        dict(
                            research_id=study,
                            sample_ref=ref,
                            stage=stage,
                            column_id=column,
                            start=start,
                            rows=compressed,
                        )
                        for stage, column, start, compressed in pages
                    ],
                )
            session.commit()
    return ref


def member_counts(rows):
    return {
        "count": len(rows),
        "language_count": len({r["language_key"] for r in rows if r["language_key"] is not None}),
        "society_count": len({r["society_key"] for r in rows if r["society_key"] is not None}),
    }


def sample_summaries(session, research_id, refs):
    """Project selected sample counts without loading members, codebooks or formation pages."""
    selected = set(refs)
    if not selected:
        return {}
    roots = {ref.partition("/")[0] for ref in selected}
    summaries = {}
    for root, counts, unit in session.execute(
        select(
            CommonSampleRow.ref,
            CommonSampleRow.basis["counts"],
            CommonSampleRow.basis["unit"].as_string(),
        ).where(CommonSampleRow.research_id == research_id, CommonSampleRow.ref.in_(roots))
    ):
        for key, ref in (("all", root), ("exact_glottocode", root + "/exact_glottocode")):
            if ref in selected and key in counts:
                summaries[ref] = {
                    **counts[key],
                    "unit": unit,
                    "title": "共同样本" if key == "all" else "精确匹配的共同样本",
                }
    return summaries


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
    if exact:
        body.pop("formation", None)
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


_FORMATION_PAGE_SIZE = 128


def _formation_rows(service, study, query, formation):
    stages = (formation or {}).get("stages", [])
    if not any(s["stage"] == query.stage and s.get("column_id") == query.column_id for s in stages):
        raise InvalidInputError(
            "Choose a stage and its column_id from this sample's formation overview."
        )
    start = query.offset // _FORMATION_PAGE_SIZE * _FORMATION_PAGE_SIZE
    with service.database.session() as session:
        parts = session.scalars(
            select(SampleFormationPage.rows)
            .where(
                SampleFormationPage.research_id == study,
                SampleFormationPage.sample_ref == query.sample_ref,
                SampleFormationPage.stage == query.stage,
                SampleFormationPage.column_id == (query.column_id or ""),
                SampleFormationPage.start >= start,
                SampleFormationPage.start < query.offset + query.limit,
            )
            .order_by(SampleFormationPage.start)
        ).all()
    rows = [r for part in parts for r in json.loads(zlib.decompress(part))]
    return rows[query.offset - start : query.offset - start + query.limit]


def read_sample(service, owner, study, query):
    value = materialize(
        service,
        owner,
        study,
        query.sample_ref,
        exact_only=query.exact_only,
        weighting=query.weighting,
        include_members=query.view in {"members", "table", "levels"},
    )
    value["total_weight"] = value["language_count"] if value["weighting"] == "equal_language" else value["count"]
    members = value.pop("members", [])
    columns = value.pop("columns")
    value["columns"] = {
        key: {k: v for k, v in column.items() if k != "categories"}
        for key, column in columns.items()
    }
    if query.view == "formation" and query.stage:
        value.update(
            formation_rows=_formation_rows(service, study, query, value.get("formation")),
            offset=query.offset,
        )
    elif query.view == "levels":
        column = columns.get(query.column_id)
        if column is None or column["kind"] == "continuous":
            raise InvalidInputError("Select a categorical column from the sample overview.")
        observed = {
            str(row["values"][query.column_id])
            for row in members if row["values"][query.column_id] is not None
        }
        value["levels"] = {**{code: code for code in sorted(observed)}, **column["categories"]}
    elif query.view == "table" or query.cell:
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
        table = {
            "axes": list(axes),
            "row_labels": row_labels,
            "column_labels": column_labels,
            "cells": [{**c, "members": counts[c["row"], c["column"]]} for c in cells],
        }
        if query.view == "table":
            value["table"] = table
        if query.cell:
            x, y = query.cell
            selected = next((c for c in table["cells"] if (c["row"], c["column"]) == (x, y)), None)
            if selected is None:
                raise InvalidInputError("The selected categories are outside this frozen table.")
            value["selected_cell"] = {
                **selected,
                "row_total": fsum(w for a, _, w in observations if a == x),
                "column_total": fsum(w for _, b, w in observations if b == y),
                "total": fsum(w for _, _, w in observations),
            }
            # Subset after weighting. A language shared by two cells must not regain unit weight.
            if query.view == "members":
                indices = [i for i, (a, b, _) in enumerate(observations) if (a, b) == (x, y)]
                page = indices[query.offset : query.offset + query.limit]
                value.update(selected_axes=list(axes), member_indices=page,
                             members=[members[i] for i in page], offset=query.offset)
                return value
    if query.view == "members":
        value.update(members=members[query.offset : query.offset + query.limit], offset=query.offset)
    return value


def read_sample_location(service, owner, study, ref, reading):
    if not reading:
        return read_sample(service, owner, study, CommonSampleRead(sample_ref=ref))
    member = reading.member_index
    value = read_sample(service, owner, study, CommonSampleRead(
        sample_ref=ref, weighting=reading.weighting, column_ids=reading.axes, cell=reading.cell,
        view="table" if reading.axes else "members" if member is not None else "overview",
        offset=member or 0, limit=1,
    ))
    if member is not None and not value["members"]:
        raise InvalidInputError("The member is outside the frozen population.")
    return value
