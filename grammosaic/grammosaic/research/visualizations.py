"""Research-owned domain views retain the exact materials and population read once."""

from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator
from sqlalchemy import JSON, func, select, text

from grammosaic.data.exploration.types import (
    ExplorationPoint,
    ExplorationResult,
)
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.objects import Material, ResearchExplorationQuery
from grammosaic.research.objects import VisualizationView as VisualizationView
from grammosaic.storage.workspace import VisualizationRow


class CreateVisualization(Model):
    society_collection_id: str | None = Field(default=None, min_length=1)
    matching_language_source: Literal["grambank", "wals"] | None = None
    analysis_id: str | None = None
    operation_id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1)
    material_ids: list[str] = Field(min_length=1)
    view: VisualizationView = "linked"
    color_variable_id: str | None = None
    initial_object_keys: list[str] | None = Field(
        default=None,
        description="Exact saved object_keys to highlight on opening. An empty selection opens the whole view.",
    )
    replaces: str | None = None

    @field_validator("material_ids")
    @classmethod
    def unique_materials(cls, value):
        if len(value) != len(set(value)) or any(not identity.strip() for identity in value):
            raise ValueError("Material IDs must be nonempty and unique")
        return value

    @field_validator("initial_object_keys")
    @classmethod
    def unique_objects(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not key.strip() for key in value)
        ):
            raise ValueError("Initial highlight requires nonempty unique object keys")
        return value or None


class VisualizationSummary(Model):
    id: str
    research_id: str
    created_at: str
    title: str
    material_ids: list[str]
    view: VisualizationView
    color_variable_id: str | None = None
    initial_object_keys: list[str] | None = None
    replaces: str | None = None


class Visualization(VisualizationSummary):
    materials: list[Material]
    data: ExplorationResult


class VisualizationPlotData(ExplorationResult):
    observations: list[ExplorationPoint]


class VisualizationDrawing(VisualizationSummary):
    materials: list[Material]
    data: VisualizationPlotData


def drawing(value):
    """All plotted members and values; raw observations are a separate detail read."""
    return VisualizationDrawing(
        **summary(value).model_dump(),
        materials=value.materials,
        data=VisualizationPlotData(
            **value.data.model_dump(exclude={"observations"}),
            observations=[
                ExplorationPoint(**row.model_dump(include=set(ExplorationPoint.model_fields)))
                for row in value.data.observations
            ],
        ),
    )


def observation_details(service, owner, research_id, visualization_id, object_key):
    """One original object and its saved social correspondences; never rejoin sources."""
    value = read(service, owner, research_id, visualization_id)
    keys = {object_key}
    for site in value.data.descriptive.sample_sites:
        if site.language_key == object_key:
            keys.update(site.object_keys)
    rows = [row for row in value.data.observations if row.object_key in keys]
    if not any(row.object_key == object_key for row in rows) and not any(
        site.language_key == object_key for site in value.data.descriptive.sample_sites
    ):
        raise NotFoundError("原视图中没有该对象")
    return rows


def validate_selected_objects(data, keys):
    members = {row.object_key for row in data.observations}
    members.update(language.object_key for language in data.topology.languages)
    for site in data.descriptive.sample_sites:
        members.update(site.object_keys)
    if set(keys) - members:
        raise ConflictError("所选原对象不属于原领域视图。")


def summary(value):
    return VisualizationSummary.model_validate(
        value.model_dump(include=set(VisualizationSummary.model_fields))
    )


def sample_overview(value):
    """Keep the saved counting basis and missingness, without graph geometry or rows."""
    return joint_sample_summary(value.data.descriptive)


def joint_sample_summary(descriptive):
    """Full-query joint context; selected sites are captured separately."""
    return descriptive.model_dump(
        mode="json",
        include={
            "sample_variables",
            "sample_column_ids",
            "matching",
            "basis",
            "candidate_unit",
            "candidate_units",
            "common_units",
            "language_count",
            "society_count",
            "contribution_count",
            "total_weight",
            "missing_pattern_unit",
            "missing_patterns",
            "conditions",
        },
    )


def read(service, owner, research_id, visualization_id):
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        row = session.get(VisualizationRow, visualization_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("本研究中没有该领域视图")
        return read_payload(row.payload)


def read_payload(payload):
    """Derive display groupings from the view's complete saved population."""
    from grammosaic.data.exploration.coverage import grouped_coverage

    value = Visualization.model_validate(payload)
    data = value.data
    if not any(p.cause_groups for p in data.descriptive.missing_patterns):
        from grammosaic.data.exploration.descriptive import attach_missing_causes

        attach_missing_causes(data.descriptive, data.observations)
    data.descriptive.grouped_coverage = grouped_coverage(
        data.observations,
        data.descriptive.sample_sites,
        data.descriptive.sample_column_ids or data.descriptive.sample_variables,
        language_variables=[
            item.column_id for item in data.variables if item.unit == "original_language_record"
        ],
        measurement_ids={item.column_id: item.variable_id for item in data.variables},
    )
    return value


def saved_reading(service, owner, research_id, visualization_id):
    """Read the saved view identity and counting basis without loading observations or geometry."""
    info = ("id", "title", "view", "material_ids", "color_variable_id")
    counts = (
        "basis",
        "candidate_unit",
        "candidate_units",
        "common_units",
        "language_count",
        "society_count",
        "contribution_count",
        "sample_variables",
        "missing_pattern_unit",
    )
    paths = [*(f"$.{k}" for k in info), *(f"$.data.descriptive.{k}" for k in counts)]
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        row = session.scalar(
            select(func.json_extract(VisualizationRow.payload, *paths, type_=JSON)).where(
                VisualizationRow.research_id == research_id, VisualizationRow.id == visualization_id
            )
        )
    if row is None:
        raise NotFoundError("本研究中没有该领域视图")
    record = dict(zip((*info, *counts), row, strict=True))
    return {
        **{k: record[k] for k in info},
        "whole_view_sample": {k: record[k] for k in counts if record[k] is not None},
    }


def list_visualizations(service, owner, research_id):
    fields = list(VisualizationSummary.model_fields)
    projection = func.json_extract(
        VisualizationRow.payload, *(f"$.{field}" for field in fields), type_=JSON
    )
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        values = [
            VisualizationSummary.model_validate(dict(zip(fields, row, strict=True)))
            for row in session.scalars(
                select(projection).where(VisualizationRow.research_id == research_id)
            )
        ]
        return sorted(values, key=lambda value: (value.created_at, value.id))


def _materials(record, command):
    registry = {item["id"]: item for item in record.payload["materials"]}
    if not set(command.material_ids) <= registry.keys():
        raise ConflictError("领域视图只能读取本研究已保存的材料")
    if (
        command.color_variable_id is not None
        and command.color_variable_id not in command.material_ids
    ):
        raise ConflictError("着色材料必须属于所选材料")
    return [Material.model_validate(registry[identity]) for identity in command.material_ids]


def create(service, owner, research_id, command, *, task_context=None):
    def previous(session):
        return session.scalar(
            select(VisualizationRow).where(
                VisualizationRow.research_id == research_id,
                VisualizationRow.operation_id == command.operation_id,
            )
        )

    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        row = previous(session)
        if row is not None:
            return read_payload(row.payload)
        if command.analysis_id is not None:
            from grammosaic.research.analyses import get

            get(record, command.analysis_id)
        materials = _materials(record, command)
        if command.replaces is not None:
            original = session.get(VisualizationRow, command.replaces)
            if original is None or original.research_id != research_id:
                raise ConflictError("被替换视图不属于本研究")
    data = service.read_exploration(
        owner,
        research_id,
        ResearchExplorationQuery(
            variables=command.material_ids,
            society_collection_id=command.society_collection_id,
            matching_language_source=command.matching_language_source,
            sample_variables=command.material_ids,
        ),
        full_population=True,
    )
    if command.initial_object_keys is not None:
        validate_selected_objects(data, command.initial_object_keys)
    value = Visualization(
        id="visualization:" + uuid4().hex,
        research_id=research_id,
        created_at=utc_now_iso(),
        title=command.title,
        material_ids=command.material_ids,
        view=command.view,
        color_variable_id=command.color_variable_id,
        initial_object_keys=command.initial_object_keys,
        replaces=command.replaces,
        materials=materials,
        data=data,
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        row = previous(session)
        if row is not None:
            return read_payload(row.payload)
        if _materials(record, command) != materials:
            raise ConflictError("读取期间原材料已改变，请重新创建领域视图")
        session.add(
            VisualizationRow(
                id=value.id,
                research_id=research_id,
                operation_id=command.operation_id,
                payload=value.model_dump(mode="json"),
            )
        )
        if command.analysis_id is not None:
            from grammosaic.research.analyses import register

            register(record, "visualization_ids", value.id, command.analysis_id)
        record.updated_at = utc_now_iso()
        session.commit()
    return value
