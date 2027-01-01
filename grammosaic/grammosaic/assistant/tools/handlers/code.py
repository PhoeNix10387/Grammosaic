"""Open analysis uses the same owned execution and artifact readers as the workbench."""

import json
from pathlib import PurePosixPath
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AliasChoices, Field, StrictInt, ValidationError
from research_methods.blind_prediction import PredictionStudy

from grammosaic.assistant.tools.types import INLINE_CODE_CHARACTERS, ToolFailure
from grammosaic.data.sources.domain_files import PublicSource
from grammosaic.errors import GrammosaicError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research import code_cases, code_images
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.code import (
    MAX_INPUT_REFERENCES,
    MAX_MOUNTED_FILES,
    CodeCommand,
    CodeScienceChoices,
    ReplaceArtifact,
)
from grammosaic.research.code_inputs import (
    ArtifactInput,
    CodeFileInput,
    artifact_bindings,
    artifact_mount,
)
from grammosaic.research.code_workspace import WorkspaceReplacement
from grammosaic.research.evidence_readings import original_evidence_location, resolve
from grammosaic.research.objects import CodeReference
from grammosaic.research.operation_basis import OperationBasis
from grammosaic.research.project_execution import ProjectCommand
from grammosaic.research.shelf_delivery import ExistingShelfItem

_STDOUT_DESCRIPTION = (
    f"Return full stdout if at most {INLINE_CODE_CHARACTERS:,} characters. "
    "For longer logs, detail_reads.stdout opens the original."
)


def _input_runs(receipt):
    """Trace transfer restrictions independently of the scientific citation.

    Submitted code, a log page or an environment comparison can be a valid
    input even when it cannot be cited as a completed finding. Use only the
    original receipt, never an ID embedded in the selected text.
    """
    if receipt.get("status") != "ok":
        return []
    tool = receipt.get("tool")
    if tool == "code.execute":
        value = (receipt.get("data") or {}).get("value")
        run = value.get("id") if isinstance(value, dict) else None
        return [run] if run else []
    if tool == "code.read":
        args = receipt.get("input") or {}
        return sorted({args.get("run_id"), args.get("compare_run_id")} - {None})
    return []


def table_basis(run_id, name, row_indices=None):
    target = {"kind": "code", "id": run_id, "artifact_name": name}
    if row_indices:
        target["row_indices"] = row_indices
    return {"tool": "workspace.read", "arguments": {"part": "evidence", "target": target}}


def table_access(run_id, name, row_indices=None):
    return {
        **artifact_bindings(run_id, name, row_indices),
        "basis_read": table_basis(run_id, name, row_indices),
    }


class SourceSchemaRead(Model):
    source: PublicSource | None = Field(default=None, description="Leave null to list public sources and their reading capabilities.")
    table: str | None = Field(
        default=None, min_length=1,
        description="Installed table name, case-insensitive when unambiguous, for "
        "its original field definitions. Null lists "
        "tables and their native export columns.",
    )


def _array_bundle(service, ctx, run_id, name, content):
    """Offer only same-directory parts registered with the same run and digest."""
    from research_methods.array_files import array_manifest

    from grammosaic.research.code import read_run_fields

    try:
        meta = array_manifest(name, content)
    except (ValueError, RecursionError):
        return {}  # A user-defined JSON file can also carry this suffix.
    root = PurePosixPath(name)
    catalog = read_run_fields(service, ctx.owner, ctx.research_id, run_id, "artifacts")
    registered = {a["name"]: a for a in catalog["artifacts"]}
    names = [root.name]
    for part in meta["parts"]:
        saved = registered.get(str(root.with_name(part["file"])))
        if not saved or any(saved[k] != part[k] for k in ("size", "sha256")):
            return {"array_issue": f"Part absent or changed: {part['file']}"}
        names.append(part["file"])
    try:
        files = [
            ArtifactInput(
                kind="artifact", name=key, run_id=run_id, artifact_name=str(root.with_name(key))
            ).model_dump(exclude_none=True)
            for key in names
        ]
    except ValidationError:
        return {"array_issue": "Index and part basenames must be valid mount names."}
    return {
        "array_bundle": {
            "arrays": [
                {k: field[k] for k in ("name", "shape", "dtype")} for field in meta["arrays"]
            ],
            "files": files,
            "python": (
                "from research_methods.array_files import load_arrays\n"
                f"arrays = load_arrays('/work/files/{root.name}')"
            ),
        },
    }


class InlineCodeInput(Model):
    name: str = Field(min_length=1)
    value_json: str


class EvidenceCodeInput(Model):
    name: str = Field(min_length=1)
    reference: str = Field(min_length=1, description="Use the evidence reference issued beside the exact value to mount in input.json.")


class CodeWorkspaceFileVersion(Model):
    name: str = Field(min_length=1)
    revision: str = Field(min_length=1)


class CodeWorkspaceSelection(Model):
    entry: str = Field(min_length=1)
    files: list[CodeWorkspaceFileVersion] = Field(min_length=1)


class CodeExecute(Model):
    project: ProjectCommand | None = Field(
        default=None,
        description="Instead of inline code or a workspace script, run argv in a disposable "
        "copy of this exact revision under /work/project. cwd and paths are root-relative. "
        "Set language for the runtime. New or changed files are saved automatically "
        "as project/<root-relative path>. Do not copy them to /work/outputs. "
        "A command never edits the stored revision.",
    )
    operation_basis: OperationBasis | None = CodeCommand.model_fields["operation_basis"]
    cases: list[code_cases.CalculationCase] = CodeCommand.model_fields["cases"]
    case_keys: list[code_cases.CaseKey] | None = CodeCommand.model_fields["case_keys"]
    analysis_id: str | None = Field(
        default=None,
        description="Exact saved analysis ID from workspace.read to continue that analysis; "
        "null continues the sole working analysis of a named file or starts a new analysis.",
    )
    title: str = Field(min_length=1)
    language: Literal["python", "r"] | None = Field(
        default=None, description="Required for inline code or a project command. "
        "A saved workspace script's extension sets its language.",
    )
    code: str | None = Field(
        default=None,
        min_length=1,
        description="Inline code runs in /work. Files under /work/outputs/ (outputs/) are saved "
        "and reusable by run ID and filename. Other files are temporary. For named scientific "
        "readings, optionally index the originals in *.science.json (analysis/computation).",
    )
    workspace_entry: str | None = Field(
        default=None,
        min_length=1,
        description="Run a working file by relative path. Continue its bound run for the "
        "chosen analysis with that run's helpers and inputs. Named overrides replace or add "
        "bindings.",
    )
    workspace_snapshot: CodeWorkspaceSelection | None = Field(
        default=None,
        description="Pin every source file by relative path and revision from code.workspace, "
        "including the entry file.",
    )
    inherit_inputs_from_run_id: str | None = Field(
        default=None,
        min_length=1,
        description="Reuse the saved run's frozen values and mounted files. Explicit inputs, "
        "input_refs or files override inherited bindings with the same name or add new bindings. "
        "Override input origin independently of selected script and helper revisions.",
    )
    repeat_run_id: str | None = Field(
        default=None,
        min_length=1,
        description="Repeat the saved program, helpers, inputs, science_choices, assessment and "
        "cases only if the recorded environment matches. Omit those fields. "
        "Optional case_keys select existing cases. Leaves the working copy unchanged.",
    )
    fresh_inputs: bool = Field(
        default=False,
        description="Use only inputs supplied in this call, without prior values or files.",
    )
    inputs: list[InlineCodeInput] = Field(default_factory=list)
    input_refs: list[EvidenceCodeInput] = Field(
        default_factory=list, max_length=MAX_INPUT_REFERENCES,
        description=f"At most {MAX_INPUT_REFERENCES} evidence references after merging by name "
        "with inherited inputs.",
    )
    files: list[CodeFileInput] = Field(
        default_factory=list,
        max_length=MAX_MOUNTED_FILES,
        description="Each execution has a fresh filesystem. /work/files.json is an array of named "
        f"descriptors with path and format. At most {MAX_MOUNTED_FILES} files after merging "
        "by name with inherited files. "
        "Reuse kind=run_input with run_id and name. Set input_name when renaming a prior input.",
    )
    assessment: PredictionStudy | None = Field(
        default=None,
        description="Optional fold isolation. Use materials/assessment-code for the design and "
        "fit/predict contract. Exactly one original-unit file stays with the scorer. "
        "For Python run_worker, fit(rows, task) ends with return model, selected, decisions "
        "(three values, selected is a list of field names).",
    )
    science_choices: CodeScienceChoices | None = Field(
        default=None,
        description="Declare consequential choices for substantive calculations. Reuse the same "
        "declaration when the science is unchanged. Null means undeclared, not verified.",
    )
    background: bool = Field(
        default=False,
        description="Return immediately for independent work. Otherwise wait briefly; "
        "unfinished runs continue automatically with the same ID.",
    )
    return_stdout: bool = Field(
        default=False,
        description=_STDOUT_DESCRIPTION + " For a background run use code.read after completion.",
    )


class CodeList(Model):
    view: Literal["runs", "pairings"] = "runs"


class CodeWorkspace(Model):
    action: Literal["list", "read", "search", "create", "fork", "diff"]
    name: str | None = Field(
        default=None,
        min_length=1,
        description="Python or R path relative to /work/scripts. Subdirectories are preserved.",
    )
    revision: str | None = Field(default=None, min_length=1, description="Exact revision to read.")
    start_line: int | None = Field(default=None, ge=1, description="First line to read, one-based.")
    line_count: int | None = Field(default=None, ge=1, le=200, description="Lines to read; default 80.")
    query: str | None = Field(
        default=None, min_length=1, max_length=200, description="Case-sensitive literal text to find.",
    )
    limit: int | None = Field(default=None, ge=1, le=100, description="Maximum matching lines.")
    text: str | None = Field(default=None, description="Source text for a new file.")
    from_run_id: str | None = Field(
        default=None, min_length=1, description="Fork source from this saved run.",
    )
    from_name: str | None = Field(
        default=None, min_length=1,
        description="Relative path of the source revision.",
    )
    from_revision: str | None = Field(default=None, min_length=1)


class CodeEdit(Model):
    name: str = Field(
        min_length=1, description="Relative path of the working script.",
    )
    base_revision: str | None = Field(
        default=None, min_length=1,
        description="Exact revision from the source receipt used to prepare these edits, including "
        "a receipt from an earlier turn. Null uses the latest revision read or saved in this task.",
    )
    edits: list[WorkspaceReplacement] = Field(
        min_length=1, max_length=20,
        description="Exact unique replacements in order. Each sees the previous edits. An empty "
        "new_text removes the matched text. All replacements save together as one revision.",
    )


class CodeRead(Model):
    run_id: str = Field(min_length=1)


class CodeRunTextRead(Model):
    offset_bytes: int | None = Field(
        default=None, ge=0, le=2**63 - 1,
        description="Start a log at byte 0 or use next_read or resume_read to continue.",
    )
    field: Literal["code", "stdout", "stderr"]
    start_line: int = Field(default=1, ge=1)
    line_count: int = Field(default=80, ge=1, le=200)


class CodeRunRead(CodeRead):
    environment: bool = Field(
        default=False,
        description="Inspect the frozen command, inputs, reported settings, outputs and software.",
    )
    compare_run_id: str | None = Field(
        default=None,
        description="Compare recorded commands, inputs, settings, runtime and output files. "
        "For estimate membership or weights use the contributing rows or named results.",
    )
    text: CodeRunTextRead | None = Field(
        default=None,
        description="Page through source or saved and live logs. resume_read follows new output. "
        "Omit for the run overview.",
    )
    return_stdout: bool = Field(
        default=False,
        description=_STDOUT_DESCRIPTION,
    )
    matching_file: str | None = Field(
        default=None, description="Exact name of a frozen matching input. Returns record and "
        "candidate counts, assignment states, selection reasons and example keys. Omit for the run overview."
    )
    society_object_id: str | None = Field(
        default=None, description="Optional society object key to inspect "
        "one exact decision and its alternative candidates."
    )
    input_file: str | None = Field(
        default=None, min_length=1,
        description="Exact name of a frozen resolved file. Read its format, preview and remount reference.",
    )


class CodeArtifactRead(CodeRead):
    name: str = Field(min_length=1)


class CodeMeasurementSave(CodeRead):
    artifact_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("artifact_name", "name"),
        description="Exact *.measurement.json filename from the saved run or its preview.",
    )
    shelf_item: ExistingShelfItem | None = None


class AdoptCodeArtifact(ReplaceArtifact):
    json_fields: list[str] | None = Field(
        default=None, min_length=1,
        description="For a replacement JSON summary, select the top-level fields needed "
        "in the finding or final answer. Their saved values return with the adoption.",
    )


def read_json_fields(data, names):
    try:
        body = json.loads(data)
    except ValueError as error:
        raise InvalidInputError("Select fields from a JSON object.") from error
    if not isinstance(body, dict):
        raise InvalidInputError("Select fields from a JSON object.")
    missing = [name for name in names if name not in body]
    return {
        "fields": {name: body[name] for name in names if name in body},
        "missing_fields": missing,
        **({"available_fields": list(body)} if missing else {}),
    }


class CodeTableRead(CodeArtifactRead):
    source_pointer: str | None = Field(
        default=None, description="Source address from a named result."
    )
    pointer: str | None = Field(
        default=None, description="Exact JSON Pointer into an original object."
    )
    result_keys: list[str] | None = Field(
        default=None, min_length=1, description="Named items in a .science.json result set."
    )
    compare_with: CodeArtifactRead | None = Field(
        default=None, description="Read item changes from this earlier .science.json result set."
    )
    json_fields: list[str] | None = Field(
        default=None, min_length=1, description="Read named top-level fields of a JSON object."
    )
    mark_query: str | None = Field(
        default=None,
        description="Native chart only. Match selectable marks by label or ID (case-insensitive substring); an empty string lists all when no other selection is supplied. Returns plotted values and original mark IDs.",
    )
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(default=None, min_length=1)
    selection_ids: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None, min_length=1
    )


class CodeTools:
    def code_workspace(self, ctx, args):
        from grammosaic.research.code_workspace import (
            diff_file,
            list_files,
            read_file,
            save_file,
            search_file,
        )

        scope = (self.service, ctx.owner, ctx.research_id)
        supplied = args.model_dump(exclude={"action"}, exclude_none=True)
        allowed = {
            "list": set(),
            "diff": {"name", "revision", "from_name", "from_revision"},
            "read": {"name", "revision", "start_line", "line_count"},
            "search": {"name", "revision", "query", "start_line", "limit"},
            "create": {"name", "text"},
            "fork": {"name", "from_run_id", "from_name", "from_revision"},
        }[args.action]
        if supplied.keys() - allowed:
            raise InvalidInputError("Unexpected fields for this workspace action")
        if args.action == "list":
            files = list_files(*scope)
            for file in files:
                file["read"] = self._script_read(file)
            return {"value": {"files": files}}
        if args.name is None:
            raise InvalidInputError("Supply the workspace file name")
        supplied.pop("name")
        if args.action == "diff":
            return {"value": diff_file(*scope, args.name, **supplied)}
        if args.action == "search":
            if args.query is None:
                raise InvalidInputError("Supply a literal script search query")
            value = search_file(*scope, args.name, **supplied)
            selector = {"name": args.name, "revision": value["revision"]}
            if lines := value["line_numbers"]:
                value["read_match"] = {"tool": "code.workspace", "arguments": {
                    "action": "read", **selector, "start_line": lines[0], "line_count": 20,
                }}
            if next_line := value.pop("next_start_line"):
                value["next_search"] = {"tool": "code.workspace", "arguments": {
                    **supplied, **selector, "action": "search", "start_line": next_line,
                }}
            return {"value": value}
        if args.action == "read":
            supplied.setdefault("line_count", 80)
            value = read_file(*scope, args.name, **supplied)
            self._script_receipt(ctx, value)
            next_line = value["start_line"] + supplied["line_count"]
            if next_line <= value["total_lines"]:
                value["next_read"] = {
                    "tool": "code.workspace",
                    "arguments": {
                        "action": "read", "name": args.name, "revision": value["revision"],
                        "start_line": next_line, "line_count": supplied["line_count"],
                    },
                }
            return {"value": value}
        if args.action == "create" and args.text is None:
            raise InvalidInputError("Supply source text to create a script.")
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        value = save_file(*scope, args.name, task_context=task, **supplied)
        if args.action == "fork":
            # A short script can be edited immediately. Keep the pinned reader
            # available even when the caller already has every line.
            if len(value["text"]) <= INLINE_CODE_CHARACTERS:
                value["start_line"] = 1
                value["read"] = self._script_read(value)
            else:
                del value["text"]
        self._script_receipt(ctx, value)
        if args.from_run_id is not None:
            value["source_run_read"] = {
                "tool": "code.read", "arguments": {"run_id": args.from_run_id},
            }
        return {"value": value}

    def code_edit(self, ctx, args):
        from grammosaic.research.code_workspace import save_file

        base_revision = args.base_revision
        if base_revision is None:
            with ctx.lock:
                base_revision = ctx.observed_script_revisions.get(args.name)
        if base_revision is None:
            raise InvalidInputError(
                f"Read {args.name} before editing or supply base_revision from a prior receipt. Call "
                f"code.workspace(action='read', name='{args.name}') without a revision."
            )
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        value = save_file(
            self.service, ctx.owner, ctx.research_id, args.name,
            base_revision=base_revision, replacements=args.edits, task_context=task,
        )
        return {"value": self._script_receipt(ctx, value)}

    @staticmethod
    def _script_read(value):
        return {
            "tool": "code.workspace",
            "arguments": {"action": "read", "name": value["name"], "revision": value["revision"]},
        }

    def _script_receipt(self, ctx, value):
        """Editable working heads may advance between this receipt and a subsequent call."""
        from grammosaic.research.code import revision_source

        if "text" not in value:
            value["read"] = self._script_read(value)
        choices = value["working_runs"]
        for binding in choices or [{}]:
            destination = binding if len(choices) > 1 else value
            try:
                snapshot, origin, analysis, _ = revision_source(
                    self.service, ctx.owner, ctx.research_id, value, binding.get("analysis_id")
                )
            except GrammosaicError as error:
                # The actual script is still readable if its source is no longer available.
                destination["continuation_unavailable"] = str(error)
                continue
            destination["execute"] = {
                "tool": "code.execute",
                "arguments": {
                    "title": value["name"][:200], "language": value["language"],
                    "workspace_snapshot": {
                        "entry": snapshot.entry,
                        "files": [
                            {"name": k, "revision": v} for k, v in snapshot.files.items()
                        ],
                    },
                    **({"inherit_inputs_from_run_id": origin} if origin else {}),
                    **({"analysis_id": analysis} if analysis else {}),
                },
            }
        return value

    def code_execute(self, ctx, args):
        from grammosaic.research.code import CodeCommand, execute, working_copy_source

        inputs = {}
        for item in args.inputs:
            if item.name in inputs:
                raise ToolFailure("invalid_input", "Input names must be distinct")
            try:
                inputs[item.name] = json.loads(item.value_json)
            except ValueError as error:
                raise InvalidInputError("Inline input must be valid JSON") from error
        sources = []
        for item in args.input_refs:
            alias, ref = item.name, item.reference
            if alias in inputs:
                raise ToolFailure("invalid_input", "Input names must be distinct")
            self.references(ctx, [ref])
            inputs[alias] = resolve(ctx.results, ref)
            sources.append(
                {
                    "name": alias,
                    "reference": ref,
                    "tool": ctx.results[ref.partition("#")[0]]["tool"],
                }
            )
            original = ctx.results[ref.partition("#")[0]]
            upstream, location = original_evidence_location(
                original, lambda root: self.saved_result(ctx, root), ref
            )
            if upstream:
                # Retain the exact issued reference and the verified originating
                # tool. An unresolved reader alone cannot authorize a transfer.
                if origin_tool := upstream.get("tool"):
                    sources[-1]["tool"] = origin_tool
                if runs := _input_runs(upstream):
                    sources[-1]["source_runs"] = runs
                grants = code_images.evidence_dependencies(
                    self.service, ctx.owner, ctx.research_id, upstream
                )
                if grants:
                    sources[-1]["image_dependencies"] = grants
                pointer = location.partition("#")[2]
                if upstream.get("tool") in {"code.execute", "code.read"} and pointer in {
                    "/data/value/stdout", "/data/value/stderr",
                }:
                    field = pointer.rsplit("/", 1)[-1]
                    run = (upstream.get("data") or {}).get("value") or {}
                    if field in ((run.get("environment") or {}).get("log_files") or {}):
                        raise ToolFailure(
                            "invalid_input",
                            f"Only the {field} tail is stored at this reference. "
                            f"Read the original via code.read with text.field={field} "
                            "and offset_bytes=0, then follow next_read.",
                        )
                from grammosaic.research.knowledge.borrowing import binding

                try:
                    temporary = binding(upstream, location, inputs[alias])
                except InvalidInputError as exc:
                    raise ToolFailure("invalid_input", str(exc)) from exc
                if temporary:
                    sources[-1]["borrowed"] = temporary
                    inputs[alias] = {"borrowed_sha256": temporary["sha256"]}
                    continue
                addresses = cited_objects(upstream, location.partition("#")[2])
                if addresses:
                    sources[-1]["locations"] = [
                        obj.model_dump(mode="json", exclude_none=True) for obj in addresses
                    ]
            guidance = None
            if original["tool"] == "workspace.requirement.save":
                for index, item in enumerate(original["data"]["value"].get("requirements", [])):
                    if ref == f"{original['result_ref']}#/data/value/requirements/{index}":
                        guidance = item
                        break
            elif original["tool"] == "workspace.requirement.read":
                guidance = original["data"]["value"]
            if guidance is not None:
                sources[-1]["guidance"] = {
                    key: guidance[key]
                    for key in ("id", "version", "text", "references")
                    if key in guidance
                }
        workspace_snapshot = None
        input_origin = args.inherit_inputs_from_run_id
        fresh = args.fresh_inputs
        analysis = args.analysis_id
        if args.workspace_entry:
            if args.code is not None or args.workspace_snapshot is not None:
                raise InvalidInputError("Choose a working filename, an explicit snapshot, or inline code.")
            workspace_snapshot, origin, analysis, other_scope = working_copy_source(
                self.service,
                ctx.owner,
                ctx.research_id,
                args.workspace_entry,
                analysis,
            )
            if not fresh:
                input_origin = input_origin or origin
                fresh = other_scope and not input_origin
        if selection := args.workspace_snapshot:
            revisions = {item.name: item.revision for item in selection.files}
            if len(revisions) != len(selection.files):
                raise InvalidInputError("Workspace snapshot file names must be unique")
            workspace_snapshot = {"entry": selection.entry, "files": revisions}
        entry = args.workspace_entry or (args.workspace_snapshot.entry if args.workspace_snapshot else None)
        language = args.language
        if args.repeat_run_id and language is None:
            from grammosaic.research.code import read_run_fields

            language = read_run_fields(
                self.service, ctx.owner, ctx.research_id, args.repeat_run_id, "language"
            )["language"]
        if language is None and entry:
            language = "python" if entry.endswith(".py") else "r"
        if language is None:
            raise InvalidInputError("Specify python or r for the execution environment.")
        try:
            command = CodeCommand(
                operation_id=ctx.code_operation_id or str(uuid4()),
                operation_basis=args.operation_basis,
                analysis_id=analysis,
                fresh_inputs=fresh,
                repeat_run_id=args.repeat_run_id,
                title=args.title,
                language=language,
                code=args.code,
                project=args.project,
                workspace_snapshot=workspace_snapshot,
                inherit_inputs_from_run_id=input_origin,
                inputs=inputs,
                source_refs=sources,
                files=args.files,
                science_choices=args.science_choices,
                assessment=args.assessment,
                cases=args.cases,
                case_keys=args.case_keys,
                background=args.background,
            )
        except ValidationError as error:
            raise ToolFailure(
                "invalid_input",
                "; ".join(item["msg"] for item in error.errors(include_input=False)),
            ) from error
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        value = execute(self.service, ctx.owner, ctx.research_id, command, task_context=task)
        grants = code_images.run_dependencies(value)
        code_images.check(self.service, ctx.owner, ctx.research_id, grants)
        return code_images.receipt({
            "value": {
                **value.model_dump(mode="json", exclude={"code", "inputs", "source_refs"}),
                **self._saved_tables(ctx, value),
                "science_choices_declared": value.science_choices is not None,
                "analysis": self._code_analysis(ctx, value.id),
            }
        }, grants)

    def _saved_tables(self, ctx, run):
        from grammosaic.assistant.workflows.tabular_feedback import embedded_arrays
        from grammosaic.research.code import artifact_rows

        if run.status != "succeeded":
            return {}
        tables = []
        remaining_bytes = 8192
        # Bound the raw receipts as well. A vector of row numbers can otherwise
        # crowd out the next small table even though it travels by reference.
        remaining_raw = 2 * remaining_bytes
        for artifact in run.artifacts:
            if not artifact.name.lower().endswith(".csv") or not 0 < artifact.size <= remaining_raw:
                continue
            try:
                selection = artifact_rows(
                    self.service, ctx.owner, ctx.research_id, run.id, artifact.name, None
                )
            except InvalidInputError:
                continue
            if len(selection.rows) > 24:
                continue
            detail_bytes = sum(
                len(selection.rows[i][j].encode("utf-8"))
                for i, j, _ in embedded_arrays(selection.rows)
            )
            visible_bytes = artifact.size - detail_bytes
            if visible_bytes > remaining_bytes:
                continue
            tables.append({
                "name": artifact.name, "sha256": artifact.sha256, **selection.model_dump(),
                "basis_read": table_basis(run.id, artifact.name),
            })
            remaining_bytes -= visible_bytes
            remaining_raw -= artifact.size
        return {"saved_tables": tables} if tables else {}

    def _code_analysis(self, ctx, run_id):
        from grammosaic.research.analyses import analysis_for_object

        return analysis_for_object(self.service, ctx.owner, ctx.research_id, "code_run_ids", run_id)

    def code_list(self, ctx, args):
        from grammosaic.research.code import artifact_replacements, list_runs, pairing_directory

        scope = self.service, ctx.owner, ctx.research_id
        if args.view == "pairings":
            return code_images.directory(*scope, pairing_directory(*scope), "run_id")

        replacements = artifact_replacements(*scope)
        items = []
        for run in list_runs(*scope):
            item = self._code_directory(run.model_dump(mode="json"), replacements)
            if (item.get("progress") or {}).get("preview"):
                item["progress"]["preview"].pop("text")
                item["preview_read"] = {"tool": "code.read", "arguments": {"run_id": run.id}}
            items.append(item)
        return code_images.directory(*scope, items, "id")

    @staticmethod
    def _code_directory(value, replacements):
        current = []
        archived = []
        for artifact in value["artifacts"]:
            replacement = replacements.get((value["id"], artifact["name"]))
            if replacement is None:
                current.append(artifact)
            else:
                archived.append(
                    {
                        **artifact,
                        "superseded_by": replacement.model_dump(mode="json"),
                        "adopted_read": replacement.read(),
                    }
                )
        value["artifacts"] = [*current, *archived]
        return value

    def code_read(self, ctx, args):
        from grammosaic.research.code import (
            artifact_replacements,
            read_bound_assignment,
            read_bound_input,
            read_run,
        )

        study = self.service, ctx.owner, ctx.research_id
        if args.environment or args.compare_run_id:
            from grammosaic.research import code_environment

            if (
                sum(
                    bool(v)
                    for v in (
                        args.environment,
                        args.compare_run_id,
                        args.text,
                        args.input_file,
                        args.matching_file,
                        args.society_object_id,
                    )
                )
                > 1
            ):
                raise InvalidInputError("Choose one run detail or one comparison.")
            ids = [args.run_id, args.compare_run_id] if args.compare_run_id else [args.run_id]
            grants = code_images.dependencies(*study, ids)
            scope = (*study, args.run_id)
            if args.compare_run_id:
                result = code_environment.compare(*scope, args.compare_run_id)
            else:
                result = code_environment.reconstruction(*scope)
            return code_images.receipt({"value": result}, grants)

        if args.text is not None:
            if args.input_file is not None or args.matching_file or args.society_object_id:
                raise InvalidInputError("Choose either run text, an input file or a matching assignment")
            from grammosaic.research.code_progress import read_text

            grants = code_images.dependencies(*study, [args.run_id])
            return code_images.receipt({"value": read_text(*study, args.run_id, args.text)}, grants)

        value = read_run(self.service, ctx.owner, ctx.research_id, args.run_id)
        name = args.matching_file
        # Some callers serialize an unused optional field as text. A real file
        # called "null" still takes precedence over that overview shorthand.
        if name == "null" and not any(f.name == name for f in (*value.resolved_files, *value.artifacts)):
            name = None
        if args.input_file is not None:
            if name or args.society_object_id:
                raise InvalidInputError("Choose either an input file preview or a matching assignment")
            from grammosaic.research.code_inputs import frozen_file

            item = frozen_file({f.name: f for f in value.resolved_files}, value.id, args.input_file)
            grants = item.provenance.get("image_dependencies")
            code_images.check(*study, grants)
            return code_images.receipt(
                {"value": read_bound_input(self.service, value, args.input_file)}, grants
            )
        if name:
            return {"value": read_bound_assignment(
                self.service, value, name, args.society_object_id or None,
            )}
        if args.society_object_id:
            raise InvalidInputError("Supply the matching_file containing this society")
        grants = code_images.run_dependencies(value)
        code_images.check(*study, grants)
        replacements = artifact_replacements(self.service, ctx.owner, ctx.research_id, [value.id])
        view = self._code_directory(value.model_dump(mode="json"), replacements)
        return code_images.receipt({
            "value": {
                **view,
                **(self._saved_tables(ctx, value) if value.background else {}),
                "science_choices_declared": value.science_choices is not None,
                "analysis": self._code_analysis(ctx, value.id),
            }
        }, grants)

    def code_artifact_read(self, ctx, args):
        scope = self.service, ctx.owner, ctx.research_id
        ids = {args.run_id}
        if args.compare_with:
            ids.add(args.compare_with.run_id)
        grants = code_images.dependencies(*scope, ids)
        related = set()
        receipt = self._read_code_artifact(ctx, args, related)
        return code_images.receipt(receipt, grants, code_images.dependencies(*scope, related - ids))

    def _read_code_artifact(self, ctx, args, related):
        from grammosaic.research.code import (
            artifact_replacements,
            calculation_input,
            read_table_selection,
        )

        if args.source_pointer is not None:
            from grammosaic.research.code_results import result_source

            if args.pointer is not None or any(
                (
                    args.mark_query,
                    args.selection_ids,
                    args.row_indices,
                    args.json_fields,
                    args.result_keys,
                    args.compare_with,
                )
            ):
                raise InvalidInputError("Choose a result source or one direct location.")
            location = result_source(
                self.service,
                ctx.owner,
                ctx.research_id,
                args.run_id,
                args.name,
                args.source_pointer,
            )
            name = location.pop("artifact_name")
            related.add(location["run_id"])
            args = args.model_copy(update={**location, "name": name, "source_pointer": None})
        reference = CodeReference(
            run_id=args.run_id,
            artifact_name=args.name,
            row_indices=args.row_indices,
            selection_ids=args.selection_ids,
        )
        data, artifact = calculation_input(
            self.service, ctx.owner, ctx.research_id, args.run_id, args.name
        )
        suffix = PurePosixPath(args.name).suffix.lower()
        media = artifact.media_type
        value = {
            "run_id": args.run_id, "name": args.name, "media_type": media,
            "sha256": artifact.sha256,
            "run_read": {"tool": "code.read", "arguments": {"run_id": args.run_id}},
        }
        if artifact.view:
            value["view_title"] = artifact.view.title
        replacement = artifact_replacements(
            self.service, ctx.owner, ctx.research_id, [args.run_id]
        ).get((args.run_id, args.name))
        if replacement is not None:
            value["superseded_by"] = replacement.model_dump(mode="json")
            value["adopted_read"] = replacement.read()
        if (
            args.pointer is not None
            or args.result_keys
            or args.compare_with
            or (args.name.endswith(".science.json") and not args.json_fields)
        ):
            from grammosaic.research import code_results

            if any((args.mark_query, args.selection_ids, args.row_indices, args.json_fields)):
                raise InvalidInputError("Use one address for this result.")
            if args.pointer is not None:
                if args.result_keys or args.compare_with:
                    raise InvalidInputError("Read a JSON location or a named result.")
                body, _ = code_results.select_bytes(data, args.name, pointer=args.pointer)
                return {"value": {**value, "pointer": args.pointer, "part": json.loads(body)}}
            scope = self.service, ctx.owner, ctx.research_id
            items = code_results.read_results(*scope, args.run_id, args.name, args.result_keys)
            related.update(code_images.reading_runs(items))
            if before := args.compare_with:
                other = code_results.read_results(*scope, before.run_id, before.name)
                if args.result_keys:
                    other.items = [i for i in other.items if i.key in args.result_keys]
                related.update(code_images.reading_runs(other))
                value["comparison"] = code_results.difference(other, items)
            result = code_results.assistant_reading(items, detailed=bool(args.result_keys))
            # A multi-item reading can cover only part of the saved analysis.
            # Use the verified file summary, never the number of requested keys.
            if args.result_keys and artifact.science and not artifact.science.unreadable:
                result["file_item_count"] = artifact.science.count
            return {"value": {**value, "results": result}}
        # An unrestricted mark search adds no constraint to an explicit field/row selection.
        mark_query = args.mark_query
        if mark_query == "" and any(
            item is not None for item in (args.json_fields, args.row_indices, args.selection_ids)
        ):
            mark_query = None
        if args.json_fields is not None:
            if any(item is not None for item in (mark_query, args.row_indices, args.selection_ids)):
                raise InvalidInputError("For a JSON field read set mark_query, row_indices and selection_ids to null.")
            return {"value": {**value, **read_json_fields(data, args.json_fields)}}
        if mark_query is not None:
            if reference.row_indices is not None or reference.selection_ids is not None:
                raise InvalidInputError("Choose mark_query, selection_ids or row_indices for this read")
            from grammosaic.research.code_views import chart_mark_directory, read_view

            chart = read_view(self.service, ctx.owner, ctx.research_id, args.run_id, args.name)
            related.add(chart.chart.source.run_id or args.run_id)
            return {"value": {**value, "marks": chart_mark_directory(chart, mark_query)}}
        if reference.selection_ids is not None:
            from grammosaic.research.code_views import read_visual_selection

            selection = read_visual_selection(
                self.service, ctx.owner, ctx.research_id,
                args.run_id, args.name, reference.selection_ids,
            )
            related.update(code_images.selection_runs(args.run_id, selection))
            return {"value": {**value, "visual_selection": selection.model_dump(mode="json")}}
        if reference.row_indices is not None:
            return {
                "value": {
                    **value,
                    **table_access(args.run_id, args.name, reference.row_indices),
                    "selection": read_table_selection(
                        args.name, reference.row_indices, data=data
                    ).model_dump(),
                }
            }
        if (
            media.startswith("text/")
            or media in {"application/json", "image/svg+xml"}
            or suffix == ".r"
        ):
            content = data.decode("utf-8")
            if suffix == ".csv":
                value.update(table_access(args.run_id, args.name))
            else:
                value["complete_file"] = artifact_mount(args.run_id, args.name)
            if args.name.endswith(".arrays.json"):
                value.update(_array_bundle(self.service, ctx, args.run_id, args.name, content))
            return {"value": {**value, "content": content}}
        return {
            "value": {
                **value,
                "complete_file": artifact_mount(args.run_id, args.name),
                "message": (
                    "Binary image; inspect in the workbench. "
                    "Use saved numeric tables for exact values."
                    if media.startswith("image/") else
                    "Mount complete_file in code.execute. Find its path in /work/files.json."
                ),
            }
        }

    def code_stop(self, ctx, args):
        from grammosaic.research.code import stop

        if not ctx.task_id or ctx.task_generation is None:
            raise ToolFailure("invalid_authorization", "An active research task is required")
        value = stop(
            self.service, ctx.owner, ctx.research_id, args.run_id,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        grants = code_images.run_dependencies(value)
        try:
            code_images.check(self.service, ctx.owner, ctx.research_id, grants)
        except InvalidInputError:
            return {"value": {"id": value.id, "status": value.status}}
        return code_images.receipt({"value": value.model_dump(mode="json")}, grants)

    def code_artifact_replace(self, ctx, args: AdoptCodeArtifact):
        from grammosaic.research.code import replace_artifact

        if not ctx.task_id:
            raise ToolFailure("invalid_authorization", "An active research task is required")
        grants = code_images.dependencies(
            self.service, ctx.owner, ctx.research_id,
            [args.original.run_id, args.replacement.run_id],
        )
        result = replace_artifact(
            self.service,
            ctx.owner,
            ctx.research_id,
            ReplaceArtifact.model_validate(args.model_dump(exclude={"json_fields"})),
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
        )
        receipt = {**result, "delivery_guidance": (
            "Base quantities in findings and replies on the adopted output. Earlier stdout, "
            "notes and the replacement reason are not a reading of its values. "
            "Verify settings in the executed run if needed; omit unsupported details."
        )}
        if args.json_fields:
            target = result["adopted_read"]["arguments"]
            try:
                receipt["adopted_values"] = self.code_artifact_read(
                    ctx, CodeTableRead(**target, json_fields=args.json_fields)
                )["value"]
            except (GrammosaicError, OSError) as error:
                # Adoption is already committed even if its optional read fails.
                receipt["read_issue"] = str(error)
        return code_images.receipt({"value": receipt}, grants)

    def code_measurements(self, ctx, args):
        from grammosaic.research.code_measurements import list_measurements

        grants = code_images.dependencies(self.service, ctx.owner, ctx.research_id, [args.run_id])
        return code_images.receipt({
            "items": [
                {
                    **v.model_dump(mode="json"),
                    **(
                        {
                            "save_arguments": {
                                "run_id": args.run_id,
                                "artifact_name": v.artifact_name,
                            }
                        }
                        if v.error is None
                        else {}
                    ),
                }
                for v in list_measurements(self.service, ctx.owner, ctx.research_id, args.run_id)
            ]
        }, grants)

    def code_save_measurement(self, ctx, args):
        from grammosaic.research.code_measurements import save_with_material

        grants = code_images.dependencies(self.service, ctx.owner, ctx.research_id, [args.run_id])
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        value, material = save_with_material(
            self.service,
            ctx.owner,
            ctx.research_id,
            args.run_id,
            args.artifact_name,
            task_context=task,
            shelf_item=args.shelf_item,
        )
        delivery = value.pop("shelf_delivery_selection", None)
        from grammosaic.assistant.tasks.context import backend_research

        ctx.research = backend_research(value)
        product = next(
            p
            for p in value["products"]
            if p["method"].get("run_id") == args.run_id
            and p["method"].get("artifact_name") == args.artifact_name
        )
        return code_images.receipt({
            "value": {
                "material": material,
                "product": product,
                "in_bag": material["id"] in value["bag"],
                **({"shelf_delivery": delivery} if delivery else {}),
            }
        }, grants)
