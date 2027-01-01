"""Small, isolated, research-owned code operations and their original artifacts."""

import csv
import hashlib
import io
import json
import logging
import math
import mimetypes
import os
import shlex
import signal
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import CancelledError
from contextlib import contextmanager, nullcontext, suppress
from itertools import islice
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

import research_methods
from pydantic import Field, StringConstraints, ValidationError, model_validator
from research_methods.blind_prediction import PredictionStudy
from sqlalchemy import JSON, func, select, text

from grammosaic.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    StaleVersionError,
    diagnostic,
)
from grammosaic.platform.contracts import Model
from grammosaic.platform.time import utc_now_iso
from grammosaic.research import (
    code_basis,
    code_cases,
    code_completion,
    code_dependencies,
    code_images,
    code_jobs,
    code_progress,
    project_execution,
)
from grammosaic.research.artifact_csv import csv_records
from grammosaic.research.code_cases import CalculationCase, CaseKey, CaseOutcome
from grammosaic.research.code_inputs import (
    CodeFileInput,
    CodeValueInput,
    FrozenRunInput,
    ResolvedCodeFile,
    resolve_files,
    value_manifest,
)
from grammosaic.research.code_results import ScienceSummary
from grammosaic.research.code_scheduling import cancel_after_commit
from grammosaic.research.code_views import CodeViewSummary
from grammosaic.research.code_workspace import (
    WorkspaceSnapshot,
    resolve_snapshot,
    script_path,
    write_script,
)
from grammosaic.research.execution_timing import ExecutionTiming
from grammosaic.research.knowledge import borrowing
from grammosaic.research.naming import UNTITLED, display_title
from grammosaic.research.objects import ChoiceOrigin, Operation
from grammosaic.research.operation_basis import OperationBasis, record_operation, resolve_basis
from grammosaic.research.private_files import private_directory, remove_tree, writing
from grammosaic.research.project_execution import ProjectCommand
from grammosaic.storage.workspace import (
    CodeExitRow,
    CodeRunRow,
    CodeWorkingRunRow,
    EventRow,
    ReceiptRecord,
    RevisionRecord,
    TaskRow,
)

ChoiceText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class CodeScienceChoices(Model):
    """Author-declared choices for inspecting the actual calculation."""

    calculation_inputs: list[code_basis.CalculationInput] | None = Field(
        default=None, exclude_if=lambda v: not v,
        description="Only known input-to-output uses. Available files alone do not establish use."
    )
    estimand: ChoiceText = Field(description="Actual quantity, comparison, and observation unit.")
    sample_selection: ChoiceText = Field(
        description="Actual population, inclusion and exclusion rules, and analytical thresholds."
    )
    weighting: ChoiceText = Field(description="Actual weighting, including equal weights if used.")
    method: ChoiceText = Field(
        description="Actual estimator and consequential settings, including missing-data handling."
    )
    randomness: ChoiceText | None = Field(
        default=None,
        description="Random generator, seeds and split identities actually used, if applicable.",
    )
    rationale: ChoiceText | None = Field(
        default=None, description="Why these choices fit. For a consequential aggregation, state "
        "what each resulting record represents and which distinctions it preserves or loses."
    )


FOREGROUND_WAIT_SECONDS = 30
MAX_MOUNTED_FILES = 30
MAX_INPUT_REFERENCES = 100


class CodeSettings(Model):
    operation_basis: OperationBasis | None = None
    analysis_id: str | None = None
    operation_id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    language: Literal["python", "r"]
    workspace_snapshot: WorkspaceSnapshot | None = None
    project: ProjectCommand | None = None
    inherit_inputs_from_run_id: str | None = Field(default=None, min_length=1)
    fresh_inputs: bool = False
    repeat_run_id: str | None = Field(default=None, min_length=1)
    inputs: dict = Field(default_factory=dict)
    files: list[CodeFileInput] = Field(default_factory=list, max_length=MAX_MOUNTED_FILES)
    source_refs: list[dict] = Field(default_factory=list, max_length=MAX_INPUT_REFERENCES)
    assessment: PredictionStudy | None = None
    cases: list[CalculationCase] = Field(
        default_factory=list,
        description="Variants sharing a single isolated interpreter and common frozen inputs. "
        "Define run_case(parameters, seed, output) once. Use each seed explicitly and save "
        "results under output (Python Path or R directory). Refer to key/filename. "
        "Exceptions leave other cases runnable. Incompatible with fold assessment.",
    )
    case_keys: list[CaseKey] | None = Field(
        default=None, min_length=1,
        description="With repeat_run_id only, rerun these exact saved variants in original order.",
    )
    science_choices: CodeScienceChoices | None = Field(
        default=None,
        description="Author-declared scientific choices for this execution. Null means undeclared.",
    )
    background: bool = False
    timeout_seconds: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def unique_file_names(self):
        if len({item.name for item in self.files}) != len(self.files):
            raise ValueError("Code input file names must be unique")
        if len({item.key for item in self.cases}) != len(self.cases):
            raise ValueError("Case keys must be unique")
        if self.cases and self.assessment:
            raise ValueError("Masked validation requires independent training and test processes")
        if self.project and (self.cases or self.assessment):
            raise ValueError("Project commands cannot use case or masked assessment workers.")
        if self.case_keys and (
            not self.repeat_run_id or len(self.case_keys) != len(set(self.case_keys))
        ):
            raise ValueError("Use distinct case_keys with repeat_run_id")
        return self


class CodeCommand(CodeSettings):
    code: str | None = Field(default=None, min_length=1, max_length=100_000)

    @model_validator(mode="after")
    def select_source(self):
        if self.repeat_run_id:
            if any(
                (
                    self.code,
                    self.workspace_snapshot,
                    self.project,
                    self.fresh_inputs,
                    self.inputs,
                    self.files,
                    self.inherit_inputs_from_run_id,
                    self.source_refs,
                    self.science_choices,
                    self.assessment,
                    self.cases,
                )
            ):
                raise ValueError(
                    "An exact repeat takes the original program and inputs without changes."
                )
            return self
        if self.fresh_inputs and self.inherit_inputs_from_run_id:
            raise ValueError("Choose fresh inputs or an input run, not both.")
        if sum(v is not None for v in (self.code, self.workspace_snapshot, self.project)) != 1:
            raise ValueError("Supply one inline script, workspace snapshot or project command")
        if self.workspace_snapshot:
            python_entry = self.workspace_snapshot.entry.lower().endswith(".py")
            if python_entry != (self.language == "python"):
                raise ValueError("The entry file and execution language must agree")
        return self


RecoveryState = Literal["reconnected", "completed_offline", "checkpoint", "rerun_required"]


class RecoveryFile(Model):
    """A verified recovery input, with no artifact URL or scientific identity."""

    name: str
    size: int
    sha256: str
    checkpoint: bool = False


class CodeArtifact(Model):
    name: str
    media_type: str
    size: int
    sha256: str
    url: str
    view: CodeViewSummary | None = None
    science: ScienceSummary | None = Field(default=None, exclude_if=lambda v: v is None)
    view_error: str | None = None
    pairing_counts: dict[str, int] | None = None
    unresolved_row_links: list[code_basis.UnresolvedRowLink] | None = Field(
        default=None, exclude_if=lambda v: not v
    )
    session_link_count: int | None = Field(default=None, ge=1, exclude_if=lambda v: v is None)
    origin: Literal["execution", "authored_view"] = "execution"
    created_at: str | None = None


class ArtifactIdentity(Model):
    run_id: str = Field(min_length=1)
    name: str = Field(min_length=1)


class ArtifactReplacement(ArtifactIdentity):
    reason: ChoiceText

    def read(self):
        return {"tool": "code.artifact", "arguments": {"run_id": self.run_id, "name": self.name}}


class ReplaceArtifact(Operation):
    original: ArtifactIdentity
    replacement: ArtifactReplacement


class CodeRun(CodeSettings):
    project_members: dict[str, str | None] = Field(default_factory=dict, exclude_if=lambda v: not v)
    timing: ExecutionTiming = Field(default_factory=ExecutionTiming)
    progress: code_progress.RunProgress | None = Field(default=None, exclude_if=lambda v: v is None)
    dependency_ids: list[str] = Field(default_factory=list)
    case_results: list[CaseOutcome] = Field(default_factory=list)
    recovery_files: list[RecoveryFile] = Field(
        default_factory=list, exclude_if=lambda files: not files
    )
    auto_background: bool = False
    code: str
    resolved_operation_basis: dict = Field(default_factory=dict)
    execution_origin: ChoiceOrigin | None = None
    id: str
    research_id: str
    status: code_basis.RunStatus
    created_at: str
    queued_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    interrupted_at: Literal["preparation", "queued", "running"] | None = None
    recovery_state: RecoveryState | None = Field(default=None, exclude_if=lambda v: v is None)
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    error: str | None = None
    environment: dict = Field(default_factory=dict)
    artifacts: list[CodeArtifact] = Field(default_factory=list)
    resolved_files: list[ResolvedCodeFile] = Field(default_factory=list)
    input_manifest: list[CodeValueInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def describe_values(self):
        self.input_manifest = value_manifest(self.inputs)
        return self


class CodeOutputLink(Model):
    """A declared input bound to a published file. Row selections stay in the execution."""

    name: str
    output: str
    source_rows_column: str | None = Field(default=None, exclude_if=lambda v: v is None)
    rowwise: bool | None = Field(default=None, exclude_if=lambda v: v is None)


class CodeRunSummary(Model):
    """Workspace inventory; original command and execution details are read on demand."""

    id: str
    research_id: str
    analysis_id: str | None = None
    operation_id: str
    title: str
    language: Literal["python", "r"]
    status: code_basis.RunStatus
    background: bool | None = None
    auto_background: bool | None = None
    interrupted_at: Literal["preparation", "queued", "running"] | None = None
    recovery_state: RecoveryState | None = Field(default=None, exclude_if=lambda v: v is None)
    recovery_file_count: int | None = None
    created_at: str
    queued_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    error: str | None = None
    artifacts: list[CodeArtifact] = Field(default_factory=list)
    output_links: list[CodeOutputLink] = Field(default_factory=list, exclude_if=lambda v: not v)
    case_results: list[CaseOutcome] | None = None
    dependency_ids: list[str] | None = None
    progress: code_progress.RunProgress | None = Field(default=None, exclude_if=lambda v: v is None)


def _root(service, research_id, identity):
    return private_directory(service.config.runtime_root, "code-runs", research_id) / identity


def _row(session, research_id, identity):
    row = session.get(CodeRunRow, identity)
    if row is None or row.research_id != research_id:
        raise NotFoundError("本研究中没有该代码运行")
    return row


def validate_reading(
    session, research_id, run_id, artifact_name=None, row_indices=None, selection_ids=None,
    *, member_focus=None,
):
    row = _row(session, research_id, run_id)
    _validate_artifact_location(row, artifact_name, row_indices, selection_ids)
    if member_focus is not None:
        # Saving a reading position needs only the two file identities. Exact
        # membership is checked against the saved marks when evidence is frozen.
        if upload := member_focus.get("upload"):
            from grammosaic.storage.workspace import ResearchRecord

            files = session.get(ResearchRecord, research_id).payload.get("files", [])
            if not any(
                f["id"] == upload["file_id"] and f["sha256"] == upload["sha256"]
                and f["filename"] == upload["filename"] for f in files
            ):
                raise NotFoundError("本研究中没有该版本的上传原表。")
            return
        source_id = member_focus["run_id"]
        source = row if source_id == run_id else _row(session, research_id, source_id)
        _validate_artifact_location(
            source, member_focus["artifact_name"], member_focus["row_indices"], None
        )


def _validate_artifact_location(row, artifact_name, row_indices, selection_ids):
    if artifact_name is not None and not any(
        item["name"] == artifact_name for item in row.payload.get("artifacts", [])
    ):
        raise NotFoundError("Artifact unavailable")
    if row_indices is not None and not artifact_name.lower().endswith(".csv"):
        raise InvalidInputError("所选记录只能指向原 CSV 数表。")
    if selection_ids is not None and not any(
        item["name"] == artifact_name and item.get("view")
        for item in row.payload.get("artifacts", [])
    ):
        raise InvalidInputError("所选图形对象只能指向已保存的交互视图。")


_INTERNAL_FIELDS = {
    "chart_operations", "task_context", "delivery_context", "continuation_task_id",
    "background_notice", "artifact_replacements", "waiting_sha256",
}


def _output(record, payload):
    """Project actual ownership once; persisted command fields retain retry identity."""
    from grammosaic.research.analyses import owner_of

    return CodeRun.model_validate(
        {
            **{key: value for key, value in payload.items() if key not in _INTERNAL_FIELDS},
            "analysis_id": owner_of(record, "code_run_ids", payload["id"]),
        }
    )


def list_runs(service, owner, research_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        from grammosaic.research.analyses import owner_of

        # Select only inventory fields in SQL: loading the JSON payload would also
        # decode every original input dataset on each workspace refresh.
        fields = [
            name for name in CodeRunSummary.model_fields
            if name not in {"analysis_id", "progress", "output_links", "recovery_file_count"}
        ]
        rows = session.execute(
            select(
                *(CodeRunRow.payload[name].label(name) for name in fields),
                func.json_array_length(CodeRunRow.payload["recovery_files"]).label(
                    "recovery_file_count"
                ),
                code_basis.array_fields(CodeRunRow, "resolved_files", {"name": "name"}),
                code_basis.array_fields(
                    CodeRunRow,
                    "science_choices.calculation_inputs",
                    {name: name for name in CodeOutputLink.model_fields},
                ).label("declarations"),
                CodeExitRow.run_id.label("sealed"),
            ).outerjoin(CodeExitRow, CodeExitRow.run_id == CodeRunRow.id)
            .where(CodeRunRow.research_id == research_id)
        ).mappings()
        result = []
        for row in rows:
            values = dict(row)
            sealed = values.pop("sealed")
            mounts = values.pop("resolved_files")
            declarations = values.pop("declarations")
            if declarations:
                projected = {
                    **values,
                    "resolved_files": mounts,
                    "science_choices": {"calculation_inputs": declarations},
                }
                values["output_links"] = [
                    use for _, use in code_basis.bound_inputs(projected)
                    if use["output"] != "stdout"
                ]
            values["analysis_id"] = owner_of(record, "code_run_ids", row["id"])
            summary = CodeRunSummary.model_validate(values)
            result.append(code_progress.update(service, summary, sealed=bool(sealed)))
        return result


def pairing_directory(service, owner, research_id):
    (
        "Read only the small frozen summaries of current pairing tables, "
        "without loading observations."
    )
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        rows = session.execute(text("""
            SELECT r.id, json_extract(r.payload,'$.title'), """
            """json_extract(r.payload,'$.science_choices.sample_selection'),
                   json_extract(a.value,'$.name') AS name,
                   json_extract(a.value,'$.pairing_counts') AS counts
            FROM workspace_code_runs r, json_each(r.payload,'$.artifacts') a
            WHERE r.research_id=:research AND json_extract(r.payload,'$.status')='succeeded'
              AND json_type(a.value,'$.pairing_counts')='object'
        """), {"research": research_id}).all()
        if not rows:
            return []
        replaced = artifact_replacements(service, owner, research_id, session=session)
        return [
            {"run_id": rid, "artifact_name": name, "title": title,
             "sample_selection": selection, "counts": json.loads(counts)}
            for rid, title, selection, name, counts in rows if (rid, name) not in replaced
        ]


def read_run_fields(
    service, owner, research_id, run_id, *fields, include_stdout_flag=False, array_fields=None
):
    """Read selected frozen fields without decoding other inputs, logs or artifacts."""
    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        columns = [CodeRunRow.payload[key].label(key) for key in fields]
        columns.extend(
            code_basis.array_fields(CodeRunRow, key, selection)
            for key, selection in (array_fields or {}).items()
        )
        if include_stdout_flag:
            columns.append((CodeRunRow.payload["stdout"].as_string() != "").label("has_stdout"))
        result = session.execute(
            select(*columns).where(
                CodeRunRow.research_id == research_id, CodeRunRow.id == run_id
            )
        ).mappings().one_or_none()
        if result is None:
            raise NotFoundError("本研究中没有该代码运行")
        return dict(result)


def working_copy_source(service, owner, research_id, entry, analysis_id=None):
    """Resolve the working continuation, independently of the file's historical origin."""
    from grammosaic.research.code_workspace import head_identity

    head = head_identity(service, owner, research_id, entry)
    return revision_source(service, owner, research_id, head, analysis_id)


def revision_source(service, owner, research_id, head, analysis_id=None):
    """Resolve a specific owned revision without looking up the latest file again."""
    entry = head["name"]
    bindings = {b["analysis_id"]: b["run_id"] for b in head["working_runs"]}
    if analysis_id is None and bindings:
        if len(bindings) > 1:
            raise InvalidInputError(
                "Several analyses use this revision. Choose analysis_id from "
                "code.workspace(action='read') or fork the intended run in its own folder."
            )
        analysis_id = next(iter(bindings))
    origin = bindings.get(analysis_id) if bindings else head["source_run_id"]
    helpers = {}
    # A new analysis using an existing file inherits no other analysis's inputs.
    if helper_origin := origin or head["source_run_id"]:
        saved = read_run_fields(service, owner, research_id, helper_origin, "workspace_snapshot")
        if snapshot := saved["workspace_snapshot"]:
            helpers = dict(snapshot["files"])
            helpers.pop(snapshot["entry"])
            if entry in helpers:
                raise InvalidInputError(
                    "The entry name collides with an inherited helper. "
                    "Choose a different working filename."
                )
    try:
        selected = WorkspaceSnapshot(entry=entry, files={entry: head["revision"], **helpers})
    except ValidationError as error:
        raise InvalidInputError(
            "The inherited script paths conflict. Select an explicit workspace snapshot."
        ) from error
    return selected, origin, analysis_id, bool(bindings and not origin)


def read_run(service, owner, research_id, run_id):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        run = _output(record, _row(session, research_id, run_id).payload)
        sealed = run.status == "running" and session.get(CodeExitRow, run_id) is not None
        return code_progress.update(service, run, sealed=sealed)


def _follow_replacement(original, replacement, lookup):
    seen = {original}
    while True:
        target = (replacement.run_id, replacement.name)
        if target in seen:
            raise ConflictError("Circular code artifact replacement")
        seen.add(target)
        following = lookup(target)
        if following is None:
            return replacement
        replacement = following


def artifact_replacements(service, owner, research_id, run_ids=None, *, session=None):
    """Resolve saved supersession without loading execution inputs or output files."""
    payload = CodeRunRow.payload
    statement = select(
        CodeRunRow.id, func.json_extract(payload, "$.artifact_replacements", type_=JSON)
    ).where(
        CodeRunRow.research_id == research_id,
        func.json_type(payload, "$.artifact_replacements") == "object",
    )
    context = service.database.session() if session is None else nullcontext(session)
    with context as session:
        service.require_owner(session, owner, research_id)
        declared = {
            (run_id, name): ArtifactReplacement.model_validate(value)
            for run_id, replacements in session.execute(statement)
            for name, value in replacements.items()
        }
        selected = set(run_ids) if run_ids is not None else None
        available = {}
        result = {}
        for original, first in declared.items():
            if selected is not None and original[0] not in selected:
                continue
            replacement = _follow_replacement(original, first, declared.get)
            if replacement.run_id not in available:
                artifacts = session.scalar(
                    select(func.json_extract(payload, "$.artifacts", type_=JSON)).where(
                        CodeRunRow.id == replacement.run_id,
                        CodeRunRow.research_id == research_id,
                        payload["status"].as_string() == "succeeded",
                    )
                )
                available[replacement.run_id] = {item["name"] for item in artifacts or []}
            if replacement.name not in available[replacement.run_id]:
                raise ConflictError("Replacement code artifact is unavailable in this research")
            result[original] = replacement
        return result


def replace_artifact(service, owner, research_id, command, *, task_context=None):
    from grammosaic.research.operation_receipts import read_receipt, request_digest, scoped_result

    digest = request_digest(
        "code_artifact_replace",
        research_id,
        command.original.run_id,
        command.model_dump(mode="json"),
    )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        research = service.owned(session, owner, research_id)
        service.check_task(session, research_id, task_context)
        receipt = read_receipt(session, owner, command.operation_id, digest)
        if receipt is not None:
            return receipt

        def artifact_row(run_id, name):
            row = _row(session, research_id, run_id)
            if row.payload["status"] != "succeeded":
                raise InvalidInputError("替代关系两端必须是成功完成的代码运行。")
            if not any(item["name"] == name for item in row.payload.get("artifacts", [])):
                raise NotFoundError("本研究中没有该代码产物。")
            return row

        def next_replacement(identity):
            run_id, name = identity
            value = artifact_row(run_id, name).payload.get("artifact_replacements", {}).get(name)
            return ArtifactReplacement.model_validate(value) if value is not None else None

        original = command.original
        row = artifact_row(original.run_id, original.name)
        replacements = row.payload.get("artifact_replacements", {})
        replacement = command.replacement.model_dump(mode="json")
        if original.name in replacements and replacements[original.name] != replacement:
            raise ConflictError("该产物已被替代。请从当前采用的产物登记下一次替代。")
        adopted = _follow_replacement(
            (original.run_id, original.name), command.replacement, next_replacement
        )
        row.payload = {
            **row.payload,
            "artifact_replacements": {**replacements, original.name: replacement},
        }
        result = {
            "original": original.model_dump(mode="json"),
            "superseded_by": adopted.model_dump(mode="json"),
            "adopted_read": adopted.read(),
        }
        if any(a.get("pairing_counts") is not None and a["name"] == original.name
               for a in row.payload.get("artifacts", [])):
            # Direct immutable inputs only: reading a table does not prove that every
            # output of a multi-input run used every row or changed scientifically.
            result["prior_table_readers"] = [
                dict(item) for item in session.execute(text("""
                    SELECT r.id AS run_id, json_extract(r.payload,'$.title') AS title
                    FROM workspace_code_runs r
                    WHERE r.research_id=:research AND EXISTS (
                        SELECT 1 FROM json_each(r.payload,'$.files') f
                        WHERE json_extract(f.value,'$.kind')='artifact'
                          AND json_extract(f.value,'$.run_id')=:run
                          AND json_extract(f.value,'$.artifact_name')=:name)
                """), {
                    "research": research_id, "run": original.run_id, "name": original.name
                }).mappings()
            ]
            result["prior_table_figures"] = [
                dict(item) for item in session.execute(text("""
                    SELECT r.id AS run_id, json_extract(a.value,'$.name') AS artifact_name,
                           json_extract(a.value,'$.view.title') AS title
                    FROM workspace_code_runs r, json_each(r.payload,'$.artifacts') a
                    WHERE r.research_id=:research AND
                          coalesce(json_extract(a.value,'$.view.chart.source.run_id'),r.id)=:run AND
                          json_extract(a.value,'$.view.chart.source.artifact_name')=:name
                """), {
                    "research": research_id, "run": original.run_id, "name": original.name
                }).mappings()
            ]
        session.add(
            ReceiptRecord(
                owner_id=owner,
                operation_id=command.operation_id,
                request_hash=digest,
                result=scoped_result(research_id, result),
            )
        )
        research.updated_at = utc_now_iso()
        session.commit()
        return result


def stop(service, owner, research_id, run_id, *, task_context=None):
    release_group = False
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        service.require_owner(session, owner, research_id)
        row = _row(session, research_id, run_id)
        if task_context is not None:
            from grammosaic.errors import InvalidAuthorizationError
            from grammosaic.research.background_work import _change_query, responsible_turn
            from grammosaic.research.mandates import check_operation

            task = service.check_task(session, research_id, task_context)
            check_operation(session, task, {"edit"})
            if row.payload.get("background"):
                authorized = session.scalar(
                    _change_query(session, task).where(CodeRunRow.id == run_id).exists().select()
                )
            else:
                context = responsible_turn(row.payload) or {}
                authorized = (
                    context.get("task_id") == task.id
                    and context.get("generation") == task.generation
                )
            if not authorized:
                raise InvalidAuthorizationError(
                    "Only stop runs belonging to this work. For an explicit withdrawal in a "
                    "follow-up use finish.delivery_change.stop_run_ids."
                )
        payload = dict(row.payload)
        if payload["status"] in {"queued", "running"}:
            cancel_after_commit(session, service, row)
            release_group = payload.get("background") and payload.get("task_context")
            payload["status"] = "stopped"
            payload["error"] = "助手已停止这项计算。" if task_context else "研究者已停止这项计算。"
            payload["finished_at"] = utc_now_iso()
            row.payload = payload
            _record_code_work(session, row)
        session.commit()
    if release_group and (stopped := getattr(service, "code_stopped", None)):
        stopped(owner, research_id)
    return read_run(service, owner, research_id, run_id)


def _runtime_mounts(executables):
    """Shared interpreter binaries. Neither an input directory nor a writable host path."""
    from .code_environment import TMPFS_LIMIT_BYTES

    args = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    args += [
        "--proc", "/proc", "--dev", "/dev", "--size", str(TMPFS_LIMIT_BYTES), "--tmpfs", "/tmp",
    ]
    for directory in ("/usr", "/bin", "/lib", "/lib64"):
        if Path(directory).exists():
            args += ["--ro-bind", directory, directory]
    if "r" in executables:
        # R's Sys.which uses /usr/bin/which, whose Debian alternatives link
        # leaves /usr. Expose only its executable target, not host /etc.
        which = Path("/usr/bin/which")
        if which.is_symlink():
            target = which.readlink()
            if not target.is_absolute():
                target = which.parent / target
            args += ["--ro-bind", str(which.resolve()), str(target)]
    prefixes = []
    if "python" in executables:
        prefixes.extend([Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve()])
    if "r" in executables:
        prefixes.append(Path(executables["r"]).parent.parent)
    for directory in dict.fromkeys(prefixes):
        if not directory.is_relative_to("/usr"):
            args += ["--ro-bind", str(directory), str(directory)]
    return args


def _sandbox(root, language, timeout_seconds=None, entry=None, *, grouped=False, project=None):
    from .code_environment import (
        CITATION_MODULE,
        FILE_LIMIT_BYTES,
        R_COMPONENTS,
        SANDBOX_TIMEZONE,
        interpreters,
    )

    executables = interpreters()
    if language not in executables:
        raise InvalidInputError("The maintained R runtime is unavailable")
    executable = executables[language]
    if not project:
        executables = {language: executable}
    args = _runtime_mounts(executables)
    bins = dict.fromkeys(str(Path(e).parent) for e in executables.values())
    package = Path(__file__).resolve().parents[1]
    args += ["--ro-bind", str(package), str(package)]
    methods_package = Path(research_methods.__file__).resolve().parent
    args += ["--ro-bind", str(methods_package), str(methods_package)]
    import_dirs = [str(package.parent), str(methods_package.parent)]
    if "python" in executables:
        args += ["--ro-bind", str(CITATION_MODULE), "/opt/sources/research_data/citations.py"]
        import_dirs.append("/opt/sources")
    if "r" in executables:
        prefix = Path(executables["r"]).parent.parent
        for variable, directory in (("PROJ_DATA", "proj"), ("GDAL_DATA", "gdal")):
            resource = prefix / "share" / directory
            if resource.is_dir():
                args += ["--setenv", variable, str(resource)]
        roots = {"grammosaic": package, "research_methods": methods_package}
        for variable, location in R_COMPONENTS.items():
            library, relative = location.split("/", 1)
            args += ["--setenv", variable, str(roots[library] / relative)]
    args += [
        "--bind",
        str(root / "work"),
        "/work",
        "--ro-bind",
        str(root / "input.json"),
        "/work/input.json",
        "--ro-bind",
        str(root / "script"),
        "/work/script",
        "--ro-bind",
        str(root / "files"),
        "/work/files",
        "--ro-bind",
        str(root / "files.json"),
        "/work/files.json",
        "--chdir",
        str(Path("/work/project") / project.cwd) if project else "/work",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        ":".join([*bins, "/usr/bin", "/bin"]),
        "--setenv",
        "LANG",
        "C.UTF-8",
        # The host's /etc/localtime is deliberately outside the sandbox.
        "--setenv",
        "TZ",
        SANDBOX_TIMEZONE,
        "--setenv",
        "MPLCONFIGDIR",
        "/tmp/matplotlib",
        "--setenv",
        "OPENBLAS_NUM_THREADS",
        "1",
        "--setenv",
        "OMP_NUM_THREADS",
        "1",
        "--setenv",
        "MKL_NUM_THREADS",
        "1",
        "--setenv",
        "NUMEXPR_NUM_THREADS",
        "1",
    ]
    scripts = root / "scripts"
    entry_path = f"/work/scripts/{script_path(entry)}" if entry is not None else "/work/script"
    if entry is not None:
        args += ["--ro-bind", str(scripts), "/work/scripts"]
    if grouped:
        args += ["--ro-bind", str(root / "cases.json"), "/work/cases.json"]
    if project:
        args += [
            "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            "--setenv", "PYTHONPATH", ":".join(import_dirs),
        ]
    args += [
        "--",
        "/usr/bin/prlimit",
        f"--fsize={FILE_LIMIT_BYTES}",
        "--nofile=1024",
        *([f"--cpu={timeout_seconds}"] if timeout_seconds is not None else []),
        "--",
    ]
    if project:
        # The project's argv is data until *after* both option terminators.
        # Only the fixed runtime executable may reach the host inventory.
        return [*args, *project.argv], executable
    args.append(executable)
    if language == "python":
        # Use this release's packages, including editable development installs;
        # only the package directories above are exposed to the calculation.
        if entry is not None:
            import_dirs.append("/work/scripts")
        bootstrap = (
            "import sys, runpy; "
            f"sys.path[:0] = {import_dirs!r}; "
            f"scope = runpy.run_path({entry_path!r}, run_name='__main__')"
        )
        if grouped:
            bootstrap += (
                "; from grammosaic.research.case_worker import execute; execute(scope['run_case'])"
            )
        args += ["-I", "-u", "-c", bootstrap]
    else:
        args += ["--vanilla"]
        if grouped:
            args.append(str(package / "research/case_worker.R"))
        args.append(entry_path)
    return args, executable


def _kill(process):
    if process is not None and process.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def _record_code_work(session, run_row):
    from grammosaic.research.background_work import responsible_turn

    run = run_row.payload
    context = responsible_turn(run)
    if context is None:
        return
    task = session.get(TaskRow, context["task_id"])
    if task and context["generation"] >= task.payload.get(
        "withdrawn_from_generation", context["generation"] + 1
    ):
        raise StaleVersionError("原消息已撤回，后台计算已停止。")
    if (
        task is None
        or task.research_id != run_row.research_id
        or task.generation != context["generation"]
    ):
        return
    session.add(
        EventRow(
            task_id=task.id,
            generation=task.generation,
            payload={
                "kind": "code_work",
                "at": utc_now_iso(),
                "data": {
                    "run_id": run_row.id, "status": run["status"],
                    "background": bool(run.get("background")), "title": run["title"],
                    **({"recovery_state": run["recovery_state"]}
                       if run.get("recovery_state") else {}),
                },
            },
        )
    )


def _execution_source(service, owner, research_id, command):
    """Resolve immutable source and data bindings before registering a run."""
    fields = command.model_dump()
    scripts = {}
    origin = command.inherit_inputs_from_run_id
    snapshot = command.workspace_snapshot
    if command.project:
        fields["code"] = shlex.join(command.project.argv)
    if command.repeat_run_id:
        from grammosaic.research.code_environment import repeat_basis, verify_script_paths

        origin = command.repeat_run_id
        original = read_run_fields(
            service,
            owner,
            research_id,
            origin,
            "language",
            "workspace_snapshot",
            "project",
            "code",
            "science_choices",
            "cases",
            "status",
            "interrupted_at",
            "environment",
            "timeout_seconds",
            "started_at",
        )
        if original["language"] != command.language:
            raise InvalidInputError("Repeat a saved run in its original language.")
        if original["status"] in {"running", "queued"}:
            raise ConflictError("This calculation is still active.")
        env = original["environment"] or {}
        if not env.get("invocation_sha256") or (
            original["interrupted_at"] != "queued"
            and (not env.get("runtime_sha256") or not original["started_at"])
        ):
            raise InvalidInputError(
                "Preparation did not finish. There is no verified execution to repeat. "
                "Run the saved script as a new calculation with its original inputs."
            )
        saved = repeat_basis(service, owner, research_id, origin)
        verify_script_paths(saved["invocation"])
        cases = original["cases"] or []
        if command.case_keys:
            cases = [item for item in cases if item["key"] in command.case_keys]
            if len(cases) != len(command.case_keys):
                raise InvalidInputError("Select case keys that belong to the saved calculation.")
        fields.update(
            cases=cases,
            timeout_seconds=command.timeout_seconds or original["timeout_seconds"],
            workspace_snapshot=original["workspace_snapshot"],
            project=original["project"],
            code=original["code"],
            science_choices=original["science_choices"],
        )
        if original["workspace_snapshot"]:
            snapshot = WorkspaceSnapshot.model_validate(original["workspace_snapshot"])
    if snapshot:
        scripts, entry_origin = resolve_snapshot(service, owner, research_id, snapshot)
        fields["code"] = scripts[snapshot.entry]
        if not (
            command.fresh_inputs or command.files or command.inputs or command.source_refs or origin
        ):
            origin = entry_origin
    if command.repeat_run_id:
        originals = saved["invocation"]["scripts"]
        label = "<argv>" if fields["project"] else "<inline>"
        if originals != {
            key: hashlib.sha256(value.encode()).hexdigest()
            for key, value in (scripts or {label: fields["code"]}).items()
        }:
            raise ConflictError("Saved source no longer matches the recorded program.")
    if origin:
        previous = read_run_fields(
            service, owner, research_id, origin,
            "files", "resolved_files", "inputs", "source_refs", "assessment"
        )
        if not command.assessment:
            fields["assessment"] = previous["assessment"]
        mounted = [item["name"] for item in previous["resolved_files"]]
        if set(mounted) != {item["name"] for item in previous["files"]}:
            raise ConflictError("The source run did not freeze all declared files")
        files = {
            name: FrozenRunInput(name=name, run_id=origin, kind="run_input") for name in mounted
        }
        files.update((item.name, item) for item in command.files)
        source_refs = [
            ref for ref in previous["source_refs"] if ref.get("name") not in command.inputs
        ] + command.source_refs
        if len(files) > MAX_MOUNTED_FILES or len(source_refs) > MAX_INPUT_REFERENCES:
            raise InvalidInputError(
                f"After merging inherited inputs by name, this run would mount "
                f"{len(files)} files (limit {MAX_MOUNTED_FILES}) and "
                f"{len(source_refs)} source references (limit {MAX_INPUT_REFERENCES}). "
                "Use fresh_inputs with only the required bindings, or split the calculation."
            )
        fields.update(
            files=[item.model_dump() for item in files.values()],
            inputs={**previous["inputs"], **command.inputs},
            source_refs=source_refs,
            inherit_inputs_from_run_id=origin,
        )
    if fields["assessment"] and (
        fields["cases"] or fields["project"] or
        len(fields["files"]) != 1 or fields["inputs"] or fields["source_refs"]
    ):
        raise InvalidInputError(
            "A masked assessment takes exactly one prediction_frame, CSV or JSON file "
            "and no inline data. Use fresh_inputs to replace inherited inputs."
        )
    return fields, scripts


def execute(service, owner, research_id, command, task_context=None):
    command = CodeCommand.model_validate(command)
    with writing(service, research_id, "code-runs", owner=owner):
        return _execute(service, owner, research_id, command, task_context)


def _launch_spec(root, run):
    args, executable = _sandbox(
        root, run.language, run.timeout_seconds,
        run.workspace_snapshot.entry if run.workspace_snapshot else None,
        grouped=bool(run.cases), project=run.project,
    )
    # The host frame must never be mounted into either of the fold sandboxes.
    return (None if run.assessment else args), executable


def _execute(service, owner, research_id, command, task_context):
    fields, scripts = _execution_source(service, owner, research_id, command)
    for ref in fields["source_refs"]:
        code_images.check(service, owner, research_id, ref.get("image_dependencies"))
    # JSON is the explicit input boundary; never expose host files as inputs.
    try:
        serialized = json.dumps(fields["inputs"], ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise InvalidInputError("Code inputs must be valid JSON with finite numbers") from error
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, research_id)
        previous = session.scalar(
            select(CodeRunRow).where(
                CodeRunRow.research_id == research_id,
                CodeRunRow.operation_id == command.operation_id,
            )
        )
        if previous:
            result = CodeRun.model_validate({
                k: v for k, v in previous.payload.items() if k not in _INTERNAL_FIELDS
            })
            saved = result.model_dump()
            if result.auto_background:
                saved["background"] = False
            if any(saved[key] != value for key, value in fields.items()):
                raise ConflictError("Operation ID already used for different code")
            return _output(record, previous.payload)
        source = service.check_task(session, research_id, task_context)
        if source is not None:
            from grammosaic.research.mandates import check_operation

            check_operation(session, source, {"compute"})
        if task_context and source and source.payload.get("delegation_id"):
            task_context = {**task_context, "delegation_id": source.payload["delegation_id"]}
        basis = resolve_basis(session, record, command.operation_basis)
        run = CodeRun(
            resolved_operation_basis=basis,
            execution_origin=service.choice_origin(session, source),
            **fields,
            id=uuid4().hex,
            research_id=research_id,
            status="queued",
            created_at=utc_now_iso(),
        )
        code_basis.validate_inputs(run.science_choices, run.files)
        run.dependency_ids = code_dependencies.pending(session, run)
        if run.dependency_ids and not run.background:
            run.background = run.auto_background = True
        from grammosaic.research.analyses import register

        # First-turn calculations can precede delivery of the research name.
        # Keep operation titles separate and avoid persisting the placeholder.
        topic = display_title(record.payload)
        analysis = register(
            record,
            "code_run_ids",
            run.id,
            command.analysis_id,
            title=topic if topic and topic != UNTITLED else "研究分析",
        )
        row = CodeRunRow(
            id=run.id,
            research_id=research_id,
            operation_id=command.operation_id,
            payload={**run.model_dump(mode="json"), "task_context": task_context},
        )
        session.add(row)
        binding_id = None
        if run.workspace_snapshot and not run.repeat_run_id:
            snapshot = run.workspace_snapshot
            session.flush()
            binding = CodeWorkingRunRow(
                run_id=run.id, analysis_id=analysis, revision=snapshot.files[snapshot.entry]
            )
            session.add(binding)
            session.flush()
            binding_id = binding.id
        session.commit()
    root = _root(service, run.research_id, run.id)
    try:
        (root / "work" / "outputs").mkdir(parents=True)
        if run.cases:
            code_cases.freeze(root, run.cases)
        if run.project:
            run.project_members = project_execution.manifest(service, owner, run)
        if run.dependency_ids:
            immediate = [f for f in run.files if not code_dependencies.deferred(run, f)]
            run.resolved_files = resolve_files(
                service, owner, research_id, immediate, root / "files", seal=False
            )
        else:
            run.resolved_files = resolve_files(
                service, owner, research_id, run.files, root / "files"
            )
            code_dependencies.freeze_files(root, run, scripts, serialized)
        (root / "work" / "files").mkdir()
        (root / "work" / "files.json").touch()
        (root / "input.json").write_text(serialized, encoding="utf-8")
        (root / "script").write_text(run.code, encoding="utf-8")
        if scripts:
            (root / "scripts").mkdir()
            (root / "work" / "scripts").mkdir()
            for name, source_code in scripts.items():
                write_script(root / "scripts", name, source_code.encode())
        # Mount targets exist before the writable directory is bound.
        (root / "work" / "input.json").touch()
        (root / "work" / "script").touch()
        args, executable = _launch_spec(root, run)
        (root / "command.json").write_text(command.model_dump_json(), encoding="utf-8")
        if run.dependency_ids:
            waiting = code_dependencies.waiting_fingerprint(
                root, run, args, executable, owner, task_context
            )
    except Exception as error:
        run.status, run.error = "failed", f"{type(error).__name__}: {error}"
        return _finish(service, owner, research_id, run, task_context)
    try:
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            service.require_owner(session, owner, research_id)
            row = _row(session, research_id, run.id)
            if not _accepts_result(row, run, task_context):
                return _output(service.owned(session, owner, research_id), row.payload)
            _check_execution_task(
                service, session, research_id, task_context, run.background,
                row.payload.get("delivery_context"),
            )
            borrowing.register(session, owner, run, task_context)
            run.queued_at = utc_now_iso()
            _save_execution(row, run)
            if run.dependency_ids:
                row.payload = {**row.payload, "waiting_sha256": waiting}
            _record_code_work(session, row)
            if binding_id is not None and not run.dependency_ids:
                session.get(CodeWorkingRunRow, binding_id).ready = True
            session.commit()
    except ConflictError as error:
        run.status, run.error = "stopped", str(error)
        return _finish(service, owner, research_id, run, task_context)
    try:
        future = service.numerical_executor.submit_run(
            run, _work, service, owner, research_id, run, args, task_context,
            executable,
        )
    except RuntimeError as error:
        run.status, run.error = "failed", str(error)
        return _finish(service, owner, research_id, run, task_context)
    if run.dependency_ids:
        code_dependencies.catch_up(service, run)
    if run.background:
        return read_run(service, owner, research_id, run.id)
    try:
        result = future.result(timeout=FOREGROUND_WAIT_SECONDS)
    except CancelledError:
        return read_run(service, owner, research_id, run.id)
    except TimeoutError:
        if not future.done() or future.cancelled():
            return _continue_in_background(service, owner, run)
        # Completion won the race, or the worker itself raised TimeoutError.
        result = future.result()
    if result is None:
        raise NotFoundError
    return result


def _continue_in_background(service, owner, run):
    """Serialize handoff with stop, worker start and publication. Never resubmit."""
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, run.research_id)
        row = _row(session, run.research_id, run.id)
        if row.payload["status"] in {"queued", "running"} and not row.payload["background"]:
            row.payload = {**row.payload, "background": True, "auto_background": True}
            _record_code_work(session, row)
        result = _output(record, row.payload)
        session.commit()
    if result.auto_background and result.status in {"queued", "running"}:
        service.numerical_executor.hand_off(run.id)
    return code_progress.update(service, result)


def _delivery_mode(run, row):
    # The scheduler's in-memory command can predate the foreground handoff.
    run.background = row.payload["background"]
    run.auto_background = row.payload.get("auto_background", False)


def _save_execution(row, run):
    # A question may have been answered since the process was admitted.
    # Never replace a committed transfer with the worker's earlier snapshot.
    row.payload = {
        **run.model_dump(mode="json"),
        # The current view can include an inferred or reassigned analysis.
        # Idempotent retries must still compare to the admitted command.
        "analysis_id": row.payload.get("analysis_id"),
        **{k: v for k, v in row.payload.items() if k in _INTERNAL_FIELDS},
    }


def _check_execution_task(service, session, research_id, context, background, assigned=None):
    if not background or context is None:
        # The run was admitted when its row was committed. Later questions
        # interrupt the next decision, not this run's bookkeeping or result.
        return service.check_task(session, research_id, context, existing_run=True)
    task = session.get(TaskRow, context["task_id"])
    if assigned:
        if (
            task is None or task.research_id != research_id
            or task.payload.get("withdrawn")
            or context["generation"] >= task.payload.get(
                "withdrawn_from_generation", context["generation"] + 1
            )
        ):
            raise StaleVersionError("原消息已撤回，后台计算已停止。")
        context = assigned
        task = session.get(TaskRow, context["task_id"])
    identity = context.get("delegation_id") or (task.payload.get("delegation_id") if task else None)
    if identity:
        from grammosaic.research.delegations import find
        from grammosaic.storage.workspace import ResearchRecord

        record = session.get(ResearchRecord, research_id)
        value = find(record, identity)
        resumed = (
            assigned and value["status"] == "interrupted" and task is not None
            and task.payload.get("delegation_id") == identity
            and task.id == value.get("task_id")
            and not task.payload.get("withdrawn")
        )
        if value["status"] in {"completed", "stopped", "failed", "interrupted"} and not resumed:
            raise StaleVersionError("原研究委托已停止或结束，后台代码已停止。")
        transferred = (
            context.get("delegation_id") == identity
            and task is not None
            and task.research_id == research_id
            and task.payload.get("delegation_id") == identity
            and task.status == "stopped"
            and task.generation == context["generation"] + 1
            and value.get("task_id") != task.id
        )
        if transferred:
            superseded = session.scalar(
                select(EventRow.id)
                .where(
                    EventRow.task_id == task.id,
                    EventRow.generation == task.generation,
                    EventRow.payload["kind"].as_string() == "stopped",
                    EventRow.payload["data"]["reason"].as_string() == "research_action",
                )
                .limit(1)
            )
            if superseded is not None:
                return task
    if (
        task is None
        or task.research_id != research_id
        or task.generation != context["generation"]
        # A replacement answer can sit in the queue while an already approved
        # command finishes. A queued task cannot itself issue a new command.
        or (
            task.status not in {"running", "succeeded", "waiting_for_input"}
            and not (assigned and task.status in {"queued", "failed", "interrupted"})
        )
    ):
        raise StaleVersionError("助手任务已停止或执行代次已改变，后台计算已停止。")
    return task


def _same_execution(row, run, task_context):
    return (
        row.operation_id == run.operation_id
        and row.research_id == run.research_id
        and row.payload.get("task_context") == task_context
    )


def _accepts_result(row, run, task_context):
    return row.payload["status"] in {"queued", "running"} and _same_execution(
        row, run, task_context
    )


def _invoke(args, stdout, stderr, job, deadline, stop=None, *, overlays=None):
    """The initial submission is the only path that can start a new interpreter."""
    return job.launch(args, stdout, stderr, deadline, stop, overlays)


def _work(service, owner, research_id, run, args, task_context, executable):
    run.timing.dequeued_at = utc_now_iso()
    try:
        with writing(service, research_id, "code-runs", owner=owner):
            return _run_calculation(
                service, owner, research_id, run, args, task_context, executable
            )
    except NotFoundError:
        return None
    except Exception as error:
        logging.getLogger(__name__).error(
            "Calculation worker failed for %s (%s)", run.id, diagnostic(error)
        )
        # Registration after program exit already has a separate sealed receipt.
        # Only reconcile admission here. Never dispatch the program a second time.
        if run.status == "queued" and (retry := getattr(service, "completion_retry", None)):
            retry.defer(
                ("launch_failure", run.id), _record_launch_failure,
                service, owner, research_id, run.id, run.operation_id, task_context,
            )
        raise


def _record_launch_failure(service, owner, research_id, run_id, operation_id, task_context):
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        row = _row(session, research_id, run_id)
        if row.operation_id != operation_id or row.payload["status"] != "queued":
            return
        run = _output(record, row.payload)
    run.status, run.error = "failed", "计算未能启动，未自动重复执行。"
    run.finished_at = utc_now_iso()
    _publish(service, owner, research_id, run, task_context, notify=True)


def _execution_check(service, owner, research_id, run, task_context):
    borrowed = borrowing.identities(run)

    def active(*, external=False):
        with service.database.session() as session:
            service.require_owner(session, owner, research_id)
            current = session.execute(
                select(
                    CodeRunRow.payload["status"].as_string(),
                    CodeRunRow.payload["error"].as_string(),
                    CodeRunRow.payload["background"].as_boolean(),
                    CodeRunRow.payload["delivery_context"],
                ).where(CodeRunRow.id == run.id, CodeRunRow.research_id == research_id)
            ).one_or_none()
            if current is None:
                raise NotFoundError("本研究中没有该代码运行")
            status, error, background, assigned = current
            if status == "stopped":
                raise ConflictError(error or "Code execution stopped")
            borrowing.check(session, owner, borrowed)
            code_images.check_run(service, owner, run, session=session)
            task = _check_execution_task(
                service, session, research_id, task_context, background, assigned
            )
            if external and task is not None:
                from grammosaic.research.mandates import check_operation

                check_operation(session, task, {"compute", "external"})
                if assigned and task_context and task.id != task_context["task_id"]:
                    original = session.get(TaskRow, task_context["task_id"])
                    check_operation(session, original, {"compute", "external"})

    return active


def _run_calculation(service, owner, research_id, run, args, task_context, executable):
    root = _root(service, run.research_id, run.id)
    borrowed = borrowing.identities(run)
    stop_signal = getattr(service.numerical_executor, "stop_signal", None)
    cancelled = stop_signal(run.id) if stop_signal else None

    active = _execution_check(service, owner, research_id, run, task_context)
    order_seed = None
    detached = False
    try:
        active()
        from grammosaic.research import code_environment

        if run.dependency_ids:
            expected = code_dependencies.claim_wait(service, run)
            if not expected:
                return read_run(service, owner, research_id, run.id)
            # Check the bytes at use, not merely on startup. The upstream
            # computation may take hours after this observation was restored.
            try:
                current = code_dependencies.waiting_fingerprint(
                    root, run, args, executable, owner, task_context
                )
            except (OSError, ValueError):
                current = None
            if current != expected:
                return _lost_execution(service, owner, run, task_context, verified_wait=False)
            try:
                with run.timing.measure("bind_ms"):
                    code_dependencies.bind(service, owner, root, run)
            except (NotFoundError, ConflictError) as error:
                raise InvalidInputError(
                    "Upstream product lost or changed before binding"
                ) from error

        try:
            with run.timing.measure("environment_ms"):
                if run.project:
                    from grammosaic.research import project_software, software_build

                    prepared = project_software.prepare(service, owner, run, root, active)
                    run.environment = code_environment.record(
                        root, run, executable, prepared=prepared
                    )
                    report = prepared[1]
                    if report.failure:
                        raise InvalidInputError(
                            f"项目环境未恢复，未启动命令。{report.failure.message}"
                        )
                    if (root / "library").exists():
                        args = software_build.mount(args, root)
                else:
                    run.environment = code_environment.record(root, run, executable)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                "Environment inventory timed out before the program started. "
                "Use a new execution with the same script and inputs, not repeat_run_id."
            ) from error
        try:
            invocation = code_environment.verify_mounts(root, run)
            if run.repeat_run_id:
                code_environment.check_repeat(service, owner, research_id, invocation, run)
        except (ConflictError, NotFoundError) as error:
            # A preparation failure keeps its runtime evidence and background notification.
            raise InvalidInputError(str(error)) from error
        (root / "environment.json").write_text(json.dumps(run.environment), encoding="utf-8")
        with service.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            service.require_owner(session, owner, research_id)
            row = _row(session, research_id, run.id)
            if not _accepts_result(row, run, task_context):
                return _output(service.owned(session, owner, research_id), row.payload)
            _delivery_mode(run, row)
            code_images.check_run(service, owner, run, session=session)
            _check_execution_task(
                service, session, research_id, task_context, run.background,
                row.payload.get("delivery_context"),
            )
            previous = row.payload["status"]
            run.status = "running"
            run.started_at = utc_now_iso()
            if run.assessment:
                # The first revision's random identity stays with the study. The
                # worker must not be able to derive its row order from a mount path.
                order_seed = session.scalars(
                    select(RevisionRecord.id)
                    .where(RevisionRecord.research_id == research_id)
                    .order_by(RevisionRecord.version)
                    .limit(1)
                ).one()
            if run.dependency_ids and run.workspace_snapshot and not run.repeat_run_id:
                binding = session.scalar(
                    select(CodeWorkingRunRow).where(CodeWorkingRunRow.run_id == run.id)
                )
                if binding:
                    binding.ready = True
            _save_execution(row, run)
            if previous != run.status:
                _record_code_work(session, row)
            session.commit()
        with (root / "stdout.txt").open("wb") as stdout, (root / "stderr.txt").open("wb") as stderr:
            deadline = time.monotonic() + run.timeout_seconds if run.timeout_seconds else math.inf
            overlays = borrowing.payloads(service, owner, run) if borrowed else {}
            if run.language == "python" and not run.assessment:
                args = code_environment.with_public_fonts(service, args)
            if run.project:
                project_execution.checkout(service, owner, root, run)
            job = code_jobs.Observation(service, owner, run, task_context, active, order_seed)
            run.exit_code = _invoke(
                args, stdout, stderr, job, deadline, cancelled,
                **({"overlays": overlays} if overlays else {}),
            )
            # After exit consult the committed study status. A shutdown or
            # deletion can follow the cancellation signal before publication.
            job.verify(None)
            if run.status == "running":
                run.status = "succeeded" if run.exit_code == 0 else "failed"
    except code_jobs.Detached:
        detached = True
        return read_run(service, owner, research_id, run.id)
    except code_jobs.Lost:
        return _lost_execution(service, owner, run, task_context)
    except NotFoundError:
        return None
    except ConflictError as error:
        run.status, run.error = "stopped", str(error)
    except InvalidInputError as error:
        run.status, run.error = "failed", str(error)
    except Exception as error:
        run.status, run.error = "failed", f"{type(error).__name__}: {error}"
    finally:
        if run.project and not detached and not code_jobs.alive(root):
            _discard_installation(root)
    try:
        return _finish(service, owner, research_id, run, task_context)
    except NotFoundError:
        return None


def _discard_installation(root):
    for directory in (root / "library", root / "work" / "project"):
        with suppress(OSError):
            remove_tree(directory)


def _finish(service, owner, research_id, run, task_context, *, notify=True):
    run.finished_at = run.finished_at or utc_now_iso()
    try:
        with run.timing.measure("collect_ms"):
            outputs = (
                code_completion.collect(_root(service, run.research_id, run.id), run)
                if run.started_at else {}
            )
    except (OSError, ValueError) as error:
        run.status, run.error = "failed", f"无法核对计算原件，未采用这些结果。{diagnostic(error)}"
        code_completion.discard_unverified(run)
        outputs = {}
    try:
        with run.timing.measure("seal_ms"):
            code_completion.seal(service, owner, run, task_context, outputs)
        return _publish(service, owner, research_id, run, task_context, notify=notify)
    except NotFoundError:
        raise
    except Exception as error:
        retry = getattr(service, "completion_retry", None)
        if retry is None or run.status == "stopped":
            raise
        logging.getLogger(__name__).warning(
            "Deferring registration for %s (%s)", run.id, diagnostic(error)
        )
        retry.defer(
            ("register", run.id), code_completion.retry_registration, service, run.id,
            code_completion.proof_of_exit(owner, run, task_context, outputs),
        )
        return _continue_in_background(service, owner, run)


def _has_publishable_result(run):
    return code_dependencies.has_products(run.status, run.case_results, run.artifacts)


def discard_unpublished_files(service, research_id, run_id):
    """The child has exited. Retain the frozen command, never its rejected output."""
    root = _root(service, research_id, run_id)
    if root.is_symlink():
        raise OSError("Unexpected link to a code run")
    for name in ("stdout.txt", "stderr.txt", "work"):
        remove_tree(root / name)
    # Keep proof of exit through the gap between committing a stop and
    # removing its files. Recovery must be able to verify them after a crash.
    with service.database.session() as session:
        code_completion.consume(session, run_id)
        session.commit()


def _publish(service, owner, research_id, run, task_context, *, notify):
    """Register the exact collected outputs, including their scientific readings."""
    row_links = []
    if _has_publishable_result(run):
        from grammosaic.research.code_record_links import index_links
        from grammosaic.research.code_results import attach_results
        from grammosaic.research.code_views import attach_views

        with run.timing.measure("indexing_ms"):
            row_links = index_links(_root(service, research_id, run.id), run)
            marks = attach_views(service, owner, research_id, run, record_links=row_links)
            attach_results(service, owner, research_id, run)
            row_links.extend(marks)
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        row = session.get(CodeRunRow, run.id)
        if row is None:
            run.status = "stopped"
            run.error = "原问题已撤回，计算已停止。"
            return run
        if row.research_id != research_id:
            raise NotFoundError("本研究中没有该代码运行")
        record = service.owned(session, owner, research_id)
        if not _accepts_result(row, run, task_context):
            # The stop transaction precedes the worker reaping its process. Only
            # finish the timing observation, never its outputs, delivery or status.
            if row.payload["status"] == "stopped" and _same_execution(row, run, task_context):
                if (
                    run.started_at and run.started_at == row.payload.get("started_at")
                    and run.timing.processes > row.payload["timing"]["processes"]
                ):
                    row.payload = {**row.payload, "timing": run.timing.model_dump(mode="json")}
                result = _output(record, row.payload)
                session.commit()
                discard_unpublished_files(service, research_id, run.id)
                return result
            return _output(record, row.payload)
        _delivery_mode(run, row)
        if not notify and not run.background:
            # Startup registration has no surviving foreground caller.
            run.background = run.auto_background = True
        previous = row.payload["status"]
        assigned = row.payload.get("delivery_context")
        try:
            borrowing.check(session, owner, borrowing.identities(run))
            code_images.check_run(service, owner, run, session=session)
            responsible = _check_execution_task(
                service, session, research_id, task_context, run.background, assigned
            )
        except ConflictError as error:
            run.status, run.error = "stopped", str(error)
        if run.status == "stopped":
            # The process can have produced output just before a withdrawal.
            # Project the admitted command, not the attempted publication.
            run = _output(record, row.payload).model_copy(update={
                "status": "stopped", "error": run.error, "finished_at": run.finished_at,
                "timing": run.timing,
            })
        else:
            run.timing.registered_at = utc_now_iso()
        _save_execution(row, run)
        if row_links and _has_publishable_result(run):
            session.add_all(row_links)
        if previous != run.status:
            _record_code_work(session, row)
        if run.background and run.status != "stopped" and task_context:
            from grammosaic.research.background_work import mark

            mark(row, task_context.get("delegation_id") or responsible.payload.get("delegation_id"))
        if _has_publishable_result(run):
            record_operation(
                session,
                record,
                operation_id=run.operation_id,
                operation="execute_code",
                basis=run.resolved_operation_basis,
                origin=run.execution_origin,
                inputs=[
                    {
                        "kind": "code_run",
                        "run_id": run.id,
                        "fields": [
                            "inputs", "source_refs", "resolved_files",
                            *(["project", "project_members"] if run.project else []),
                        ],
                        "files": [
                            {"name": item.name, "sha256": item.sha256}
                            for item in run.resolved_files
                        ],
                    }
                ],
                outputs=[
                    {
                        "run_id": run.id,
                        "status": run.status,
                        "artifacts": [item.model_dump(mode="json") for item in run.artifacts],
                    }
                ],
                targets=[{"kind": "code", "id": run.id}],
            )
        if run.started_at and run.status != "stopped":
            code_completion.consume(session, run.id)
        result = _output(record, row.payload)
        session.commit()
    if run.status == "stopped":
        discard_unpublished_files(service, research_id, run.id)
    if registered := getattr(service.numerical_executor, "registered", None):
        registered(run.id, unavailable=not _has_publishable_result(run))
    callback = getattr(service, "code_completed", None)
    if notify and run.background and run.status != "stopped" and callback is not None:
        try:
            callback(owner, research_id, run.id, assigned or task_context)
        except Exception as error:
            logging.getLogger(__name__).error(
                "Code completion delivery failed for %s (%s)", run.id, diagnostic(error)
            )
            if retry := getattr(service, "completion_retry", None):
                retry.defer(
                    ("callback", run.id), _retry_callback, service, owner, research_id,
                    run.id, assigned or task_context,
                )
    return result


def _retry_callback(service, owner, research_id, run_id, context):
    from grammosaic.research.background_work import responsible_turn

    current = read_run_fields(
        service, owner, research_id, run_id,
        "status", "task_context", "delivery_context", "continuation_task_id",
    )
    if (
        current["status"] in {"succeeded", "failed", "timed_out"}
        and responsible_turn(current) == context and not current["continuation_task_id"]
    ):
        service.code_completed(owner, research_id, run_id, context)


def _interrupted(service, session, row, *, cannot_verify=False, attempt=None):
    from grammosaic.research import code_milestones
    from grammosaic.research.background_work import mark, responsible_turn

    # Input freezing ends at admission. The worker inventories the
    # interpreter later, so an empty manifest cannot identify this stage.
    stage = row.payload["status"] if row.payload.get("queued_at") else "preparation"
    if row.payload.get("dependency_ids") and not row.payload.get("environment"):
        stage = "preparation"
    saved = []
    root = _root(service, row.research_id, row.id)
    if (
        stage == "running" and not cannot_verify and not row.payload.get("assessment")
        and not root.is_symlink() and not root.parent.is_symlink() and not code_jobs.alive(root)
        and attempt and code_jobs.started(root, attempt)
    ):
        saved = code_milestones.recover(root, attempt)
    notice = {
        "preparation": "服务中断时仍在准备输入，脚本尚未开始。请核对输入后重新提交。",
        "queued": "服务中断时计算仍在排队，尚未启动。可以用这次保存的脚本和输入重新提交。",
        "running": (
            "原进程已中断。已保留程序保存的检查点，可核对后从这里继续。"
            if saved else "原进程已不在运行，未找到可核验的退出记录和检查点。需要重新计算。"
        ),
    }
    row.payload = {
        **row.payload,
        "status": "stopped",
        "interrupted_at": stage,
        "recovery_state": "checkpoint" if saved else "rerun_required",
        **({"recovery_files": saved} if saved else {}),
        "finished_at": utc_now_iso(),
        "error": (
            "已确认程序退出，但无法核对本次运行的原件。请检查运行记录，系统未重新执行。"
            if cannot_verify else notice[stage]
        ),
    }
    if row.payload.get("background") and (context := responsible_turn(row.payload)):
        recipient = session.get(TaskRow, context["task_id"])
        delegation = context.get("delegation_id")
        if recipient and recipient.generation == context["generation"]:
            delegation = delegation or recipient.payload.get("delegation_id")
        mark(row, delegation)
        row.payload = {
            **row.payload,
            "background_notice": {
                **(row.payload.get("background_notice") or {}),
                "service_interrupted": True,
            },
        }
    _record_code_work(session, row)

def _lost_execution(service, owner, run, task_context, *, notify=True, verified_wait=True):
    """Never infer scientific success from files left by a vanished process."""
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        record = service.owned(session, owner, run.research_id)
        row = _row(session, run.research_id, run.id)
        if not _accepts_result(row, run, task_context) or session.get(CodeExitRow, run.id):
            return _output(record, row.payload)
        assigned = row.payload.get("delivery_context")
        try:
            borrowing.check(session, owner, borrowing.identities(run))
            code_images.check_run(service, owner, run, session=session)
            _check_execution_task(
                service, session, run.research_id, task_context, row.payload["background"], assigned
            )
        except ConflictError as error:
            row.payload = {
                **row.payload, "status": "stopped", "finished_at": utc_now_iso(),
                "error": str(error),
            }
        else:
            root = _root(service, run.research_id, run.id)
            _interrupted(
                service, session, row, cannot_verify=os.path.lexists(root / "exit.json"),
                attempt=code_jobs.identity(owner, run, task_context),
            )
            if not verified_wait:
                row.payload = {
                    **row.payload,
                    "error": (
                        "等待上游结果期间，无法核对原输入或运行环境。"
                        "脚本未启动，请核对后重新提交。"
                    ),
                }
        result = _output(record, row.payload)
        session.commit()
    if registered := getattr(service.numerical_executor, "registered", None):
        registered(run.id, unavailable=True)
    callback = getattr(service, "code_completed", None)
    if result.interrupted_at and result.background and notify and callback:
        callback(owner, run.research_id, run.id, assigned or task_context)
    return result


def _reattach(service, owner, run, context, *, live=True):
    """Only observe an existing execution. No submission or interpreter launch."""
    research_id = run.research_id
    root = _root(service, research_id, run.id)
    active = _execution_check(service, owner, research_id, run, context)
    job = code_jobs.Observation(service, owner, run, context, active)
    try:
        with writing(service, research_id, "code-runs", owner=owner):
            try:
                stop = service.numerical_executor.stop_signal(run.id) if live else None
                job.verify(stop)
                job.wait(stop)
                job.verify(stop)
            except code_jobs.Detached:
                return
            except code_jobs.Lost:
                return _lost_execution(service, owner, run, context, notify=live)
            except ConflictError as error:
                code_jobs.cancel(root)
                while code_jobs.alive(root):
                    time.sleep(0.05)
                run.status, run.error = "stopped", str(error)
            finally:
                if run.project and not code_jobs.alive(root):
                    _discard_installation(root)
            return _finish(service, owner, research_id, run, context, notify=live)
    except NotFoundError:
        code_jobs.cancel(root)


def recover(service, *, shutting_down=False):
    """Registrations first, then attach observers. A restart never launches user code."""
    from grammosaic.storage.workspace import ResearchRecord

    scheduler = service.numerical_executor
    if shutting_down and hasattr(scheduler, "detaching"):
        scheduler.detaching.set()
    unresolved = set() if shutting_down else code_completion.restore(service)
    monitor = []
    payload = CodeRunRow.payload
    pending = payload["status"].as_string().in_(["queued", "running"])
    if not shutting_down:
        # A stop can commit just before a crash prevents its callback.
        pending |= (
            (payload["status"].as_string() == "stopped")
            & payload["started_at"].as_string().is_not(None)
            & payload["interrupted_at"].as_string().is_(None)
        )
    with service.database.session() as session:
        session.execute(text("BEGIN IMMEDIATE"))
        rows = session.execute(
            select(CodeRunRow, ResearchRecord.owner_id)
            .join(ResearchRecord, ResearchRecord.id == CodeRunRow.research_id)
            .where(
                pending,
                CodeRunRow.id.not_in(select(CodeExitRow.run_id)) if shutting_down else True,
            )
        )
        for row, owner in rows:
            if row.payload["status"] == "stopped":
                if not row.id or Path(row.id).name != row.id or row.id == "..":
                    continue
                root = _root(service, row.research_id, row.id)
                if not root.is_symlink() and code_jobs.alive(root):
                    code_jobs.cancel(root)
                    run = _output(session.get(ResearchRecord, row.research_id), row.payload)
                    monitor.append((owner, run, row.payload.get("task_context")))
                continue
            if (
                row.payload["status"] == "queued" and row.payload.get("waiting_sha256")
                and row.id not in unresolved
            ):
                # Verification boots may inspect existing work but must not dispatch it.
                continue
            if row.payload["status"] == "running" and row.id not in unresolved:
                context = row.payload.get("task_context")
                run = _output(session.get(ResearchRecord, row.research_id), row.payload)
                root = _root(service, row.research_id, row.id)
                state = code_jobs.inspect(root, code_jobs.identity(owner, run, context))
                # The original API request is gone, even for a short run.
                if not run.background:
                    run.background = run.auto_background = True
                if not shutting_down:
                    run.recovery_state = state
                    monitor.append((owner, run, context))
                _save_execution(row, run)
                continue
            cancel_after_commit(session, service, row)
            _interrupted(service, session, row, cannot_verify=row.id in unresolved)
        session.commit()
    for owner, run, context in monitor:
        if run.recovery_state == "reconnected" or run.status == "stopped":
            scheduler.observe_existing(run, _reattach, service, owner, run, context)
        else:
            _reattach(service, owner, run, context, live=False)


def resume_waiting(service):
    """Reinstall only intact waits which have never acquired a launch claim."""
    from grammosaic.storage.workspace import ResearchRecord

    with service.database.session() as session:
        waits = [
            (record.owner_id, _output(record, payload), payload.get("task_context"))
            for record, payload in session.execute(
                select(ResearchRecord, CodeRunRow.payload)
                .join(CodeRunRow, ResearchRecord.id == CodeRunRow.research_id)
                .where(
                    CodeRunRow.payload["status"].as_string() == "queued",
                    CodeRunRow.payload["waiting_sha256"].as_string().is_not(None),
                )
            )
        ]
    scheduler = service.numerical_executor
    for owner, run, context in waits:
        root = _root(service, run.research_id, run.id)
        if scheduler.scheduled(run.id):
            continue
        try:
            _execution_check(service, owner, run.research_id, run, context)()
            args, executable = _launch_spec(root, run)
            if not run.dependency_ids or run.started_at:
                raise ValueError("Unverified dependency wait")
        except (ValueError, OSError, ConflictError, NotFoundError, InvalidInputError):
            _lost_execution(service, owner, run, context, verified_wait=False)
            continue
        scheduler.submit_run(
            run, _work, service, owner, run.research_id, run, args, context, executable
        )
        code_dependencies.catch_up(service, run)


def _safe_file(root, name):
    if root.is_symlink():
        raise NotFoundError("Symbolic links are not artifacts")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise NotFoundError("Invalid artifact path")
    path = root / relative
    if any(
        (root / Path(*relative.parts[:i])).is_symlink() for i in range(1, len(relative.parts) + 1)
    ):
        raise NotFoundError("Symbolic links are not artifacts")
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise NotFoundError("Artifact unavailable")
    return path


def _output_files(directory, run, completed_cases):
    """Check an entire case before registering any of its files, regardless of name order."""
    from grammosaic.research.code_environment import ARTIFACT_LIMIT_BYTES

    limit = run.environment.get("artifact_limit_bytes", ARTIFACT_LIMIT_BYTES)
    accepted, oversized = {}, []
    for candidate in sorted(directory.rglob("*")):
        name = candidate.relative_to(directory).as_posix()
        try:
            path = _safe_file(directory, name)
        except NotFoundError:
            continue
        if path.stat().st_size > limit:
            oversized.append(name)
        else:
            accepted[name] = path
    if oversized:
        run.status = "failed"
        message = (
            f"有 {len(oversized)} 个输出文件超过 {limit // 1024**2} MiB，"
            f"包括 {oversized[0]}。请把结果分成小文件，临时文件放到 /tmp。"
        )
        if message not in (run.error or ""):
            run.error = f"{run.error} {message}" if run.error else message
        if completed_cases is not None:
            affected = {name.partition("/")[0] for name in oversized if "/" in name}
            completed_cases.difference_update(affected)
            for case in run.case_results:
                if case.key in affected and case.status == "succeeded":
                    case.status = "failed"
    return accepted, bool(oversized)


def _artifacts(root, run, *, completed_cases=None):
    from grammosaic.research.table_links import csv_session_link_count

    research_id, run_id = run.research_id, run.id
    directory = root / "work" / "outputs"
    results = []
    run.recovery_files = []
    if (
        not directory.exists() or directory.is_symlink()
        or run.status not in {"succeeded", "failed"}
    ):
        return results
    files, oversized = _output_files(directory, run, completed_cases)
    recoverable = (
        run.status == "failed" and run.started_at and run.exit_code is not None
        and (run.exit_code > 0 or (run.exit_code == 0 and oversized)) and run.assessment is None
    )
    failed_cases = {c.key for c in run.case_results if c.status == "failed"}
    # Fold workers write only to isolated scratch directories. The host writes
    # one audit outside them per design, including when every prediction failed.
    audits = (
        {f"assessment-{i}.json" for i in range(1, len(run.assessment.designs) + 1)}
        if run.assessment and run.status == "failed" else set()
    )
    for name, path in files.items():
        key, sep, _ = name.partition("/")
        completed = run.status == "succeeded" if completed_cases is None else (
            sep and key in completed_cases
        )
        if not completed and name not in audits:
            if recoverable and (completed_cases is None or (sep and key in failed_cases)):
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                run.recovery_files.append(RecoveryFile(
                    name=name, size=path.stat().st_size, sha256=digest,
                ))
            continue
        pairing = error = None
        if name.endswith(".pairing.csv"):
            from grammosaic.data.samples.pairing import summarize_pairing

            try:
                pairing = summarize_pairing(path)
            except (ValueError, TypeError, csv.Error) as exc:
                error = f"Pairing summary unavailable: {exc}"
        data = path.read_bytes()
        results.append(
            CodeArtifact(
                name=name,
                pairing_counts=pairing,
                view_error=error,
                media_type=mimetypes.guess_type(name)[0] or "application/octet-stream",
                size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                session_link_count=(
                    csv_session_link_count(data) if name.lower().endswith(".csv") else None
                ),
                url=(
                    f"/api/researches/{quote(research_id, safe='')}/code-runs/"
                    f"{run_id}/files/{quote(name)}"
                ),
            )
        )
        del data
    return results


def read_artifact(service, owner, research_id, run_id, name):
    path, artifact = verified_artifact(service, owner, research_id, run_id, name)
    return path, artifact.media_type


def verified_artifact(service, owner, research_id, run_id, name):
    path, artifact, _ = _verified_product(service, owner, research_id, run_id, name)
    return path, artifact


def recovery_input(service, owner, research_id, run_id, name):
    """No asynchronous binding or normal result reader may opt in on the caller's behalf."""
    catalog = read_run_fields(
        service, owner, research_id, run_id,
        "status", "recovery_files", "interrupted_at", "recovery_state",
    )
    saved = next((i for i in catalog["recovery_files"] or [] if i["name"] == name), None)
    if saved and saved.get("checkpoint") and (
        catalog["status"] == "stopped" and catalog["interrupted_at"] == "running"
        and catalog["recovery_state"] == "checkpoint"
    ):
        from grammosaic.research import code_milestones

        entry = RecoveryFile.model_validate(saved)
        return code_milestones.read_checkpoint(_root(service, research_id, run_id), entry), entry
    if catalog["status"] != "failed" or saved is None or saved.get("checkpoint"):
        raise InvalidInputError("No verified recovery file with this name in that failed run")
    entry = RecoveryFile.model_validate(saved)
    directory = _root(service, research_id, run_id) / "work" / "outputs"
    if directory.is_symlink():
        raise NotFoundError("Recovery directory unavailable")
    data = _safe_file(directory, name).read_bytes()
    if len(data) != entry.size or hashlib.sha256(data).hexdigest() != entry.sha256:
        raise ConflictError("Recovery file changed after program exit")
    return data, entry


def calculation_input(service, owner, research_id, run_id, name):
    """Use the very bytes that passed verification, whether ready at submission or later."""
    _, artifact, data = _verified_product(service, owner, research_id, run_id, name)
    return data, artifact


def artifact_rows(service, owner, research_id, run_id, name, row_indices):
    """Select rows from one verified snapshot, even during file replacement."""
    data, _ = calculation_input(service, owner, research_id, run_id, name)
    return read_table_selection(name, row_indices, data=data)


def _verified_product(service, owner, research_id, run_id, name):
    # This catalogue excludes unverified files left behind by failed scripts.
    catalog = read_run_fields(service, owner, research_id, run_id, "artifacts", "status")
    item = next((a for a in catalog["artifacts"] or [] if a["name"] == name), None)
    if item is None:
        raise NotFoundError(
            f"Run {run_id} ({catalog['status']}) has no registered artifact {name!r}. "
            "Use code.read on this run to check its status and available files."
        )
    artifact = CodeArtifact.model_validate(item)
    root = _root(service, research_id, run_id)
    directory = root / "views" if artifact.origin == "authored_view" else root / "work" / "outputs"
    path = _safe_file(directory, name)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != artifact.sha256:
        raise ConflictError("Saved code artifact changed")
    return path, artifact, data


def _bound_assignment_summary(payload, run_id, name):
    matches = payload["matches"]
    matched = [row for row in matches if row.get("state") == "matched"]
    candidates = payload.get("candidates")
    by_candidate = {
        row["candidate_id"]: row
        for row in candidates or []
        if row.get("candidate_id") is not None and row.get("selected") is True
    }

    def selected_reason(row):
        candidate = by_candidate.get(row.get("selected_candidate_id"))
        if candidate and all(
            row.get(key) == candidate.get(key)
            for key in ("society_object_id", "language_object_id")
        ):
            return candidate.get("reason")
        return None

    # A single observed decision can illustrate several counts. Expose its
    # endpoints once; the existing readers still return every candidate.
    example_decisions = {}
    societies = {row["object_id"]: row for row in payload["societies"]}
    language_objects = {row["object_id"]: row for row in payload["languages"]}

    def endpoint(objects, identity):
        row = objects.get(identity)
        return {key: row.get(key) for key in ("object_id", "name", "glottocode")} if row else None

    def groups(rows, category, common=()):
        counts = Counter(dict.fromkeys(common, 0))
        examples = {}
        unknown = 0
        for row in rows:
            value = category(row)
            if value is None:
                unknown += 1
                continue
            counts[value] += 1
            society_id = row.get("society_object_id")
            if society_id and value not in examples:
                if society_id not in example_decisions:
                    example_decisions[society_id] = {
                        "society": endpoint(societies, society_id),
                        "language": endpoint(language_objects, row.get("language_object_id")),
                        "state": row.get("state"),
                        "qualification": row.get("qualification"),
                        "selection_reason": selected_reason(row),
                        "distance_km": row.get("distance_km"),
                    }
                examples[value] = society_id
        return {"counts": dict(counts), "unknown_records": unknown, "example_ids": examples}

    languages = Counter(
        row["language_object_id"] for row in matched if row.get("language_object_id")
    )
    reasons = groups(
        matched,
        selected_reason,
        ("selected_unique_eligible", "selected_nearest", "selected_random_tie"),
    )
    reason_counts = reasons["counts"]
    used_distance = sum(
        reason_counts.get(reason, 0) for reason in ("selected_nearest", "selected_random_tie")
    )
    no_distance = reason_counts.get("selected_unique_eligible", 0)
    unmatched_languages = payload.get("unmatched_languages")
    repeated = next((key for key, count in languages.items() if count > 1), None)
    shared_example = None
    if repeated:
        shared_example = {
            "language": endpoint(language_objects, repeated),
            "linked_society_count": languages[repeated],
            "example_societies": [
                endpoint(societies, row["society_object_id"])
                for row in islice(
                    (r for r in matched if r.get("language_object_id") == repeated), 2
                )
            ],
        }
    return {
        "shared_language_example": shared_example,
        "count_scope": (
            "A match connects a source society record to a language record. "
            "Several societies can select the same language. "
            "Availability of specific measurements is assessed separately."
        ),
        "society_records": len(payload["societies"]),
        "language_records": len(payload["languages"]),
        "assignment_records": len(matches),
        "candidate_pairs": len(candidates) if candidates is not None else None,
        "matched_society_records": len(matched),
        "distinct_selected_language_objects": len(languages),
        "language_objects_selected_by_multiple_societies": sum(n > 1 for n in languages.values()),
        "matched_records_with_unknown_language": len(matched) - languages.total(),
        "unmatched_language_records": (
            len(unmatched_languages) if unmatched_languages is not None else None
        ),
        "assignment_states": groups(
            matches, lambda row: row.get("state"),
            ("matched", "no_eligible_candidate", "coordinate_unresolved"),
        ),
        "selected_candidate_reasons": reasons,
        "selected_qualifications": groups(
            matched, lambda row: row.get("qualification"),
            ("exact_glottocode", "language_to_dialect")
        ),
        "example_decisions": example_decisions,
        "candidate_detail": {
            "tool": "code.read",
            "arguments": {"run_id": run_id, "matching_file": name},
            "additional_argument": "society_object_id",
            "returns": "The original decision and competing candidates for that society.",
        },
        "distance_in_matched_selection": {
            "used": used_distance,
            "not_used": no_distance,
            "unknown": len(matched) - used_distance - no_distance,
        },
        "reading_note": (
            "The denominators are frozen source records before any measurement filter. "
            "Candidate pairs are alternatives and may outnumber assignment records. "
            "example_ids point to observed rows in example_decisions, including both endpoints, "
            "the selected reason and distance. candidate_detail adds the alternatives. "
            "Zero counts are zero recorded cases; unknown records and null totals identify "
            "unavailable information. A saved distance can be present even when it did not "
            "decide the match. Coordinate-unresolved assignments are counted by state."
        ),
    }


def verified_input_bytes(service, research_id, run_id, item):
    """The caller resolves the owned run and its saved input manifest first."""
    data = _safe_file(_root(service, research_id, run_id) / "files", item.name).read_bytes()
    if hashlib.sha256(data).hexdigest() != item.sha256:
        raise ConflictError("Saved code input changed")
    return data


def read_bound_input(service, run, name, *, pointer=None):
    from grammosaic.research.code_inputs import (
        file_preview,
        frozen_file,
        frozen_mount,
        source_table_summary,
        upload_location,
    )

    item = frozen_file({f.name: f for f in run.resolved_files}, run.id, name)
    if item.provenance.get("borrowed"):
        return {
            "id": run.id, "input_file": name, "format": item.format,
            "size": item.size, "sha256": item.sha256, "borrowed": True,
            "mount_again": frozen_mount(run.id, name),
            "read": {"tool": "knowledge.rows", "arguments": {"id": item.provenance["edition_id"]}},
        }
    data = verified_input_bytes(service, run.research_id, run.id, item)
    if pointer:
        from grammosaic.research.knowledge.scope import public_record

        return public_record(item,data,pointer)
    preview = item.preview if item.preview is not None else file_preview(data, item.format)
    original = item.provenance.get("upload")
    project_file = item.provenance.get("project_file")
    return {
        "id": run.id,
        "input_file": name,
        **({"original": upload_location(original)} if original else {}),
        **({"project_file": project_file} if project_file else {}),
        **({"source_table": source_table_summary(item.provenance)}
           if item.kind == "source_table" else {}),
        "format": item.format,
        "size": item.size,
        "sha256": item.sha256,
        "preview": preview,
        "read_examples": item.read_examples,
        "mount_again": frozen_mount(run.id, name),
    }


def read_bound_assignment(service, run, name, society_id=None):
    """Read a frozen assignment overview or one named original decision."""
    from grammosaic.data.sources.connections import explain_assignment, selection_rule

    item = next((f for f in run.resolved_files if f.name == name and f.kind == "matching"), None)
    if item is None:
        if any(artifact.name == name for artifact in run.artifacts):
            raise InvalidInputError(
                f"{name!r} is a saved output. "
                f"Read it with code.artifact(run_id={run.id!r}, name={name!r})."
            )
        from grammosaic.research.code_inputs import matching_input_read

        options = [matching_input_read(run.id, f.name, f.provenance)
                   for f in run.resolved_files if f.kind == "matching"]
        raise InvalidInputError(
            f"{name!r} is not a frozen matching input of run {run.id!r}. "
            f"Available kind=matching readers: {json.dumps(options, ensure_ascii=False)}"
        )
    data = _safe_file(_root(service, run.research_id, run.id) / "files", item.name).read_bytes()
    if hashlib.sha256(data).hexdigest() != item.sha256:
        raise ConflictError("Saved matching input changed")
    payload = json.loads(data)
    matches = payload["matches"]

    rule = payload["foundation"]["language-society"]
    result = {
        "id": run.id, "title": run.title, "matching_file": name, "sha256": item.sha256,
        "profile": payload["profile"], "matching_rule": rule["matching_rule"],
        "selection_rule": selection_rule(rule), "decision_example": None,
    }
    if society_id is None:
        result["summary"] = _bound_assignment_summary(payload, run.id, name)
        return result
    match = next((r for r in matches if r["society_object_id"] == society_id), None)
    result["society_object_id"] = society_id
    result["record_status"] = "present" if match is not None else "absent_from_input"
    if match:
        society = match["society_object_id"]
        snapshot = payload.get("candidates")
        candidates = (
            [row for row in snapshot if row["society_object_id"] == society]
            if snapshot is not None else None
        )
        original = {
            "match": match,
            "society": next(r for r in payload["societies"] if r["object_id"] == society),
            "selected_language": next((r for r in payload["languages"]
                                       if r["object_id"] == match["language_object_id"]), None),
        }
        result["original_records"] = original
        result["decision_example"] = explain_assignment(
            {**original, "candidates": candidates or []}
        )
        result["candidates"] = candidates
    return result


@contextmanager
def open_table_records(path, *, mounted_csv=False, data: bytes | None = None):
    """Read verified bytes when supplied, or a local table still being prepared."""
    path = Path(path)
    if not mounted_csv and path.suffix.lower() != ".csv":
        raise InvalidInputError("只能在保存的 CSV 数表中选择记录。")
    try:
        stream = path.open("rb") if data is None else io.BytesIO(data)
        with io.TextIOWrapper(stream, encoding="utf-8-sig", newline="") as source:
            reader = csv_records(source)
            columns = next(reader, [])
            yield columns, ((index, row or [""]) for index, row in enumerate(reader))
    except (csv.Error, UnicodeError) as error:
        raise InvalidInputError(f"无法读取原 CSV 数表：{error}") from error


def read_table_selection(path, row_indices, *, mounted_csv=False, data: bytes | None = None):
    """Read exact original CSV records, or all records if row_indices is None."""
    from grammosaic.research.objects import CodeTableSelection

    selected = set(row_indices) if row_indices is not None else None
    with open_table_records(path, mounted_csv=mounted_csv, data=data) as (columns, records):
        rows = {index: row for index, row in records if selected is None or index in selected}
    if selected is not None and set(rows) != selected:
        if mounted_csv:
            missing = min(selected.difference(rows))
            raise ConflictError(
                f"计算依据中的行索引 {missing} 超出本次载入的表“{path.name}”。"
                "载入后的记录按实际顺序从 0 重新编号，不计表头。用到整份载入表时可省略行索引。"
            )
        raise ConflictError("所选记录不属于这份原数表，请重新选择。")
    if row_indices is None:
        row_indices = list(rows)
    return CodeTableSelection(
        columns=columns, row_indices=row_indices, rows=[rows[index] for index in row_indices]
    )
