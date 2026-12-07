"""Open analysis uses the same owned execution and artifact readers as the workbench."""

import json
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AliasChoices, Field, StrictInt, ValidationError

from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.data.sources.domain_files import PublicSource
from grammosaic.errors import GrammosaicError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.code import CodeCommand, CodeScienceChoices, ReplaceArtifact, SYNC_TIMEOUT_SECONDS
from grammosaic.research.code_inputs import CodeFileInput
from grammosaic.research.objects import CodeReference
from grammosaic.research.operation_basis import OperationBasis
from grammosaic.research.shelf_delivery import ExistingShelfItem


class SourceSchemaRead(Model):
    source: PublicSource
    table: str | None = Field(
        default=None, min_length=1,
        description="Exact installed table name for its original field definitions. Null lists "
        "tables and their native export columns.",
    )


class InlineCodeInput(Model):
    name: str = Field(min_length=1)
    value_json: str


class EvidenceCodeInput(Model):
    name: str = Field(min_length=1)
    reference: str = Field(min_length=1)


class CodeExecute(Model):
    operation_basis: OperationBasis | None = CodeCommand.model_fields["operation_basis"]
    analysis_id: str | None = Field(
        default=None,
        description="Exact saved analysis ID from workspace.read to continue that analysis; "
        "null creates an analysis for this work without a separate planning step.",
    )
    title: str = Field(min_length=1)
    language: Literal["python", "r"]
    code: str = Field(
        min_length=1,
        description="The script runs in /work. Write files to keep directly under /work/outputs/ "
        "(relative outputs/); other working files are temporary. The receipt lists saved "
        "artifacts.",
    )
    inputs: list[InlineCodeInput] = Field(default_factory=list)
    input_refs: list[EvidenceCodeInput] = Field(default_factory=list)
    files: list[CodeFileInput] = Field(
        default_factory=list,
        description="Each execution has a fresh filesystem. /work/files.json is an array of named "
        "descriptors with path and format. "
        "Reuse an exact previous mount with kind=run_input, its run_id and original name.",
    )
    science_choices: CodeScienceChoices | None = Field(
        default=None,
        description="Declare consequential choices for substantive calculations. Reuse the same "
        "declaration when the science is unchanged. Null means undeclared, not verified.",
    )
    timeout_seconds: int = Field(default=30, ge=1, le=3600,
        description="Wall time; requests above the synchronous limit run in the background.")
    background: bool = False
    return_stdout: bool = Field(
        default=False,
        description="Show the complete printed answer on return. With saved products, later "
        "requests carry the exact stdout reader. Use code.read for a queued run "
        "after completion.",
    )


class CodeList(Model):
    view: Literal["runs", "pairings"] = "runs"


class CodeRead(Model):
    run_id: str = Field(min_length=1)


class CodeRunRead(CodeRead):
    return_stdout: bool = Field(
        default=False,
        description="Include the complete stored stdout in this read. The default overview "
        "provides an exact reader for it.",
    )
    matching_file: str | None = Field(
        default=None, description="Exact name of a frozen matching input. Returns record and "
        "candidate counts, assignment states, selection reasons and example keys. Omit for the run overview."
    )
    society_object_id: str | None = Field(
        default=None, description="Optional society object key to inspect "
        "one exact decision and its alternative candidates."
    )


class CodeArtifactRead(CodeRead):
    name: str = Field(min_length=1)


class CodeMeasurementSave(CodeRead):
    artifact_name: str = Field(
        min_length=1,
        validation_alias=AliasChoices("artifact_name", "name"),
        description="Exact *.measurement.json filename returned by code.measurements for this run.",
    )
    shelf_item: ExistingShelfItem | None = None


class AdoptCodeArtifact(ReplaceArtifact):
    json_fields: list[str] | None = Field(
        default=None, min_length=1,
        description="For a replacement JSON summary, select the top-level fields needed "
        "in the finding or final answer. Their saved values return with the adoption.",
    )


def read_json_fields(path, names):
    try:
        with path.open() as stream:
            body = json.load(stream)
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
    def code_execute(self, ctx, args):
        from grammosaic.research.code import CodeCommand, execute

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
        try:
            command = CodeCommand(
                operation_id=str(uuid4()),
                operation_basis=args.operation_basis,
                analysis_id=args.analysis_id,
                title=args.title,
                language=args.language,
                code=args.code,
                inputs=inputs,
                source_refs=sources,
                files=args.files,
                science_choices=args.science_choices,
                timeout_seconds=args.timeout_seconds,
                background=args.background or args.timeout_seconds > SYNC_TIMEOUT_SECONDS,
            )
        except ValidationError as error:
            raise ToolFailure(
                "invalid_input",
                "; ".join(item["msg"] for item in error.errors(include_input=False)),
            ) from error
        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        value = execute(self.service, ctx.owner, ctx.research_id, command, task_context=task)
        return {
            "value": {
                **value.model_dump(mode="json", exclude={"code", "inputs", "source_refs"}),
                "science_choices_declared": value.science_choices is not None,
                "analysis": self._code_analysis(ctx, value.id),
            }
        }

    def _code_analysis(self, ctx, run_id):
        from grammosaic.research.analyses import analysis_for_object

        return analysis_for_object(self.service, ctx.owner, ctx.research_id, "code_run_ids", run_id)

    def code_list(self, ctx, args):
        from grammosaic.research.code import artifact_replacements, list_runs, pairing_directory

        if args.view == "pairings":
            return {"items": pairing_directory(self.service, ctx.owner, ctx.research_id)}

        replacements = artifact_replacements(self.service, ctx.owner, ctx.research_id)

        return {
            "items": [
                self._code_directory(v.model_dump(mode="json"), replacements)
                for v in list_runs(self.service, ctx.owner, ctx.research_id)
            ]
        }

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
        from grammosaic.research.code import artifact_replacements, read_bound_assignment, read_run

        value = read_run(self.service, ctx.owner, ctx.research_id, args.run_id)
        name = args.matching_file
        # Some callers serialize an unused optional field as text. A real file
        # called "null" still takes precedence over that overview shorthand.
        if name == "null" and not any(f.name == name for f in (*value.resolved_files, *value.artifacts)):
            name = None
        if name:
            return {"value": read_bound_assignment(
                self.service, value, name, args.society_object_id or None,
            )}
        if args.society_object_id:
            raise InvalidInputError("Supply the matching_file containing this society")
        replacements = artifact_replacements(self.service, ctx.owner, ctx.research_id, [value.id])
        view = self._code_directory(value.model_dump(mode="json"), replacements)
        worker = ctx.worker_scope or {}
        if (
            value.science_choices
            and worker.get("review")
            and (worker.get("review_stage", "independent") == "independent")
        ):
            view["science_choices"].pop("rationale", None)
        return {
            "value": {
                **view,
                "science_choices_declared": value.science_choices is not None,
                "analysis": self._code_analysis(ctx, value.id),
            }
        }

    def code_artifact_read(self, ctx, args):
        from grammosaic.research.code import (
            artifact_replacements,
            read_artifact,
            read_table_selection,
        )

        reference = CodeReference(
            run_id=args.run_id,
            artifact_name=args.name,
            row_indices=args.row_indices,
            selection_ids=args.selection_ids,
        )
        path, media = read_artifact(
            self.service, ctx.owner, ctx.research_id, args.run_id, args.name
        )
        value = {"run_id": args.run_id, "name": args.name, "media_type": media}
        replacement = artifact_replacements(
            self.service, ctx.owner, ctx.research_id, [args.run_id]
        ).get((args.run_id, args.name))
        if replacement is not None:
            value["superseded_by"] = replacement.model_dump(mode="json")
            value["adopted_read"] = replacement.read()
        # An unrestricted mark search adds no constraint to an explicit field/row selection.
        mark_query = args.mark_query
        if mark_query == "" and any(
            item is not None for item in (args.json_fields, args.row_indices, args.selection_ids)
        ):
            mark_query = None
        if args.json_fields is not None:
            if any(item is not None for item in (mark_query, args.row_indices, args.selection_ids)):
                raise InvalidInputError("For a JSON field read set mark_query, row_indices and selection_ids to null.")
            return {"value": {**value, **read_json_fields(path, args.json_fields)}}
        if mark_query is not None:
            if reference.row_indices is not None or reference.selection_ids is not None:
                raise InvalidInputError("Choose mark_query, selection_ids or row_indices for this read")
            from grammosaic.research.code_views import chart_mark_directory, read_view

            chart = read_view(self.service, ctx.owner, ctx.research_id, args.run_id, args.name)
            return {"value": {**value, "marks": chart_mark_directory(chart, mark_query)}}
        if reference.selection_ids is not None:
            from grammosaic.research.code_views import read_visual_selection

            return {
                "value": {
                    **value,
                    "visual_selection": read_visual_selection(
                        self.service,
                        ctx.owner,
                        ctx.research_id,
                        args.run_id,
                        args.name,
                        reference.selection_ids,
                    ).model_dump(mode="json"),
                }
            }
        if reference.row_indices is not None:
            return {
                "value": {
                    **value,
                    "selection": read_table_selection(path, reference.row_indices).model_dump(),
                }
            }
        if (
            media.startswith("text/")
            or media in {"application/json", "image/svg+xml"}
            or path.suffix.lower() == ".r"
        ):
            return {
                "value": {
                    **value,
                    "content": path.read_text(),
                }
            }
        return {
            "value": {
                **value,
                "message": (
                    "Binary image; inspect in the workbench. "
                    "Use saved numeric tables for exact values."
                ),
            }
        }

    def code_stop(self, ctx, args):
        from grammosaic.research.code import stop

        return {
            "value": stop(self.service, ctx.owner, ctx.research_id, args.run_id).model_dump(
                mode="json"
            )
        }

    def code_artifact_replace(self, ctx, args: AdoptCodeArtifact):
        from grammosaic.research.code import replace_artifact

        if ctx.worker_scope is not None:
            raise ToolFailure("invalid_authorization", "Only the coordinator adopts replacements")
        if not ctx.task_id:
            raise ToolFailure("invalid_authorization", "An active research task is required")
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
        return {"value": receipt}

    def code_measurements(self, ctx, args):
        from grammosaic.research.code_measurements import list_measurements

        return {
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
        }

    def code_save_measurement(self, ctx, args):
        from grammosaic.research.code_measurements import save

        task = {"task_id": ctx.task_id, "generation": ctx.task_generation} if ctx.task_id else None
        value = save(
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
        material = (
            delivery["item"]["material"]
            if delivery
            else next(m for m in value["materials"] if m["measurement"] == product["measurement"])
        )
        return {
            "value": {
                "material": material,
                "product": product,
                "in_bag": material["id"] in value["bag"],
                **({"shelf_delivery": delivery} if delivery else {}),
            }
        }
