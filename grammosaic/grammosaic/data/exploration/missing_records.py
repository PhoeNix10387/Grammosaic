"""Page the original-record evidence for an exact saved missingness group."""

from collections import defaultdict
from collections.abc import Iterable
from typing import Literal, Protocol

from pydantic import Field

from grammosaic.data.exploration.observation_evidence import (
    ObservationEvidence,
    direct_input_evidence,
    exclusion_details,
    observation_evidence,
    observation_identity,
)
from grammosaic.data.exploration.types import (
    DescriptiveMissingPattern,
    DescriptiveSampleSite,
    ExplorationObservation,
    ExplorationResult,
    ExplorationVariable,
)
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model


class FrozenMissingSelection(Protocol):
    read_assets_id: str
    missing_pattern: DescriptiveMissingPattern | None
    missing_diagnosis: dict | None
    sample_sites: list[DescriptiveSampleSite] | None
    variables: list[ExplorationVariable]
    observations: list[ExplorationObservation]


class MissingObservationRecord(ObservationEvidence):
    record_kind: Literal["original", "derived"]
    inputs: list[ObservationEvidence] = Field(default_factory=list)


class MissingMemberColumn(Model):
    column_id: str
    variable_id: str
    name: str
    reason: str
    cause: str | None = None
    exclusions: list[str]
    object_keys: list[str]
    observations: list[MissingObservationRecord]


class MissingRecordMember(Model):
    site_index: int | None = Field(ge=0, exclude_if=lambda value: value is None)
    site: DescriptiveSampleSite
    columns: list[MissingMemberColumn]


class MissingRecordsPage(Model):
    read_assets_id: str
    missing_pattern: dict[str, str]
    cause_group: dict[str, str] | None
    members: list[MissingRecordMember]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)
    has_more: bool


def frozen_site_indices(diagnosis, count):
    """Never substitute a selection-relative offset for a position in the original sample."""
    positions = (diagnosis or {}).get("site_indices")
    if positions is None:
        return [None] * count
    if len(positions) != count or len(set(positions)) != count:
        raise ConflictError("缺失组合的成员与原样本位置不一致，请重新选择。")
    return positions


def missing_cause_lookup(observations: Iterable[ExplorationObservation]):
    return {
        (row.column_id, row.object_key, row.status): row.transform_reason
        for row in observations
        if row.transform_reason and not row.unit_usable
    }


def missing_site_causes(site: DescriptiveSampleSite, details):
    causes = {}
    for column, status in site.reasons.items():
        for key in site.object_keys:
            if cause := details.get((column, key, status)):
                causes[column] = cause
                break
    return causes


def _records(card, rows, originals):
    for row in sorted(rows, key=lambda r: (r.object_key, r.ordinal or 0, r.observation_id or "")):
        record = observation_evidence(card, row)
        if record.record_kind == "gap":
            continue
        inputs = []
        if record.record_kind == "derived":
            inputs = list(direct_input_evidence(card, row, originals))
            if row.raw_record and "inputs" in row.raw_record:
                raw = {key: value for key, value in row.raw_record.items() if key != "inputs"}
                record.observation = row.model_copy(update={"raw_record": raw or None})
        yield MissingObservationRecord(**dict(record), inputs=inputs)


def read_missing_records(
    data: ExplorationResult | FrozenMissingSelection,
    *,
    missing_pattern: dict[str, str] | None = None,
    cause_group: dict[str, str] | None = None,
    object_key: str | None = None,
    column_ids: list[str] | None = None,
    offset: int = 0,
    limit: int = 20,
) -> MissingRecordsPage:
    """Read frozen member evidence. Empty columns may represent a scope or linkage gap."""
    if offset < 0 or not 1 <= limit <= 100:
        raise InvalidInputError("分页需要非负偏移及 1 到 100 的每页对象数。")
    if isinstance(data, ExplorationResult):
        if data.offset != 0 or data.has_more or len(data.observations) != data.total:
            raise ConflictError("需要该缺失视图的完整原始观测。")
        summary = data.descriptive
        sites = summary.sample_sites
        patterns = summary.missing_patterns
        if missing_pattern == {}:
            patterns = [DescriptiveMissingPattern(reasons={}, units=summary.common_units)]
        columns = summary.sample_column_ids or summary.sample_variables
    else:
        sites = data.sample_sites
        patterns = [data.missing_pattern] if data.missing_pattern is not None else []
        if missing_pattern is None and data.missing_pattern is not None:
            missing_pattern = data.missing_pattern.reasons
        # The caller froze the selection's full variable metadata.
        columns = column_ids or [card.column_id for card in data.variables]
    pattern = next((item for item in patterns if item.reasons == missing_pattern), None)
    if pattern is None or sites is None:
        raise ConflictError("当前资料中无法定位这一缺失组合。")
    if cause_group is not None and not any(
        group.reasons == cause_group for group in pattern.cause_groups or []
    ):
        raise ConflictError("当前资料中无法定位这一缺失原因组。")

    details = missing_cause_lookup(data.observations)
    matches = []
    positions = (
        range(len(sites)) if isinstance(data, ExplorationResult)
        else frozen_site_indices(data.missing_diagnosis, len(sites))
    )
    for index, site in zip(positions, sites, strict=True):
        if site.reasons != pattern.reasons or (
            not pattern.reasons and site.common_usable is not True
        ):
            continue
        causes = missing_site_causes(site, details)
        if cause_group is None or cause_group == causes:
            matches.append((index, site, causes))
    if object_key is not None:
        matches = [
            (index, site, causes)
            for index, site, causes in matches
            if object_key in site.object_keys or object_key in (site.language_key, site.society_key)
        ]

    cards = {card.column_id: card for card in data.variables}
    if set(columns) - cards.keys():
        raise ConflictError("缺失视图未保存样本材料的身份。")
    page = matches[offset : offset + limit]
    keys = {key for _, site, _ in page for key in site.object_keys}
    indexed = defaultdict(list)
    originals = {}
    for row in data.observations:
        if row.object_key in keys and row.column_id in cards:
            indexed[row.column_id, row.object_key].append(row)
            if (
                row.raw_record is not None
                and observation_evidence(cards[row.column_id], row).record_kind == "original"
            ):
                originals[observation_identity(row)] = row
    members = []
    for index, site, causes in page:
        readings = []
        for column in columns:
            card = cards[column]
            rows = [row for key in site.object_keys for row in indexed.get((column, key), ())]
            readings.append(
                MissingMemberColumn(
                    column_id=column,
                    variable_id=card.variable_id,
                    name=card.column_name
                    or (card.measurement.name if card.measurement else card.variable_id),
                    reason=site.reasons.get(column, "usable"),
                    cause=causes.get(column),
                    exclusions=sorted(
                        {why for why, _ in exclusion_details(rows, site.reasons.get(column))}
                    ),
                    object_keys=sorted({row.object_key for row in rows}),
                    observations=list(_records(card, rows, originals)),
                )
            )
        members.append(MissingRecordMember(site_index=index, site=site, columns=readings))
    return MissingRecordsPage(
        read_assets_id=data.read_assets_id,
        missing_pattern=pattern.reasons,
        cause_group=cause_group,
        members=members,
        total=len(matches),
        offset=offset,
        limit=limit,
        has_more=offset + len(members) < len(matches),
    )
