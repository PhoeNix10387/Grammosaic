"""Agent-authored views and their exact saved data, using ordinary code artifacts."""

from typing import Annotated, Literal

from pydantic import (
    ConfigDict,
    Field,
    JsonValue,
    PrivateAttr,
    StrictInt,
    ValidationError,
    computed_field,
    model_validator,
)

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.chart_reading import (
    ChartMeasure,
    GroupRates,
    IntervalGuide,
    group_rates,
    interval_guide,
)
from grammosaic.research.chart_records import (
    bind_records,
    has_calculation_links,
    member_dimensions,
    member_overlap,
    table_fields,
    uploaded_records,
)
from grammosaic.research.contributions import (
    ContributionReading,
    LanguageContributions,
    resolve_contributions,
)
from grammosaic.research.evidence_parts import ChartTable, ChartUpload
from grammosaic.research.key_comparisons import (
    ComparisonRef,
    KeyComparison,
    ResolvedKeyComparison,
    read_key_comparison_refs,
    resolve_key_comparisons,
)
from grammosaic.research.objects import CodeReference, CodeTableSelection


class ViewFile(Model):
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1)


class CodeViewSummary(Model):
    title: str = Field(min_length=1)
    description: str = ""
    chart: "ViewChart"
    primary: bool = False
    replaces: ViewFile | None = None


class ChartSource(Model):
    run_id: str | None = None
    artifact_name: str = Field(min_length=1)


class MemberIdentity(Model):
    society_key_column: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Original namespaced society key for a paired record, if declared.",
    )
    language_key_column: str | None = Field(
        default=None,
        min_length=1,
        exclude_if=lambda value: value is None,
        description=(
            "Column with original namespaced language keys, such as "
            "wals:<language_id> or grambank:<language_id>."
        ),
    )
    member_unit: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description=(
            "What one source row represents. Describing it does not make it a sample member."
        ),
    )
    glottocode_column: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Optional CSV column containing member Glottocodes. A column named "
        "glottocode is recognized automatically when present.",
    )
    member_group: str | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None,
        description="Optional label for this subset of sample_members, e.g. the outcome "
        "category within a denominator.",
    )
    member_role: Literal["numerator", "denominator", "excluded"] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description=(
            "For a proportion, numerator or complete denominator including the numerator. "
            "Use excluded only for records unused by the entire mark. For overlapping "
            "comparison sets, omit member_role and label each set with member_group."
        ),
    )


class ChartMemberLink(MemberIdentity):
    source_rows_column: str = Field(
        min_length=1, description="A verified source_rows_column on this plot CSV, identifying "
        "the exact members of each mark in one output CSV or original uploaded CSV/TSV. "
        "Do not copy the indices."
    )
    member_unit: str = Field(min_length=1, description="What each linked member record represents.")


class EmptyMemberLink(ChartMemberLink, ChartTable):
    """A declared membership set with no records. Never an unfiltered file reference."""

    records: Literal[0] = 0


class ChartRecordLink(ChartTable):
    """Coordinates only. A calculation input need not represent a participant."""

    source_rows_column: str
    row_indices: list[Annotated[StrictInt, Field(ge=0)]]


class ViewChart(Model):
    kind: Literal["bar", "point_interval", "scatter", "line"]
    source: ChartSource
    x: str = Field(min_length=1)
    y: str = Field(min_length=1)
    member_links: list[ChartMemberLink] = Field(
        default_factory=list, exclude_if=lambda value: not value,
        description="Reuse verified row links as members only when those records are the "
        "subjects represented. Otherwise the linked records remain calculation evidence.",
    )
    measure: ChartMeasure | None = Field(default=None, exclude_if=lambda value: value is None)
    row_unit: str | None = Field(
        default=None, min_length=1, description="What one source row represents, when known."
    )
    numerator_columns: list[str] = Field(
        default_factory=list, exclude_if=lambda value: not value,
        description="Original CSV columns giving the plotted numerators. Supply these alongside "
        "denominator_columns when available. These labels alone do not verify a ratio.",
    )
    denominator_columns: list[str] = Field(
        default_factory=list, description="Original CSV columns explicitly defining "
        "row-specific denominators, when applicable.",
    )
    x_scale: Literal["numeric", "category"] | None = None
    x_jitter: float | None = Field(
        default=None,
        ge=0,
        le=0.45,
        description="Half-width in category spacings for scatter marks.",
    )
    point_key: str | None = Field(
        default=None, min_length=1, description="Original unique CSV key for each scatter mark."
    )
    group: str | None = None
    lower: str | None = None
    upper: str | None = None
    x_label: str | None = None
    y_label: str | None = None
    category_order: list[str] = Field(default_factory=list)
    category_labels: dict[str, str] = Field(default_factory=dict)
    group_order: list[str] = Field(default_factory=list)
    group_labels: dict[str, str] = Field(default_factory=dict)
    color_namespace: str = Field(
        default_factory=str, description="Use the exact variable ID for a material's categories."
    )
    group_keys: dict[str, str] = Field(
        default_factory=dict, description="Map original CSV group values to stable category codes."
    )
    contributions: LanguageContributions | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="For a proportion or difference in proportions, link a separate CSV with one "
        "language per scenario and group. Use unrounded y. Omit for summary-only plots.",
    )
    show_legend: bool = True

    @model_validator(mode="after")
    def interval(self):
        if len({link.source_rows_column for link in self.member_links}) != len(self.member_links):
            raise ValueError("Use one member binding per source_rows_column")
        if self.kind == "point_interval" and not (self.lower and self.upper):
            raise ValueError("Point intervals require lower and upper columns")
        if not self.group and (self.color_namespace or self.group_keys):
            raise ValueError("Category color identities require a group column")
        if not self.source.artifact_name.lower().endswith(".csv"):
            raise ValueError("Charts must reference original CSV records")
        if self.x_scale is not None and self.kind != "scatter":
            expected = "numeric" if self.kind == "line" else "category"
            if self.x_scale != expected:
                raise ValueError(
                    f"{self.kind} uses a {expected} x axis; choose a compatible chart or column"
                )
        if (self.x_jitter or self.point_key) and not self.category_scatter:
            raise ValueError("x_jitter and point_key require a scatter chart with x_scale=category")
        if self.category_scatter and not self.category_order:
            raise ValueError("A categorical scatter requires the original category_order")
        return self

    @property
    def category_scatter(self):
        return self.kind == "scatter" and self.x_scale == "category"


class ViewMembers(Model):
    visualization_id: str = Field(min_length=1)
    keys: list[str] = Field(min_length=1)


class MemberBinding(MemberIdentity):
    sample_members: bool = Field(
        default_factory=bool, exclude_if=lambda value: not value,
        description="True when these exact CSV records identify the subjects represented by "
        "this mark. A language key enables geographic and family exploration.",
    )


def _source_schema(schema):
    # Computed fields are required by default, even when omitted by exclude_if.
    if "derived_from" in schema.get("required", ()):
        schema["required"].remove("derived_from")


class ViewSource(MemberBinding):
    model_config = ConfigDict(json_schema_extra=_source_schema)
    _linked_column: str | None = PrivateAttr(default=None)

    @computed_field(exclude_if=lambda value: value is None)
    @property
    def derived_from(self) -> str | None:
        """Set by the resolver only. Never persist these indices in an authored chart."""
        return self._linked_column

    run_id: str | None = None
    artifact_name: str = Field(min_length=1)
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] = Field(min_length=1)

    @model_validator(mode="after")
    def records(self):
        # A source can describe the evidence for a language without adding
        # independent observations to the sample represented by the mark.
        if (self.member_group or self.member_role) and not self.sample_members:
            raise ValueError("Member groups and proportion roles require sample_members=true")
        if not self.artifact_name.lower().endswith(".csv"):
            raise ValueError("View sources must name original CSV records")
        if len(set(self.row_indices)) != len(self.row_indices):
            raise ValueError("Source records must be distinct")
        return self

    def reference(self, current_run):
        return CodeReference(
            run_id=self.run_id or current_run,
            artifact_name=self.artifact_name,
            row_indices=self.row_indices,
        )

    def table_key(self):
        return self.run_id, self.artifact_name

    def resolved(self, current_run, columns):
        column = self.glottocode_column
        if self.sample_members and column is None and "glottocode" in columns:
            column = "glottocode"
        # Only a declared key can bind a record to a database object.
        return self.model_copy(
            update={"run_id": self.run_id or current_run, "glottocode_column": column}
        )


class ViewObject(Model):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    sources: list[ViewSource] = Field(min_length=1)
    members: list[ViewMembers] = Field(default_factory=list)


class UploadRows(Model):
    kind: Literal["upload"] = "upload"
    upload: ChartUpload
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] = Field(min_length=1)

    def target(self):
        return self.upload.target(self.row_indices)


class UploadSource(MemberBinding):
    """Only a verified position column can supply an uploaded source."""

    upload: ChartUpload
    derived_from: str
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] = Field(min_length=1)

    def table_key(self):
        return self.upload

    def reference(self, current_run):
        return UploadRows(upload=self.upload, row_indices=self.row_indices)


class ResolvedViewObject(ViewObject):
    sources: list[ViewSource | UploadSource] = Field(min_length=1)


class CodeView(CodeViewSummary):
    selections: list[ViewObject] = Field(default_factory=list)
    key_comparisons: list[KeyComparison] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Optional chart caption proportions or contrasts, computed from exact original "
        "CSV records. These may be in a supporting saved table.",
    )
    comparison_refs: list[ComparisonRef] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Reuse a comparison already computed for an exact saved finding.",
    )

    @model_validator(mode="after")
    def identities(self):
        if len({item.id for item in self.selections}) != len(self.selections):
            raise ValueError("Visual object IDs must be distinct")
        return self


class SaveChart(CodeView):
    operation_id: str = Field(min_length=1, max_length=80)


def _check_replacement(service, owner, research_id, analysis_id, target):
    """A revised chart may also repair an original declaration that failed to render."""
    from grammosaic.research.code import calculation_input, read_run

    previous = read_run(service, owner, research_id, target.run_id)
    if previous.analysis_id != analysis_id:
        raise InvalidInputError("Replacement must belong to the same analysis")
    if not any(
        item.name == target.artifact_name and (item.view or item.view_error)
        for item in previous.artifacts
    ):
        raise InvalidInputError("Replacement must identify a saved chart declaration")
    calculation_input(service, owner, research_id, previous.id, target.artifact_name)


def save_chart(service, owner, research_id, run_id, command, *, task_context=None):
    """Author an immutable view revision over saved data, without executing code."""
    import hashlib
    import json
    from urllib.parse import quote
    from uuid import uuid4

    from sqlalchemy import text

    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research.code import CodeArtifact, _root, _row, read_run
    from grammosaic.research.code_record_links import index_marks

    run = read_run(service, owner, research_id, run_id)
    view = CodeView.model_validate(command.model_dump(exclude={"operation_id"}))
    resolved = _resolve_chart(service, owner, research_id, run, view, authoring=True)
    # Persist explicit original identities, including default source run IDs.
    saved = resolved.original_manifest()
    view = CodeView.model_validate(saved)
    if view.replaces:
        _check_replacement(service, owner, research_id, run.analysis_id, view.replaces)
    encoded = view.model_dump_json().encode()
    request = command.model_dump(mode="json")
    # A retry of a previously saved numeric chart retains its operation identity.
    for field in ("x_scale", "x_jitter", "point_key", "row_unit", "denominator_columns"):
        if not request["chart"][field]:
            del request["chart"][field]
    for selection in request["selections"]:
        for binding in selection["sources"]:
            if not binding.get("sample_members"):
                binding.pop("sample_members", None)
    command_digest = hashlib.sha256(
        json.dumps(request, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        row = _row(session, research_id, run_id)
        if row.payload["status"] in {"queued", "running"}:
            raise ConflictError("请等待原代码运行结束后保存独立图形。")
        operations = row.payload.get("chart_operations", {})
        if command.operation_id in operations:
            existing = operations[command.operation_id]
            if existing["command_sha256"] != command_digest:
                raise ConflictError(
                    "这次保存已生成另一版图形，请核对已保存的图形后再提交当前修改。"
                )
            return CodeArtifact.model_validate(
                next(a for a in row.payload["artifacts"] if a["name"] == existing["name"])
            )
        name = "chart-" + uuid4().hex + ".view.json"
        directory = _root(service, research_id, run_id) / "views"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(encoded)
        artifact = CodeArtifact(
            name=name,
            media_type="application/json",
            size=len(encoded),
            sha256=hashlib.sha256(encoded).hexdigest(),
            url=(
                f"/api/researches/{quote(research_id, safe='')}/code-runs/"
                f"{quote(run_id, safe='')}/files/{name}"
            ),
            view=CodeViewSummary.model_validate(
                view.model_dump(exclude={"selections", "key_comparisons", "comparison_refs"})
            ),
            origin="authored_view",
            created_at=utc_now_iso(),
        )
        row.payload = {
            **row.payload,
            "artifacts": [*row.payload.get("artifacts", []), artifact.model_dump(mode="json")],
            "chart_operations": {
                **operations,
                command.operation_id: {"command_sha256": command_digest, "name": name},
            },
        }
        session.add_all(index_marks(run_id, name, resolved))
        record.updated_at = utc_now_iso()
        session.commit()
    return artifact


class VisualSourceSnapshot(MemberBinding):
    sha256: str | None = Field(default=None, exclude_if=lambda v: v is None)
    reference: CodeReference | UploadRows
    selection: CodeTableSelection

    def table_key(self):
        ref = self.reference
        if isinstance(ref, UploadRows):
            return ref.upload
        return ref.run_id, ref.artifact_name


class VisualObjectSnapshot(Model):
    # Verified support for one plotted row only. Member tables can contain
    # several roles, so their lengths alone are never evidence of a rate.
    support: dict[str, JsonValue] = Field(default_factory=dict, exclude_if=lambda v: not v)
    id: str
    label: str
    unit: str
    sources: list[VisualSourceSnapshot]
    linked_rows: list[ChartRecordLink] = Field(default_factory=list, exclude_if=lambda v: not v)
    empty_members: list[EmptyMemberLink] = Field(default_factory=list, exclude_if=lambda v: not v)
    members: list[ViewMembers] = Field(default_factory=list)

    def has_empty_numerator(self, table, dimensions, denominator):
        if any(
            link.member_role == "numerator"
            and link.table_key() == table
            and member_dimensions(link) == dimensions
            for link in self.empty_members
        ):
            return True
        # A complete partition or a verified contribution can establish
        # zero even without an explicit empty array. Counts on another
        # member table or a weighted total cannot do so.
        return (
            self.support.get("numerator") == 0
            and self.support.get("denominator") == len(denominator)
            and all(
                s.table_key() == table
                and member_dimensions(s) == dimensions
                for s in self.sources if s.member_role in {"numerator", "denominator"}
            )
        )


class CodeVisualSelection(Model):
    title: str
    source_sha256: str | None = Field(default=None, exclude_if=lambda v: v is None)
    encoding: dict[str, JsonValue] = Field(default_factory=dict, exclude_if=lambda v: not v)
    items: list[VisualObjectSnapshot]

    def verify_focus(self, focus):
        """Check the one submitted selection against its own frozen bindings."""
        if focus is None:
            return
        table = focus.table_key()
        rows, numerator, denominator, units = set(), set(), set(), set()
        for item in self.items:
            positive, population = set(), set()
            for source in item.sources:
                if not source.sample_members or source.table_key() != table:
                    continue
                if (source.member_role == "excluded") != (focus.role == "excluded"):
                    continue
                if focus.role == "denominator" and source.member_role != "denominator":
                    continue
                if focus.role in {"numerator", "remainder"} and not source.member_role:
                    continue
                units.add(member_dimensions(source))
                rows.update(source.selection.row_indices)
                if source.member_role == "numerator":
                    positive.update(source.selection.row_indices)
                if source.member_role == "denominator":
                    population.update(source.selection.row_indices)
            if focus.role in {"numerator", "denominator", "remainder"}:
                if len(units) != 1 or not population or not positive <= population:
                    raise ConflictError("无法核对每个图形的参照范围，请重新选择。")
                if focus.role != "denominator" and not positive and not item.has_empty_numerator(
                    table, next(iter(units)), population
                ):
                    raise ConflictError("图中未说明这一档包括哪些记录，无法确定其余成员。")
                numerator.update(positive)
                denominator.update(population)
        chosen = set(focus.row_indices)
        valid = len(units) == 1 and len(chosen) == len(focus.row_indices)
        if focus.role == "excluded":
            valid = valid and bool(chosen) and chosen <= rows and focus.reference_rows is None
        elif focus.role == "records":
            valid = valid and bool(chosen) and chosen <= rows
        else:
            expected = {"numerator": numerator, "denominator": denominator,
                        "remainder": denominator - numerator}[focus.role]
            valid = valid and bool(denominator) and numerator <= denominator and chosen == expected
        if focus.reference_rows is not None:
            comparison = set(focus.reference_rows)
            valid = (
                valid
                and len(comparison) == len(focus.reference_rows)
                and chosen <= comparison <= rows
                and (focus.role == "records" or comparison == denominator)
            )
        if not valid:
            raise ConflictError("所选名单与图中记录的范围不一致，请重新选择。")


def verify_selections(service, study, targets):
    """Check newly cited coordinates once per original, without borrowing adjacent marks."""
    from grammosaic.research.code import artifact_rows
    from grammosaic.research.table_locations import unique_column

    by_file = {}
    for target in targets:
        if target.kind == "code" and (target.row_indices or target.selection_ids):
            by_file.setdefault((target.id, target.artifact_name), []).append(target)
    for (run_id, name), selected in by_file.items():
        scope = service, study.owner_id, study.id
        if selected[0].row_indices:
            rows = list(dict.fromkeys(i for target in selected for i in target.row_indices))
            table = artifact_rows(*scope, run_id, name, rows)
            for target in selected:
                if target.column and not unique_column(table.columns, target.column):
                    raise InvalidInputError("原表中没有唯一对应的列。")
            continue
        ids = list(dict.fromkeys(i for target in selected for i in target.selection_ids))
        if any(target.member_focus for target in selected):
            chart = read_visual_selection(*scope, run_id, name, ids)
            by_id = {item.id: item for item in chart.items}
            for target in selected:
                if target.member_focus:
                    chosen = [by_id[i] for i in target.selection_ids]
                    chart.model_copy(update={"items": chosen}).verify_focus(target.member_focus)
        else:
            chart = read_view(*scope, run_id, name)
            if set(ids).difference(mark.id for mark in chart.selections):
                raise InvalidInputError(
                    "Unknown selection_ids for the specified chart revision. "
                    "Use code.artifact with this run_id, name and mark_query to find original IDs."
                )


def read_findings(service, owner, research_id, run_id, artifact_name=None, *, analysis_scope=False):
    """Read exact run findings or findings within the run's owning analysis."""
    from sqlalchemy import select

    from grammosaic.research.analyses import get, owner_of
    from grammosaic.research.code import _row
    from grammosaic.research.record_views import project_findings
    from grammosaic.research.records import read_records
    from grammosaic.storage.workspace import CodeRunRow

    with service.database.session() as session:
        research = service.owned(session, owner, research_id)
        run = _row(session, research_id, run_id)
        names = {item["name"] for item in run.payload.get("artifacts", [])}
        if artifact_name is not None and artifact_name not in names:
            raise InvalidInputError("未找到此运行中的原图表或文件。")
        artifacts = {run_id: names}
        if analysis_scope and artifact_name is None:
            analysis_id = owner_of(research, "code_run_ids", run_id)
            if analysis_id:
                run_ids = get(research, analysis_id)["code_run_ids"]
                runs = session.execute(
                    select(CodeRunRow.id, CodeRunRow.payload["artifacts"]).where(
                        CodeRunRow.research_id == research_id, CodeRunRow.id.in_(run_ids)
                    )
                )
                artifacts.update({
                    identity: {item["name"] for item in (items or [])}
                    for identity, items in runs
                })
        return project_findings(
            read_records(session, research, include_citations=True),
            lambda target: (
                target.kind == "code"
                and target.id in artifacts
                and (target.artifact_name is None or target.artifact_name in artifacts[target.id])
                and (artifact_name is None or target.artifact_name == artifact_name)
            ),
            "code",
        )


def _current_file(service, run, name):
    """Also works during output collection, before the completed run is saved."""
    from grammosaic.research.code import _root, _safe_file

    if not any(item.name == name for item in run.artifacts):
        raise InvalidInputError(f"View refers to an unavailable output: {name}")
    return _safe_file(_root(service, run.research_id, run.id) / "work" / "outputs", name)


def _table_input(service, owner, research_id, run, key, collecting, *, digests=None):
    """Only this run's staged outputs may be read by path, before registration."""
    from grammosaic.research.code import calculation_input

    run_id, name = key
    if collecting and run_id == run.id:
        return _current_file(service, run, name), None
    data, saved = calculation_input(service, owner, research_id, run_id, name)
    if digests is not None:
        digests[key] = saved.sha256
    return name, data


def _read_sources(
    service, owner, research_id, run, objects, *, collecting=False, digests=None, plot=None
):
    """Read each original table once, even when many marks share its records."""
    from grammosaic.research.code import read_table_selection

    requests = {}
    member_columns = {}
    for item in objects:
        for source in item.sources:
            key = source.upload if isinstance(source, UploadSource) else (
                source.run_id or run.id, source.artifact_name
            )
            requests.setdefault(key, set()).update(source.row_indices)
            if source.glottocode_column:
                member_columns.setdefault(key, set()).add(source.glottocode_column)
            if source.society_key_column:
                member_columns.setdefault(key, set()).add(source.society_key_column)
            if source.language_key_column:
                member_columns.setdefault(key, set()).add(source.language_key_column)
    tables = {}
    for key, indices in requests.items():
        if isinstance(key, ChartUpload):
            name = key.filename
            data = uploaded_records(service, owner, research_id, key, sorted(indices))
            columns = data.columns
            selected = dict(zip(data.row_indices, data.rows, strict=True))
            if digests is not None:
                digests[key] = key.sha256
        elif plot is not None and key == plot[0]:
            name = key[1]
            _, columns, rows = plot
            if any(not 0 <= i < len(rows) for i in indices):
                raise ConflictError("所选记录不属于这份原数表，请重新选择。")
            selected = {i: rows[i] for i in sorted(indices)}
        else:
            name = key[1]
            path, data = _table_input(
                service, owner, research_id, run, key, collecting, digests=digests
            )
            selection = read_table_selection(path, sorted(indices), data=data)
            del data
            columns = selection.columns
            selected = dict(zip(selection.row_indices, selection.rows, strict=True))
        missing = member_columns.get(key, set()).difference(columns)
        if missing:
            raise InvalidInputError(
                f"Source table {name} has no column {sorted(missing)}. Check the declared language "
                f"columns. Available columns: {columns}."
            )
        for key_column in member_columns.get(key, ()):
            if columns.count(key_column) != 1:
                raise InvalidInputError(f"Ambiguous member column {key_column!r} in {name}.")
        tables[key] = columns, selected
    return tables


class ResolvedCodeView(CodeView):
    selections: list[ResolvedViewObject] = Field(default_factory=list)
    empty_members: dict[str, list[EmptyMemberLink]] = Field(
        default_factory=dict, exclude_if=lambda value: not value,
    )
    linked_rows: dict[str, list[ChartRecordLink]] = Field(
        default_factory=dict, exclude_if=lambda value: not value,
    )
    columns: list[str]
    rows: list[list[str]]
    row_indices: list[int]
    x_offsets: list[float] | None = Field(
        default=None, description="Visual offsets by source row, in category spacings."
    )
    derived_selections: bool | None = Field(
        default=None, description="True when all selections are generated from the chart CSV."
    )
    generated_selection_ids: list[str] = Field(default_factory=list)
    resolved_key_comparisons: list[ResolvedKeyComparison] = Field(default_factory=list)
    contribution_readings: list[ContributionReading] = Field(default_factory=list)
    group_rates: GroupRates | None = Field(default=None, exclude_if=lambda value: value is None)
    interval_guide: IntervalGuide | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def original_manifest(self):
        """Retain authored selections without persisting row-level UI projections."""
        generated = set(self.generated_selection_ids)
        manifest = self.model_dump(
            mode="json",
            exclude={"columns", "rows", "row_indices", "x_offsets", "derived_selections",
                     "generated_selection_ids", "resolved_key_comparisons", "contribution_readings",
                     "group_rates", "interval_guide", "selections", "linked_rows", "empty_members"},
        )
        manifest["selections"] = [
            item.model_copy(update={
                "sources": [s for s in item.sources if not s.derived_from],
            }).model_dump(mode="json")
            for item in self.selections if item.id not in generated
        ]
        return manifest


def _scatter_offsets(amplitude, row_keys):
    from hashlib import sha256

    return [
        amplitude * (2 * int.from_bytes(sha256(key.encode("utf-8")).digest()[:4]) / 0xFFFFFFFF - 1)
        for key in row_keys
    ]


def _check_draw_sources(service, owner, research_id, run, chart, rows, collecting):
    """Check only the referenced columns at authoring. Inspect draws when a reader opens them."""
    from grammosaic.research.code import open_table_records

    seen = set()
    headers = {}
    for item in chart.measure.posterior_draws:
        if chart.kind != "point_interval" or item.row_index >= len(rows) or item.row_index in seen:
            raise InvalidInputError("Bind one posterior series to each referenced interval row.")
        seen.add(item.row_index)
        key = item.run_id or run.id, item.artifact_name
        if key not in headers:
            path, data = _table_input(service, owner, research_id, run, key, collecting)
            # Posterior series accept CSV content regardless of filename.
            with open_table_records(path, mounted_csv=True, data=data) as (columns, _):
                headers[key] = columns
            del data
        for col in (item.value_column, item.draw_column, item.focal_column, item.reference_column):
            if col is not None and headers[key].count(col) != 1:
                raise InvalidInputError(
                    f"Posterior draw column {col!r} must occur once in {key[1]}."
                )


def _resolve_chart(service, owner, research_id, run, view, *, collecting=False,
                   authoring=False, record_links=None, selection_digests=None):
    import math
    from collections import Counter

    from grammosaic.research.code import open_table_records, read_table_selection
    from grammosaic.research.visualizations import read as read_visualization

    source = view.chart.source
    source_run = source.run_id or run.id
    source_key = source_run, source.artifact_name
    path, data = _table_input(
        service, owner, research_id, run, source_key, collecting, digests=selection_digests
    )
    with open_table_records(path, data=data) as (columns, records):
        rows = [row for _, row in records]
    del data
    # A selection reads only its own supporting records after resolving generated marks.
    source_tables = None
    if selection_digests is None:
        source_tables = _read_sources(
            service, owner, research_id, run, view.selections, collecting=collecting,
            plot=(source_key, columns, rows),
        )
    chart = view.chart
    if (authoring or collecting) and chart.measure and chart.measure.posterior_draws:
        _check_draw_sources(service, owner, research_id, run, chart, rows, collecting)
    fields = {
        name: getattr(chart, name) for name in ("x", "y", "group", "lower", "upper", "point_key")
    }
    if chart.measure:
        fields.update(fit_count_column=chart.measure.fit_count_column,
                      average_count_column=chart.measure.average_count_column)
    missing = {name: column for name, column in fields.items() if column and column not in columns}
    for role, declared in (
        ("Numerator", chart.numerator_columns), ("Denominator", chart.denominator_columns)
    ):
        if any(not name.strip() for name in declared):
            raise InvalidInputError(f"{role} columns need nonblank original CSV headers.")
        if absent := set(declared) - set(columns):
            raise InvalidInputError(
                f"{role} columns are absent from the chart source: {sorted(absent)}"
            )
    if len(columns) != len(set(columns)) or missing:
        raise InvalidInputError(
            "Chart columns must identify distinct original CSV headers. "
            f"Unavailable fields: {missing!r}; saved headers: {columns!r}."
        )
    if not rows or any(len(row) != len(columns) for row in rows):
        raise InvalidInputError("Chart CSV must contain rectangular data records")

    def read_comparison_table(run_id, name, indices):
        if (run_id, name) == (source_run, source.artifact_name):
            if indices is None:
                indices = list(range(len(rows)))
            if indices[-1] >= len(rows):
                raise InvalidInputError(f"Comparison row is unavailable in {run_id}/{name}")
            return CodeTableSelection(
                columns=columns, row_indices=indices, rows=[rows[index] for index in indices]
            )
        path, data = _table_input(
            service, owner, research_id, run, (run_id, name), collecting
        )
        return read_table_selection(path, indices, data=data)

    key_comparisons = resolve_key_comparisons(view.key_comparisons, read_comparison_table)
    key_comparisons.extend(
        read_key_comparison_refs(service, owner, research_id, view.comparison_refs)
    )
    numeric = ["y", "lower", "upper"]
    if chart.kind in {"scatter", "line"} and not chart.category_scatter:
        numeric.append("x")
    numeric_columns = {name: columns.index(fields[name]) for name in numeric if fields[name]}
    for index, row in enumerate(rows):
        values = {}
        for name, column in numeric_columns.items():
            raw = row[column]
            try:
                value = float(raw)
                if not math.isfinite(value):
                    raise ValueError("not finite")
            except ValueError as error:
                raise InvalidInputError(
                    f"The {chart.kind} chart requires a finite number for chart.{name}. "
                    f"At row_indices [{index}], chart.{name}={fields[name]!r} "
                    f"has saved value {raw[:160]!r}. "
                    "Use a compatible chart kind or an appropriate saved numeric column."
                ) from error
            values[name] = value
        if chart.kind == "point_interval" and not values["lower"] <= values["y"] <= values["upper"]:
            raise InvalidInputError(
                "Point intervals require lower <= y <= upper. "
                f"At row_indices [{index}], lower={values['lower']}, y={values['y']}, "
                f"upper={values['upper']}; check the lower, y and upper column bindings."
            )
    for axis, field, order, labels, keys in (
        ("category", chart.x, chart.category_order, chart.category_labels.keys(), ()),
        (
            "group",
            chart.group,
            chart.group_order,
            chart.group_labels.keys(),
            chart.group_keys.keys(),
        ),
    ):
        values = list(dict.fromkeys(row[columns.index(field)] for row in rows)) if field else []
        value_set = set(values)
        unknown = {
            f"chart.{axis}_{name}": invalid[:12]
            for name, supplied in (("order", order), ("labels", labels), ("keys", keys))
            if (invalid := sorted(set(supplied) - value_set))
        }
        duplicate_order = len(order) != len(set(order))
        if duplicate_order or unknown:
            raise InvalidInputError(
                "Chart order, labels and keys must identify original CSV values. "
                f"Saved column {field!r} has unknown submitted values: {unknown!r}; "
                f"chart.{axis}_order has duplicates: {duplicate_order}; "
                f"saved values ({len(values)} total): {values[:12]!r}. "
                "Use exact saved values or omit optional ordering and labels."
            )
        if axis == "category" and chart.category_scatter:
            omitted = [value for value in values if value not in order or not value.strip()]
            if omitted:
                raise InvalidInputError(
                    "Category scatter requires every nonblank original category in category_order. "
                    f"Missing or blank saved values: {omitted[:12]!r}."
                )
    selections = []
    for item in view.selections:
        if not any(
            (s.run_id or run.id) == source_run and s.artifact_name == source.artifact_name
            for s in item.sources
        ):
            raise InvalidInputError(
                "Each chart selection must identify its original chart CSV records"
            )
        for member in item.members:
            original = read_visualization(service, owner, research_id, member.visualization_id)
            if len(member.keys) != len(set(member.keys)) or set(member.keys) - {
                row.object_key for row in original.data.observations
            }:
                raise InvalidInputError("Linked members must belong to the saved domain view")
        bindings = []
        for binding in item.sources:
            key = binding.run_id or run.id, binding.artifact_name
            headers = source_tables[key][0] if source_tables is not None else ()
            bindings.append(binding.resolved(run.id, headers))
        selections.append(item.model_copy(update={"sources": bindings}))
    keys = [str(i) for i in range(len(rows))]
    if chart.point_key is not None:
        key_index = columns.index(chart.point_key)
        keys = [row[key_index] for row in rows]
        if any(not key.strip() for key in keys) or len(set(keys)) != len(keys):
            raise InvalidInputError("Chart point_key must contain distinct nonblank original keys")
    covered_rows = {
        index
        for item in selections
        for binding in item.sources
        if binding.run_id == source_run and binding.artifact_name == source.artifact_name
        for index in binding.row_indices
    }
    generated_ids = []
    occupied_ids = {item.id for item in selections}
    category_index = columns.index(chart.x)
    group_index = columns.index(chart.group) if chart.group else None
    use_point_key = chart.point_key is not None
    reserved_keys = set(keys) if use_point_key else set()
    labels = {}
    for index, row in enumerate(rows):
        if index in covered_rows:
            continue
        category = row[category_index]
        label_parts = [chart.category_labels.get(category, category)]
        if group_index is not None:
            group = row[group_index]
            label_parts.append(chart.group_labels.get(group, group))
        labels[index] = " · ".join(part for part in label_parts if part.strip())
    label_counts = Counter(labels.values())
    for index, key in enumerate(keys):
        if index in covered_rows:
            continue
        selection_id = key if use_point_key else f"row:{index}"
        if selection_id in occupied_ids:
            selection_id = f"row:{selection_id}"
            while selection_id in occupied_ids or selection_id in reserved_keys:
                selection_id = f"row:{selection_id}"
        occupied_ids.add(selection_id)
        generated_ids.append(selection_id)
        label = labels[index]
        if label_counts[label] > 1 or not label:
            identity = key if use_point_key else f"第 {index + 1} 行"
            label = f"{label} · {identity}" if label else identity
        selections.append(
            ViewObject(
                id=selection_id,
                label=label,
                unit="原记录" if use_point_key else "绘图记录",
                sources=[
                    ViewSource(
                        run_id=source_run,
                        artifact_name=source.artifact_name,
                        row_indices=[index],
                    )
                ],
            )
        )
    chart = chart.model_copy(update={"source": source.model_copy(update={"run_id": source_run})})
    readings = []
    if spec := chart.contributions:
        spec = spec.model_copy(update={"run_id": spec.run_id or run.id})
        chart = chart.model_copy(update={"contributions": spec})
        if (spec.run_id, spec.artifact_name) == (source_run, source.artifact_name):
            raise InvalidInputError("Use a separate table of language records for contributions.")
        table = read_comparison_table(spec.run_id, spec.artifact_name, None)
        readings, targets = resolve_contributions(spec, chart, columns, rows, table)
        by_row = {reading.plot_row: reading.groups for reading in readings}
        for item in selections:
            # A selected scenario and its member table must also travel together in a discussion.
            shares = [
                share
                for index in chart_source_rows(chart, item)
                for share in by_row.get(index, ())
            ]
            # Only a single rate has a single denominator. Keep the two sides of
            # a difference separate and never pool them into a fictitious rate.
            role_bound = any(
                source.member_role in {"denominator", "numerator"}
                and (source.run_id, source.artifact_name) == (spec.run_id, spec.artifact_name)
                for source in item.sources
            )
            if shares and role_bound:
                # Authored views persist generated bindings. Recheck those rows on
                # reopening, including the possibility of a zero numerator.
                declared = {"numerator": set(), "denominator": set()}
                for src in item.sources:
                    if src.member_role in declared and (src.run_id, src.artifact_name) == (
                        spec.run_id, spec.artifact_name
                    ):
                        declared[src.member_role].update(src.row_indices)
                eligible = set(shares[0].row_indices)
                if len(shares) != 1 or declared != {
                    "denominator": eligible, "numerator": eligible & targets
                }:
                    raise InvalidInputError(
                        "Declared roles disagree with the verified contributions."
                    )
            bind_rate = len(shares) == 1
            for share in shares:
                linked = ViewSource(
                    run_id=spec.run_id,
                    artifact_name=spec.artifact_name,
                    row_indices=share.row_indices,
                    sample_members=True,
                    member_group=spec.groups[share.group],
                    member_role="denominator" if bind_rate else None,
                    member_unit="语言",
                    glottocode_column=spec.glottocode_column,
                    language_key_column=spec.language_key_column,
                ).resolved(run.id, table.columns)
                if any(
                    s.member_role == "excluded"
                    and (s.run_id, s.artifact_name) == (spec.run_id, spec.artifact_name)
                    and not set(s.row_indices).isdisjoint(share.row_indices)
                    for s in item.sources
                ):
                    raise member_overlap(item.id, spec.artifact_name)
                if linked not in item.sources:
                    item.sources.append(linked)
                if bind_rate and not role_bound and share.positive:
                    item.sources.append(linked.model_copy(update={
                        "row_indices": [i for i in share.row_indices if i in targets],
                        "member_role": "numerator",
                        "member_group": None,
                    }))
    linked_rows, empty_members = bind_records(
        service, owner, research_id, run, chart, selections,
        collecting=collecting, staged=record_links,
    )
    return ResolvedCodeView(
        linked_rows=linked_rows,
        empty_members=empty_members,
        **{
            **view.model_dump(),
            "chart": chart,
            "contribution_readings": readings,
            "group_rates": group_rates(
                chart, columns, rows, selections,
                comparisons=key_comparisons, contributions=readings, empty_members=empty_members,
            ),
            "interval_guide": interval_guide(chart, columns, rows),
            "selections": [
                ResolvedViewObject(id=item.id, label=item.label, unit=item.unit,
                                   members=item.members, sources=item.sources)
                for item in selections
            ],
            "columns": columns,
            "rows": rows,
            "row_indices": list(range(len(rows))),
            "x_offsets": (
                _scatter_offsets(chart.x_jitter or 0, keys) if chart.category_scatter else None
            ),
            "derived_selections": bool(generated_ids) and not view.selections,
            "generated_selection_ids": generated_ids,
            "resolved_key_comparisons": key_comparisons,
        }
    )


def read_view(service, owner, research_id, run_id, name):
    from grammosaic.research.code import calculation_input, read_run

    run = read_run(service, owner, research_id, run_id)
    artifact = next((a for a in run.artifacts if a.name == name and a.view), None)
    if artifact is None:
        raise InvalidInputError("This artifact is not a validated native view")
    data, _ = calculation_input(service, owner, research_id, run_id, name)
    view = CodeView.model_validate_json(data)
    view.primary = artifact.view.primary
    return _resolve_chart(service, owner, research_id, run, view)


def chart_source_rows(chart, item):
    """The mark's plotted rows, excluding other supporting member records."""
    return list(dict.fromkeys(
        index for source in item.sources
        if source.table_key() == (chart.source.run_id, chart.source.artifact_name)
        for index in source.row_indices
    ))


def chart_mark_directory(view, query):
    """Identify selectable chart marks using the same resolved rows as the workbench."""
    chart = view.chart
    fields = list(dict.fromkeys(
        field for field in (chart.x, chart.y, chart.group, chart.lower, chart.upper) if field
    ))
    positions = [view.columns.index(field) for field in fields]
    query = query.strip().casefold()
    items = []
    for item in view.selections:
        if query and not any(query in text.casefold() for text in (item.id, item.label)):
            continue
        indices = chart_source_rows(chart, item)
        items.append({
            "id": item.id, "label": item.label, "unit": item.unit,
            "values": [[view.rows[index][pos] for pos in positions] for index in indices],
        })
    return {
        "title": view.title, "kind": chart.kind, "columns": fields,
        "x": chart.x_label or chart.x, "y": chart.y_label or chart.y,
        "source": chart.source.model_dump(), "items": items,
    }


def _view_issues(error: ValidationError) -> str:
    """Describe a repeated declaration error once, retaining every affected index."""
    groups = {}
    for issue in error.errors(include_input=False, include_context=False):
        path = issue["loc"]
        index = next((i for i, key in enumerate(path) if isinstance(key, int)), len(path))
        key = (path[:index], path[index + 1:] if index < len(path) else None, issue["msg"])
        entries = groups.setdefault(key, set())
        if index < len(path):
            entries.add(path[index])

    lines = []
    for (prefix, suffix, message), indices in groups.items():
        ranges = []
        for i in sorted(indices):
            if ranges and ranges[-1][1] + 1 == i:
                ranges[-1][1] = i
            else:
                ranges.append([i, i])
        where = ".".join(map(str, prefix))
        if ranges:
            spans = ",".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)
            where += f"[{spans}]"
        if suffix:
            where += "." + ".".join(map(str, suffix))
        lines.append(f"{where or 'View declaration'}: {message}")
    return "\n".join(lines)


def attach_views(service, owner, research_id, run, *, record_links=None):
    """Validate external generated declarations; invalid output stays inspectable."""
    from grammosaic.research.code import read_run
    from grammosaic.research.code_record_links import index_marks

    # Artifacts are ordered by name. Use the first validated requested primary
    # without rewriting its original declaration.
    primary_assigned = False
    links = []
    for artifact in run.artifacts:
        if not artifact.name.endswith(".view.json"):
            continue
        try:
            declaration = _current_file(service, run, artifact.name).read_bytes()
            try:
                view = CodeView.model_validate_json(declaration)
            except ValidationError as error:
                raise InvalidInputError(_view_issues(error)) from error
            resolved = _resolve_chart(
                service, owner, research_id, run, view, collecting=True,
                record_links=record_links,
            )
            if view.replaces:
                current = read_run(service, owner, research_id, run.id)
                _check_replacement(service, owner, research_id, current.analysis_id, view.replaces)
        except (InvalidInputError, NotFoundError, ConflictError) as error:
            artifact.view_error = str(error) or error.user_message
            continue
        summary = CodeViewSummary(
            **view.model_dump(exclude={"selections", "key_comparisons", "comparison_refs"})
        )
        summary.primary = summary.primary and not primary_assigned
        primary_assigned = primary_assigned or summary.primary
        artifact.view = summary
        links.extend(index_marks(run.id, artifact.name, resolved))
    return links


def _plot_support(view, item):
    from grammosaic.research.chart_reading import plotted_support

    indices = chart_source_rows(view.chart, item)
    if len(indices) != 1:
        return {}
    return plotted_support(view, indices[0])


def read_visual_selection(service, owner, research_id, run_id, name, selection_ids):
    from grammosaic.research.code import calculation_input, read_run

    run = read_run(service, owner, research_id, run_id)
    if not any(item.name == name and item.view for item in run.artifacts):
        raise InvalidInputError("This artifact is not a validated interactive view")
    data, _ = calculation_input(service, owner, research_id, run_id, name)
    view = CodeView.model_validate_json(data)
    digests = {}
    plot = None
    by_id = {item.id: item for item in view.selections}
    has_support = view.key_comparisons or view.comparison_refs or any(
        src.member_role for i in selection_ids if i in by_id for src in by_id[i].sources
    )
    if (
        has_support or view.chart.contributions or view.chart.member_links
        or has_calculation_links(run, view.chart.source)
        or any(i not in by_id for i in selection_ids)
    ):
        view = _resolve_chart(service, owner, research_id, run, view, selection_digests=digests)
        source = view.chart.source
        plot = (source.run_id, source.artifact_name), view.columns, view.rows
        by_id = {item.id: item for item in view.selections}
    if len(set(selection_ids)) != len(selection_ids) or any(i not in by_id for i in selection_ids):
        raise ConflictError("所选对象不属于这份原视图，请重新选择。")
    objects = [by_id[i] for i in selection_ids]
    tables = _read_sources(service, owner, research_id, run, objects, digests=digests, plot=plot)
    items = []
    for item in objects:
        sources = []
        for source in item.sources:
            reference = source.reference(run.id)
            key = source.upload if isinstance(source, UploadSource) else (
                reference.run_id, reference.artifact_name
            )
            columns, rows = tables[key]
            binding = (
                source if isinstance(source, UploadSource) else source.resolved(run.id, columns)
            )
            sources.append(
                VisualSourceSnapshot(
                    **binding.model_dump(include=set(MemberBinding.model_fields)),
                    reference=reference,
                    sha256=digests[key],
                    selection=CodeTableSelection(
                        columns=columns,
                        row_indices=source.row_indices,
                        rows=[rows[index] for index in source.row_indices],
                    ),
                )
            )
        items.append(
            VisualObjectSnapshot(
                id=item.id, label=item.label, unit=item.unit, sources=sources, members=item.members,
                linked_rows=view.linked_rows.get(item.id, [])
                if isinstance(view, ResolvedCodeView) else [],
                empty_members=view.empty_members.get(item.id, [])
                if isinstance(view, ResolvedCodeView) else [],
                support=_plot_support(view, item) if isinstance(view, ResolvedCodeView) else {},
            )
        )
    encoding = view.chart.model_dump(
        mode="json",
        exclude_none=True,
        include={
            "kind",
            "source",
            "x",
            "y",
            "x_label",
            "y_label",
            "x_scale",
            "row_unit",
            "numerator_columns",
            "denominator_columns",
            "contributions",
            "measure",
            "group",
            "lower",
            "upper",
        },
    )
    encoding["source"]["run_id"] = encoding["source"].get("run_id") or run.id
    for column, labels in ((view.chart.x, "category_labels"), (view.chart.group, "group_labels")):
        originals = getattr(view.chart, labels)
        table = tables.get((encoding["source"]["run_id"], view.chart.source.artifact_name))
        if originals and table and column in table[0]:
            index = table[0].index(column)
            encoding[labels] = {
                row[index]: originals[row[index]]
                for row in table[1].values()
                if row[index] in originals
            }
    return CodeVisualSelection(
        title=view.title, encoding=encoding, items=items,
        source_sha256=digests.get((encoding["source"]["run_id"], view.chart.source.artifact_name)),
    )


CodeViewSummary.model_rebuild()


class MemberRecord(ChartTable):
    sha256: str
    row_index: int
    member_unit: str | None
    language_key: str | None
    society_key: str | None
    member_roles: list[str]
    columns: list[str]
    values: list[str]


def read_member_records(service, owner, research_id, reference):
    """Preserve original row identities, even for multiple pairings of one object."""
    if not reference.selection_ids:
        raise InvalidInputError("Select the original chart marks first.")
    selection = read_visual_selection(
        service,
        owner,
        research_id,
        reference.run_id,
        reference.artifact_name,
        reference.selection_ids,
    )
    focus = reference.member_focus
    selection.verify_focus(focus)
    selected = set(focus.row_indices) if focus else None
    records = {}
    for mark in selection.items:
        for source in mark.sources:
            if not source.sample_members or (source.member_role == "excluded") != bool(
                focus and focus.role == "excluded"
            ):
                continue
            table = source.table_key()
            if focus and table != focus.table_key():
                continue
            data = source.selection
            language, society = (
                data.columns.index(col) if col else None
                for col in (source.language_key_column, source.society_key_column)
            )
            for i, row in zip(data.row_indices, data.rows, strict=True):
                if selected is not None and i not in selected:
                    continue
                identity = (table, source.member_unit, i)
                record = MemberRecord(
                    **table_fields(table),
                    sha256=source.sha256,
                    member_unit=source.member_unit,
                    row_index=i,
                    columns=data.columns,
                    values=row,
                    language_key=row[language]
                    if language is not None and language < len(row)
                    else None,
                    society_key=row[society]
                    if society is not None and society < len(row)
                    else None,
                    member_roles=[],
                )
                saved = records.setdefault(identity, record)
                if (saved.language_key, saved.society_key) != (
                    record.language_key,
                    record.society_key,
                ):
                    raise ConflictError("同一记录有不同的对象键，请核对图中成员。")
                role = source.member_role or "records"
                if role not in saved.member_roles:
                    saved.member_roles.append(role)
    if focus:
        ordered = {r.row_index: r for r in records.values()}
        return [ordered[i] for i in focus.row_indices]
    return list(records.values())
