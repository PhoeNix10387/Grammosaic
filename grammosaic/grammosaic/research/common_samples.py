"""Research-owned, immutable membership of an evaluated common sample."""

import hashlib
import json
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import batched
from typing import Literal

from pydantic import Field, JsonValue, model_validator
from sqlalchemy import select, text, tuple_
from sqlalchemy.dialects.sqlite import insert

from grammosaic.data.exploration.formation import member_order
from grammosaic.data.exploration.sampling import contribution_weights
from grammosaic.data.exploration.types import SampleMatchingBinding
from grammosaic.data.measurements.models import ContentReference
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.identity import SourceIdentity
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.comparison_binding import resolve_selection
from grammosaic.research.comparison_target import comparison_domain, comparison_levels
from grammosaic.research.estimate_contract import Allocation, SampleEstimate
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.sample_estimate import project_estimate
from grammosaic.research.sample_table import SampleSelection, SampleTable, SelectedCell, tabulate
from grammosaic.storage.workspace import (
    CommonSampleRow,
    ResearchRecord,
    SampleDesignRow,
    SampleFormationPage,
)


class CommonSampleRead(SampleSelection):
    view: Literal[
        "overview", "members", "table", "formation", "levels", "observations", "relationships"
    ] = "overview"
    observation_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        description="In observations, exact original IDs in one column_id, in requested order.",
    )
    note_terms: list[str] | None = Field(
        default=None,
        description=(
            "In observations, search original comment, admin_comment, sub_case and source_comment "
            "before joint filtering. Match any literal term case-insensitively. [] lists all notes."
        ),
    )
    object_key: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "For observations, one original endpoint, its column eligibility, candidate "
            "positions and contributions, including objects outside joint support. "
            "For relationships, inspect one original endpoint within joint support."
        ),
    )
    stage: str | None = Field(
        default=None,
        min_length=1,
        description="Stage from formation.stages; omit to read just the denominators.",
    )
    column_id: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "Frozen column for levels or a formation stage. For relationships a language "
            "column selects a site and tree reference in multi-source joins."
        ),
    )
    member_scope: Literal["cell", "denominator"] = Field(
        default="cell",
        description=(
            "For members of a selected cell, return the numerator or the complete denominator "
            "of metric."
        ),
    )
    exact_only: bool = Field(
        default=False,
        description="Restrict a paired sample to its already assigned exact Glottocode matches.",
    )
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=1000)

    @model_validator(mode="after")
    def formation_selection(self):
        if self.estimate and self.view not in {"members", "overview"}:
            raise ValueError("Read an estimate with overview or members.")
        if self.member_scope == "denominator" and (not self.metric or self.view != "members"):
            raise ValueError("Read members with the cell and metric whose denominator you need.")
        if self.cell and self.view not in {"members", "table", "observations"}:
            raise ValueError("Read a table cell, its members or their observations.")
        if self.observation_ids is not None and (
            self.view != "observations"
            or not self.column_id
            or self.object_key
            or self.note_terms is not None
            or any(not i.strip() for i in self.observation_ids)
            or len(set(self.observation_ids)) != len(self.observation_ids)
        ):
            raise ValueError("Use distinct observation_ids with one column_id in observations.")
        if self.column_ids is not None and self.view != "table" and self.cell is None:
            raise ValueError(
                "Use column_ids for a table or a cell's members or observations. "
                "Omit column_ids to read complete members."
            )
        if self.note_terms is not None and (
            self.view != "observations" or any(not term.strip() for term in self.note_terms)
        ):
            raise ValueError(
                "Use note_terms with observations. Supply nonempty terms or [] for all notes."
            )
        if self.view == "relationships":
            if self.stage:
                raise ValueError("Use the joint sample for tree and geographic references.")
            return self
        if self.view == "observations":
            if self.cell:
                if self.column_id or self.object_key or self.note_terms is not None or self.stage:
                    raise ValueError("Use only the two axes to inspect a cell's observations.")
                return self
            if (
                (not self.object_key and self.note_terms is None and not self.observation_ids)
                or self.stage
                or self.exact_only
                or "/" in self.sample_ref
            ):
                raise ValueError(
                    "Read a cell or use object_key, observation_ids or note_terms "
                    "on the full sample."
                )
            return self
        if self.object_key:
            raise ValueError("Use view=observations to inspect an original object.")
        if self.view == "levels" and self.column_id and not self.stage:
            return self
        if self.view == "levels":
            raise ValueError("Choose one frozen column_id for its levels.")
        if (self.stage or self.column_id) and self.view != "formation":
            raise ValueError("Stage and column_id select a formation page.")
        if self.column_id and not self.stage:
            raise ValueError("Choose the stage for this column.")
        if self.view == "formation" and (self.exact_only or "/" in self.sample_ref):
            raise ValueError("Read the original sample_ref to inspect formation before filtering.")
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
    empty_string_is_category: bool | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="True if the declared empty code is an adopted outcome category.",
    )
    working_copy_changes: list[Literal["scope", "included_codes"]] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
    )


class ObjectCounts(Model):
    """Distinct original objects in one measurement's enumerated population."""

    with_record: int = Field(description="At least one row, including blank values.")
    with_value: int = Field(description="At least one interpretable value before selection.")
    eligible: int = Field(description="A unique usable value under this column's selection.")
    contributing: int = Field(description="Represented in the joint sample before any estimator.")


class SampleFormationStage(Model):
    stage: str
    column_id: str | None = None
    unit: str
    count: int
    language_count: int
    language_object_levels: dict[str, int] = Field(
        default_factory=dict,
        exclude_if=lambda counts: not counts,
        description="Distinct language-side keys by source-declared level, where recorded.",
    )
    society_count: int
    basis: str | None = None
    total_weight: float | None = None
    exclusion_counts: dict[str, int] = Field(default_factory=dict)
    applicability_counts: dict[str, int] = Field(
        default_factory=dict,
        exclude_if=lambda counts: not counts,
    )
    object_counts: ObjectCounts | None = Field(default=None, exclude_if=lambda v: v is None)


class SampleFormationStages(Model):
    version: str
    weighting: str
    stages: list[SampleFormationStage]
    glottolog_source: SourceIdentity | None = Field(default=None, exclude_if=lambda v: v is None)


class CommonSampleView(Model):
    sample_ref: str
    unit: Literal["original_language", "original_society", "language_society_pair"]
    read_assets_id: str
    selection: dict[str, JsonValue]
    counterfactual: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    matching: SampleMatchingBinding | None
    match_filter: Literal["exact_glottocode"] | None
    count: int
    language_count: int
    society_count: int
    weighting: Allocation
    estimate: SampleEstimate | None = Field(default=None, exclude_if=lambda v:v is None)
    columns: dict[str, SampleColumn]
    total_weight: float
    diagnosis: dict[str, JsonValue] | None = Field(default=None, exclude_if=lambda v: v is None)
    comparison: dict[str, JsonValue] | None = Field(default=None, exclude_if=lambda v: v is None)
    relationships: dict[str, JsonValue] | None = Field(default=None, exclude_if=lambda v: v is None)
    observation_evidence: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    design_refs: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    selected_cell: SelectedCell | None = None
    member_indices: list[int] | None = Field(default=None, exclude_if=lambda v: v is None)
    in_cell: list[bool] | None = Field(default=None, exclude_if=lambda v: v is None)
    sample_reading: SampleReading | None = Field(default=None, exclude_if=lambda v: v is None)
    member_scope: Literal["cell", "denominator"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    levels: dict[str, str] | None = Field(
        default=None,
        description=(
            "Original codes and labels for the requested column, including unavailable codes "
            "and declared categories with no observations. Group codes must be nonempty."
        ),
    )
    unavailable_codes: dict[str, str] | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description=(
            "For levels, codes that cannot define an event or group and the reason for each "
            "under the frozen interpretation, selection and code format."
        ),
    )
    unavailable_roles: dict[
        Literal["event", "group"], Literal["observed_empty_code", "observed_whitespace_code"]
    ] | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description=(
            "For levels, comparison roles unavailable for the entire column because of "
            "codes observed in the parent sample. This is a comparison method constraint."
        ),
    )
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


def sample_exclusions(exclusions, columns):
    """Match a material restriction to its column, a measurement restriction to all copies."""
    from grammosaic.research.materials import excluded

    return {
        column: sorted(matches, key=lambda item: (item["kind"], item["id"]))
        for column, identity in columns.items()
        if (
            matches := [
                {key: entry[key] for key in ("kind", "id", "reason")}
                for entry in exclusions
                if excluded(entry, {"id": column, "measurement": {"id": identity}})
            ]
        )
    }


def freeze(service, owner, study, population, sample, *, coverage_only=False):
    """Freeze the selected members and the evidence explaining how they were selected."""
    pending = prepared_sample(population, sample, assets=service.exploration_assets())
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, study)
        ref = save_sample(session, study, pending, coverage_only=coverage_only)
        session.commit()
    return ref


@dataclass(frozen=True)
class PreparedSample:
    ref: str
    basis: dict
    rows: bytes
    pages: list
    definitions: list


def source_categories(service, columns):
    """Resolve the frozen codebook for an explicit reading, never for a sample overview."""
    from .measurement_interpretations import store_for

    references = {
        key: ContentReference.model_validate(info["definition"])
        for key, info in columns.items()
        if info.get("definition") and info.get("categories")
    }
    if not references:
        return {}
    with service.database.session() as session:
        store = store_for(session)
        return {
            key: [
                category.model_dump(mode="json", exclude={"evidence"})
                for category in store.definition(reference).value_domain.categories
            ]
            for key, reference in references.items()
        }


def list_alignment(kept):
    """List entries can converge on one endpoint, or match without providing a value."""
    return {
        "requested": kept.count,
        "matched": kept.matched,
        "unmatched_by_reason": dict(Counter(row.reason for row in kept.unmatched)),
    }


def prepared_sample(population, sample, *, counterfactual=None, assets=None):
    """Build outside the write transaction, including for multi-set comparisons."""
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
            **comparison_domain(v),
            **({"working_copy_changes": v.working_copy_changes} if v.working_copy_changes else {}),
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
    members.sort(key=member_order)
    body = {
        "read_assets_id": population.read_assets_id,
        # Content identity excludes presentation order. A read without axes must
        # also be independent of which request happened to freeze the rows first.
        "columns": dict(sorted(columns.items(), key=lambda item: (
            item[1]["unit"] != "original_language_record", item[1]["measurement_id"], item[0]
        ))),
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

    if counterfactual:
        affected = {k: v for k, v in counterfactual["excluded"].items() if k in columns}
        if affected:
            body["counterfactual"] = {**counterfactual, "excluded": affected}
    if kept := getattr(population, "member_list", None):
        body["selection"]["member_list_ref"] = kept.ref
        body["selection"]["list_alignment"] = list_alignment(kept)

    def canonical(value):
        return json.dumps(
            value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode()

    formation, stage_rows = build_sample_formation(population, sample)
    # Reuse the frozen source pages. A repeated language may contribute to many
    # pairs; it needs just one original record per column.
    positions = defaultdict(dict)
    counts_by_column = Counter()
    for entry in stage_rows["source_records"]:
        column = entry["column_id"]
        key = (entry["object_key"], entry["observation_id"])
        index = positions[column]
        index[key] = counts_by_column[column] if key not in index else None
        counts_by_column[column] += 1
    for member in members:
        member["source_positions"] = {
            column: offset
            for column, key in member["object_keys"].items()
            if (offset := positions[column].get((key, member["observation_ids"][column])))
            is not None
        }
    if sample["matching"]:
        # Index society decisions separately so a quality audit need not read every observation.
        stage_rows["pairing_societies"] = [
            dict(
                candidate_index=index,
                society_key=r["society_key"],
                society_name=names.get(r["society_key"]),
                language_key=r["language_key"],
                language_name=names.get(r["language_key"]),
                fixed_match=r["fixed_match"],
                actual_correspondence=r["actual_correspondence"],
                common_usable=r["common_usable"],
            )
            for index, r in enumerate(stage_rows["candidate_pairs"])
            if r["society_key"]
        ]
    body["formation"] = formation
    rows = canonical(members)
    # The first saved copy retains its labels for historical reading. Editing a
    # display name does not create another sample or invalidate a mounted design.
    identity = {
        **body,
        "columns": {
            key: {k: v for k, v in column.items() if k != "name"}
            for key, column in columns.items()
        },
    }
    digest = hashlib.sha256(canonical(identity) + b"\n")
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
    if assets is not None:
        from .pairing_sources import dependency_page

        if assets.id != population.read_assets_id:
            raise ConflictError("样本形成期间底本变化，请重新核对。")
        # Derived index, not a new scientific input to the sample identity.
        if page := dependency_page(assets, sample, stage_rows):
            pages.append(page)
    counts = {"all": member_counts(members)}
    if body["matching"] and all(row.get("qualification") is not None for row in members):
        counts["exact_glottocode"] = member_counts(
            [row for row in members if row["qualification"] == "exact_glottocode"]
        )
    return PreparedSample(
        ref,
        {**body, "counts": counts},
        zlib.compress(rows),
        pages,
        [
            v.measurement
            for v in population.variables
            if v.column_id in columns and v.measurement and not v.measurement.derivation
        ],
    )


def save_sample(session, study, pending, *, coverage_only=False):
    # Formation can take time. Recheck only the affected prohibitions under the write lock,
    # including when a previous freeze already has this content address.
    restrictions = session.scalar(
        select(ResearchRecord.payload["exclusions"]).where(ResearchRecord.id == study)
    )
    actual = sample_exclusions(
        restrictions or [],
        {key: column["measurement_id"] for key, column in pending.basis["columns"].items()},
    )
    if actual != pending.basis.get("counterfactual", {}).get("excluded", {}):
        if coverage_only:
            return None
        raise ConflictError("材料已被排除或排除依据有变化，请核对后重新选择。")
    ref = pending.ref
    if (
        session.scalar(
            select(CommonSampleRow.ref).where(
                CommonSampleRow.research_id == study, CommonSampleRow.ref == ref
            )
        )
        is None
    ):
        from grammosaic.research.material_versions import store_for

        store = store_for(session)
        for definition in pending.definitions:
            store.save_definition(definition)
        session.execute(
            insert(CommonSampleRow)
            .values(
                research_id=study,
                ref=ref,
                basis=pending.basis,
                members=pending.rows,
            )
            .on_conflict_do_nothing()
        )
        if pending.pages:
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
                    for stage, column, start, compressed in pending.pages
                ],
            )
    return ref


def member_counts(rows):
    return {
        "count": len(rows),
        "language_count": len({r["language_key"] for r in rows if r["language_key"] is not None}),
        "society_count": len({r["society_key"] for r in rows if r["society_key"] is not None}),
    }


def _decode_members(data):
    return json.loads(zlib.decompress(data))


def mounted_coordinates(session, study, sample_ref):
    """Map positions in a mounted estimate to its immutable parent rows, without fitting."""
    root, sep, restriction = sample_ref.partition("/")
    if sep and restriction != "exact_glottocode":
        raise InvalidInputError("Unknown common-sample selection")
    data = session.scalar(
        select(CommonSampleRow.members).where(
            CommonSampleRow.research_id == study, CommonSampleRow.ref == root
        )
    )
    if data is None:
        raise NotFoundError("未找到这次计算使用的冻结样本。")
    # Search and highlighted sides affect the selection, never the mounted members.
    rows = [
        (i, row["values"])
        for i, row in enumerate(_decode_members(data))
        if not restriction or row.get("qualification") == restriction
    ]
    return rows, {parent: i for i, (parent, _) in enumerate(rows)}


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
    include_parent_formation=False,
    levels_only=False,
    estimate_query=None, comparison=None, mount=False,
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
    if exact and not include_parent_formation:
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
    if formation := value.get("formation"):
        formation["weighting"] = weighting
        for stage in formation["stages"]:
            if stage["stage"] == "joint_usable":
                stage["total_weight"] = (
                    stage["language_count"] if weighting == "equal_language" else stage["count"]
                )
    if include_members:
        members = _decode_members(saved.members)
        if levels_only:
            value["members"] = members
            return value
        if estimate_query is not None:
            value["members"] = members
            return project_estimate(value,estimate_query,comparison=comparison,mount=mount)
        if exact:
            members = [r for r in members if r["qualification"] == "exact_glottocode"]
        for row, weight in zip(members, contribution_weights(members, weighting), strict=True):
            row["weight"] = weight
        value["members"] = members
    return value


_FORMATION_PAGE_SIZE = 128


def member_sources(service, owner, study, sample_ref, member):
    """Resolve just the source pages containing this member's original observations."""
    positions = member["source_positions"].items()
    rows = member_source_positions(service, owner, study, sample_ref, positions)
    return {column: row for (column, _), row in rows.items()}


def member_source_positions(service, owner, study, sample_ref, positions):
    """Resolve a batch of (column, source position) pairs, decompressing each page once."""
    wanted = defaultdict(set)
    for column, i in positions:
        wanted[column, i - i % _FORMATION_PAGE_SIZE].add(i)
    if not wanted:
        return {}
    page = SampleFormationPage
    found = {}
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        for pages in batched(wanted, 400):
            rows = session.execute(
                select(page.column_id, page.start, page.rows).where(
                    page.research_id == study,
                    page.sample_ref == sample_ref.partition("/")[0],
                    page.stage == "source_records",
                    tuple_(page.column_id, page.start).in_(pages),
                )
            )
            for column, start, data in rows:
                records = json.loads(zlib.decompress(data))
                for i in wanted[column, start]:
                    found[column, i] = records[i - start]
    return found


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


def formation_rows(service, study, sample, stage, column=None):
    count = next(
        (
            row["count"]
            for row in sample["formation"]["stages"]
            if row["stage"] == stage and row.get("column_id") == column
        ),
        0,
    )
    for offset in range(0, count, 1000):
        yield from _formation_rows(
            service,
            study,
            CommonSampleRead(
                # Restrictions share the original candidate positions.
                sample_ref=sample["sample_ref"].partition("/")[0],
                view="formation",
                stage=stage,
                column_id=column,
                offset=offset,
                limit=1000,
            ),
            sample["formation"],
        )


def read_sample(service, owner, study, query, *, expand_table=True):
    query, comparison = resolve_selection(service, owner, study, query)
    value = materialize(
        service,
        owner,
        study,
        query.sample_ref,
        exact_only=query.exact_only,
        weighting=query.weighting,
        include_members=query.estimate is not None
        or query.cell is not None
        or (query.view == "observations" and query.object_key is not None
            and query.note_terms is None)
        or query.view in {"members", "table", "levels", "relationships"},
        levels_only=query.view == "levels",
        estimate_query=query if query.estimate else None,
        comparison=comparison,
    )
    if not query.estimate:
        value["total_weight"] = (
            value["language_count"] if value["weighting"] == "equal_language" else value["count"]
        )
    if comparison:
        value["comparison"] = comparison
        if not query.estimate:
            value["sample_reading"] = SampleReading(
                weighting=query.weighting, design=query.design, axes=query.column_ids
            ).model_dump(mode="json", exclude_none=True)
    if not value["match_filter"] and not query.stage:
        with service.database.session() as session:
            refs = session.scalars(
                select(SampleDesignRow.ref)
                .where(
                    SampleDesignRow.research_id == study,
                    SampleDesignRow.joint_ref == query.sample_ref,
                )
                .order_by(SampleDesignRow.ref)
            ).all()
            if refs:
                value["design_refs"] = list(refs)
    members = value.pop("members", [])
    columns = value.pop("columns")
    value["columns"] = {
        key: {k: v for k, v in column.items() if k not in {"categories", "unavailable_codes"}}
        for key, column in columns.items()
    }
    if query.estimate:
        if query.view=="members":
            value["members"]=members
        return value
    if query.view == "relationships":
        from .relationship_inputs import sample_relationships

        value["relationships"] = sample_relationships(
            service.exploration_assets(), value, members, query.column_id, inspect=query.object_key,
            service=service, study=study,
        )
    elif query.view == "observations" and not query.cell:
        from .observation_scope import original_scope

        value["observation_evidence"] = original_scope(
            service, study, value, query, members=members
        )
    elif query.view == "formation" and query.stage:
        rows = _formation_rows(service, study, query, value.get("formation"))
        if query.weighting == "members":
            for row in rows:
                if row.get("weight") is not None:
                    row["weight"] = 1.0
        value.update(formation_rows=rows, offset=query.offset)
    elif query.view == "levels":
        value.update(
            comparison_levels(
                query.column_id,
                columns.get(query.column_id),
                members,
                exact=bool(value["match_filter"]),
            )
        )
    elif query.view == "table" or query.cell:
        projection, numerator, denominator = tabulate(
            columns, members, query, expand=expand_table and query.view == "table"
        )
        value.update(projection)
        if query.view == "observations":
            from .observation_scope import cell_observations

            value["observation_evidence"] = cell_observations(
                service, owner, study, value, query, [members[i] for i in numerator]
            )
        if query.view == "members":
            indices = denominator if query.member_scope == "denominator" else numerator
            page = indices[query.offset : query.offset + query.limit]
            if query.member_scope == "denominator":
                selected = set(numerator)
                value["in_cell"] = [i in selected for i in page]
            value.update(
                member_scope=query.member_scope,
                member_indices=list(page),
                members=[members[i] for i in page],
                offset=query.offset,
            )
            return value
    if query.view == "members":
        value.update(
            members=members[query.offset : query.offset + query.limit], offset=query.offset
        )
    return value


def _source_occurrences(rows, source):
    """A frozen record may occur in several pairs. Never match on label or endpoint alone."""
    from grammosaic.data.exploration.formation import source_record_id

    identity = source_record_id(
        source.column_id, source.object_key, source.ordinal, source.observation_id
    )
    occurrences = joint = 0
    for row in rows:
        material = row["original"]["materials"].get(source.column_id)
        if material and any(record["id"] == identity for record in material["records"]):
            occurrences += 1
            joint += row["usable"]
    if not occurrences:
        raise ConflictError("这条原始记录不在所选范围内，请回到当前选区核对。")
    return {"selected_candidates": occurrences, "selected_joint": joint}


def read_sample_location(service, owner, study, ref, reading, *, source_record=None):
    if not reading and not source_record:
        return read_sample(service, owner, study, CommonSampleRead(sample_ref=ref))
    reading = reading or SampleReading()
    member = reading.member_index
    exact_contributor = reading.estimate is not None and reading.estimate.parent_index is not None
    value = read_sample(
        service,
        owner,
        study,
        CommonSampleRead(
            sample_ref=ref,
            weighting=reading.weighting,
            estimate=reading.estimate,
            design=reading.design,
            column_ids=reading.axes,
            cell=reading.cell,
            view="table"
            if reading.axes
            else "members"
            if member is not None or exact_contributor
            else "overview",
            offset=member or 0,
            limit=1,
        ),
        expand_table=not reading.cell,
    )
    value["sample_reading"] = reading.model_dump(mode="json", exclude_none=True)
    occurrences = {}
    if reading.audit is not None or (source_record and value["match_filter"]):
        from grammosaic.research.sample_diagnosis import diagnose_sample
        from grammosaic.research.sample_filters import AuditPosition, AuditQuery

        audit = reading.audit or AuditPosition(base="joint")
        diagnosis = diagnose_sample(
            service, owner, study, AuditQuery(sample_ref=ref, audit=audit),
            mount=source_record is not None,
        )
        if source_record:
            # The mount is the entire selection. Keep only the verified occurrence
            # counts and the normal diagnostic summary in the frozen attachment.
            occurrences = _source_occurrences(diagnosis.pop("rows"), source_record)
            diagnosis.pop("sample_reading")
            diagnosis.pop("columns")  # Already present on the sample.
        value["diagnosis"] = diagnosis
    if source_record:
        from grammosaic.research.evidence_trace import read_original
        from grammosaic.research.objects import RecordTarget

        target = RecordTarget.sample_source(ref, source_record)
        original = read_original(service, owner, study, target)
        value["observation_evidence"] = {
            "scope": "frozen_source_record",
            "target": target.model_dump(mode="json", exclude_none=True),
            **original.original["value"],
            **occurrences,
        }
    if (member is not None or exact_contributor) and not value["members"]:
        raise InvalidInputError("The member is outside the frozen population.")
    return value
