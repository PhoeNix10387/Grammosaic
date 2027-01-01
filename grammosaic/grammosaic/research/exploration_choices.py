"""Bind an optional scientific choice to a comparison revision and its actual search frame."""

from typing import Annotated

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import func, select

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import RecordTarget, RowIndices
from grammosaic.storage.workspace import EventRow, TaskRow

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Unestimated(Model):
    """Exact raw status values in a column, including the empty string if intended."""

    column: str = Field(min_length=1)
    values: list[str] = Field(min_length=1)


class CandidateTable(Model):
    run_id: Text
    artifact_name: str = Field(min_length=1, description="Original CSV, one row per candidate.")
    unit: Text = Field(description="What counts as one attempt in this table.")
    selected_rows: RowIndices | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Highlight initial choices by original zero-based row, if applicable.",
    )
    not_estimated: Unestimated | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def unique_rows(self):
        rows = self.selected_rows or ()
        if len(set(rows)) != len(rows):
            raise ValueError("Each original row can be selected only once.")
        return self

    def target(self, rows=None):
        return RecordTarget(
            kind="code", id=self.run_id, artifact_name=self.artifact_name, row_indices=rows
        )


class TestPrediction(Model):
    scope: Text = Field(description="Proposed test material, separation from discovery and limits.")
    criterion: Text = Field(description="Which outcome would distinguish the explanations?")
    file_id: Text | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Optional existing upload to check for prior delivery. No need to read it.",
    )


class ExplorationChoice(Model):
    focus: Text = Field(description="Feature, grouping, threshold or explanation chosen.")
    screens: list[CandidateTable] = Field(default_factory=list, exclude_if=lambda v: not v)
    unselected: Text | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Important alternatives, adverse findings or attempts without an estimate.",
    )
    prediction: TestPrediction | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def unique_tables(self):
        if len({(s.run_id, s.artifact_name) for s in self.screens}) != len(self.screens):
            raise ValueError("Use one entry per original candidate table.")
        return self

    def sources(self):
        for screen in self.screens:
            yield screen.target(), f"候选表（{screen.unit}）"
            if screen.selected_rows:
                yield screen.target(screen.selected_rows), "当时选中的记录"
        if self.prediction and self.prediction.file_id:
            yield RecordTarget(kind="upload", id=self.prediction.file_id), "拟检验的资料"


class CandidateFacts(Model):
    rows: int
    columns: int
    sha256: str
    not_estimated: int | None = Field(default=None, exclude_if=lambda v: v is None)
    examples: list[int] = Field(default_factory=list, exclude_if=lambda v: not v)


class TestFile(Model):
    filename: str
    sha256: str


class SelectionSnapshot(Model):
    """Host facts, never accepted in an inquiry command. Original data stay in place."""

    through_event_id: int
    tables: list[CandidateFacts]
    file: TestFile | None = Field(default=None, exclude_if=lambda v: v is None)


class DeliveredExtent(Model):
    rows: int = 0
    complete_rows: int = 0
    selected_rows: int = 0
    common_columns: int | None = Field(
        default=None, exclude_if=lambda v: v is None,
        description="Number of columns delivered for every row counted here.",
    )
    summary: bool = False
    other_reading: bool = False
    uncertain: bool = False


class PriorDelivery(Model):
    incomplete: bool
    tables: list[DeliveredExtent]
    prediction_file: DeliveredExtent | None = Field(default=None, exclude_if=lambda v: v is None)


def _catalogue(service, study, screen):
    from grammosaic.research import code

    name = screen.artifact_name
    if not name.lower().endswith(".csv"):
        raise InvalidInputError("请用一份每行对应一次尝试的 CSV 原表说明筛选范围。")
    data, item = code.calculation_input(service, study.owner_id, study.id, screen.run_id, name)
    failed, unavailable, examples, count = screen.not_estimated, 0, [], 0
    with code.open_table_records(name, data=data) as (columns, rows):
        if not columns:
            raise InvalidInputError("候选表缺少表头。")
        if failed:
            if columns.count(failed.column) != 1:
                raise InvalidInputError("请指定原表中唯一的结果状态列。")
            status = columns.index(failed.column)
            codes = set(failed.values)
        for index, row in rows:
            if len(row) != len(columns):
                raise InvalidInputError(f"候选表第 {index + 1} 条的列数与表头不一致。")
            count += 1
            if failed and row[status] in codes:
                unavailable += 1
                if len(examples) < 12:
                    examples.append(index)
    if any(i >= count for i in screen.selected_rows or ()):
        raise InvalidInputError("请选择候选表中存在的原行，行号从 0 开始。")
    return CandidateFacts(
        rows=count, columns=len(columns), sha256=item.sha256,
        not_estimated=unavailable if failed else None, examples=examples,
    )


def snapshot(session, service, study, choice):
    """Stamp the same transaction as the immutable inquiry revision, before future reads."""
    from grammosaic.errors import NotFoundError

    tables = [_catalogue(service, study, screen) for screen in choice.screens]
    file = None
    if choice.prediction and choice.prediction.file_id:
        # Bind to this study's registered identity without opening the test material.
        # Actual reads verify the bytes against this fingerprint.
        upload = next((
            f for f in study.payload.get("files", []) if f["id"] == choice.prediction.file_id
        ), None)
        if upload is None:
            raise NotFoundError
        file = TestFile(filename=upload["filename"], sha256=upload["sha256"])
    through = session.scalar(
        select(func.max(EventRow.id)).join(TaskRow).where(TaskRow.research_id == study.id)
    )
    return SelectionSnapshot(through_event_id=through or 0, tables=tables, file=file)
