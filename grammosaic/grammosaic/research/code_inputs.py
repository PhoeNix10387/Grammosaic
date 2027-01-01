"""Resolve public data and research products into immutable code input files."""

import csv
import hashlib
import json
import math
import re
from itertools import islice
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, StrictInt, model_validator
from research_data.observation_context import work_keys as published_work_keys

from grammosaic.data.exploration.sampling import coverage_stages
from grammosaic.data.exploration.types import ExplorationQuery, MatchingLanguageSource
from grammosaic.data.sources.domain_files import PublicSource
from grammosaic.data.sources.record_files import (
    delimited_format,
    delimited_rows,
    read_record_json,
    text_encoding,
)
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research import code_images
from grammosaic.research.objects import CombinedMaterialScope
from grammosaic.research.sample_filters import AuditPosition, AuditQuery
from grammosaic.research.sample_table import SampleSelection, tabulate

MountName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")]


class NamedInput(Model):
    name: MountName


class MaterialsInput(NamedInput):
    """Read explicit saved material adoptions and their saved scopes."""

    kind: Literal["materials", "context", "sample"]
    material_ids: list[str] = Field(min_length=1)
    member_list_ref: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description=(
            "Use this saved roster of exact original records or pairs "
            "with the requested materials."
        ),
    )
    society_collection_id: str | None = Field(default=None, min_length=1)
    matching_language_source: MatchingLanguageSource | None = None

    @model_validator(mode="after")
    def matching_is_a_sample_setting(self):
        if self.matching_language_source is not None and self.kind != "sample":
            raise ValueError("matching_language_source is only used for a sample file")
        return self


class ObservationsInput(NamedInput):
    """Read public source definitions and semantics in requested scope, independent of the shelf."""

    kind: Literal["observations"]
    measurement_ids: list[str] = Field(min_length=1)
    scope: CombinedMaterialScope | None = None
    society_collection_id: str | None = Field(default=None, min_length=1)


class RawFieldFilter(Model):
    column: str = Field(min_length=1)
    values: list[str] = Field(
        min_length=1, description="Match one of these exact source cell values."
    )


class SourceTableInput(NamedInput):
    (
        "JSON object. Native fields are under rows[].values. "
        "Omit table for the database's table and column directory."
    )
    kind: Literal["source_table"]
    source: PublicSource
    table: str | None = Field(default=None, min_length=1)
    columns: list[str] | None = Field(default=None, min_length=1)
    record_ids: list[str] | None = Field(default=None, min_length=1)
    filters: list[RawFieldFilter] | None = Field(
        default=None,
        description="Select raw rows before writing the file. All field conditions must hold; "
        "column projection is independent.",
    )

    @model_validator(mode="after")
    def select_table(self):
        if self.table is None and (
            self.columns is not None or self.record_ids is not None or self.filters
        ):
            raise ValueError("A column or record selection requires a source table")
        return self


class CommonSampleInput(NamedInput, SampleSelection):
    kind: Literal["common_sample"]
    audit: AuditPosition | None = Field(
        default=None,
        description="Instead of joint members, load this diagnostic selection as rows[]. "
        "Each row.original includes the observed endpoints and missing reasons.",
    )

    @model_validator(mode="after")
    def single_population(self):
        if self.audit is not None and (
            self.weighting not in (None, "members")
            or self.column_ids
            or self.cell
            or self.design
            or self.estimate
        ):
            raise ValueError(
                "Audit rows are unweighted candidates. Use a separate mount for the joint table."
            )
        return self


class PredictionFrameInput(NamedInput):
    (
        "One row per original target in rows[], with target, unit_id, "
        "groups and auxiliary column IDs."
    )

    kind: Literal["prediction_frame"]
    sample_ref: str | None = None
    scenario_ref: str | None = None
    target_column: str
    predictor_columns: list[str]
    population: Literal["eligible", "joint"] = Field(
        description=(
            "Eligible originals including gaps, or joint members. Choose either a sample or a "
            "saved pairing trial."
        )
    )
    isolate_with: list[str] = Field(
        default_factory=list,
        description=(
            "Eligible only. List the same scenario_refs on each comparison. For assessment, "
            "purge_links uses all their links plus the original sample, including the chosen "
            "trial."
        ),
    )

    @model_validator(mode="after")
    def population_source(self):
        if bool(self.sample_ref) == bool(self.scenario_ref):
            raise ValueError("Choose one frozen sample_ref or pairing scenario_ref.")
        if self.isolate_with and (self.population != "eligible" or not all(self.isolate_with)):
            raise ValueError(
                "Use eligible originals with nonempty pairing references for shared holdouts."
            )
        return self


class PairingScenarioInput(NamedInput):
    kind: Literal["pairing_scenario"]
    scenario_ref: str = Field(
        min_length=1,
        description="Saved pairing comparison with both member sets, observations and weights.",
    )


class AttributesInput(NamedInput):
    kind: Literal["attributes"]
    object_keys: list[str] = Field(min_length=1)


class MatchingInput(NamedInput):
    kind: Literal["matching"]
    language_source: Literal["grambank", "wals"]
    society_collection_id: str = Field(min_length=1)


class PhylogenyInput(NamedInput):
    kind: Literal["phylogeny"]
    reference_ids: list[str] | None = Field(default=None, min_length=1)
    sample_ref: str | None = Field(default=None, min_length=1,description=(
        "Join frozen members to tip provenance, tree and endpoint locations."
    ))
    scenario_ref: str | None = Field(
        default=None, min_length=1, description="Use the alternative pairing members instead."
    )
    column_id: str | None = Field(default=None,min_length=1,description=(
        "Choose an original language column for multi-source sites."
    ))

    @model_validator(mode="after")
    def binding(self):
        if sum(map(bool,(self.reference_ids,self.sample_ref,self.scenario_ref)))!=1:
            raise ValueError("Choose one of reference_ids, sample_ref or scenario_ref.")
        if self.reference_ids and self.column_id:
            raise ValueError("A column selects a language source only for a sample or scenario.")
        return self


class ArtifactInput(NamedInput):
    """An exact saved file. If this study's run is active, wait for its registration
    and then run automatically. Name the file the producer will write, including its case key.
    """

    kind: Literal["artifact"]
    row_indices: list[Annotated[StrictInt, Field(ge=0)]] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Zero-based records in the original saved CSV, excluding the header. "
            "Mount in this order."
        ),
    )
    pointer: str | None = Field(default=None, description="JSON Pointer into this saved file.")
    source_pointer: str | None = Field(
        default=None, description="Source address supplied by a named result."
    )
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1)


class RecoveryFileInput(NamedInput):
    """Inspect an interrupted job's checkpoint or a file from a failed calculation.

    Copy the mount supplied by code.read. File integrity does not imply a correct or complete
    fit. Check inputs, shape, chain count, settings and diagnostics before using the data.
    """

    kind: Literal["recovery_file"]
    run_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)


class ChartMembersInput(NamedInput):
    """Union of declared member rows per original table, with mark and group membership retained."""

    kind: Literal["chart_members"]
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1)
    selection_ids: list[str] = Field(min_length=1)


class FrozenRunInput(NamedInput):
    """Reuse a frozen file without changing its bytes, format or provenance."""

    kind: Literal["run_input"]
    run_id: str = Field(min_length=1)
    input_name: MountName | None = Field(
        default=None,
        description="Original name in the source run's resolved_files. Defaults to name. "
        "Use a different name as the local mount when comparing files with the same original name.",
    )


def frozen_file(files, run_id, name):
    if name not in files:
        options = ", ".join(files) or "(none)"
        raise InvalidInputError(
            f"No frozen input {name!r} in run {run_id}. Its resolved_files names are {options}. "
            "For a different local name, set input_name to one of those original names."
        )
    return files[name]


class KnowledgeInput(NamedInput):
    """A study coding, an available replay input or a temporary personal coding table."""
    kind: Literal["knowledge"]
    adoption_id: str | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None,
        description="Use complete_file from knowledge.choices for this question and purpose. "
        "An exact edition alone reopens that table without claiming it is adopted.",
    )
    edition_id: str = Field(min_length=1)
    input_name: MountName | None = None


class UploadInput(NamedInput):
    kind: Literal["upload"]
    file_id: str = Field(min_length=1)


class ProjectFileInput(NamedInput):
    """One text file at the exact project revision supplied by research.files."""

    kind: Literal["project_file"]
    project_id: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    path: str = Field(min_length=1)


CodeFileInput = Annotated[
    MaterialsInput
    | ObservationsInput
    | SourceTableInput
    | CommonSampleInput
    | PredictionFrameInput
    | PairingScenarioInput
    | AttributesInput
    | MatchingInput
    | PhylogenyInput
    | ArtifactInput
    | RecoveryFileInput
    | ChartMembersInput
    | FrozenRunInput
    | KnowledgeInput
    | ProjectFileInput
    | UploadInput,
    Field(discriminator="kind"),
]


def _mount_name(filename, identity):
    """A stable NamedInput name even when several sources share the same basename."""
    path = PurePosixPath(filename)
    stem = re.sub(r"[^a-zA-Z0-9_.-]+", "_", path.stem).strip("_.-") or "source"
    suffix = path.suffix if re.fullmatch(r"\.[a-zA-Z0-9]{1,12}", path.suffix) else ""
    tag = hashlib.sha256(f"{identity}/{filename}".encode()).hexdigest()[:10]
    return f"{stem[:56]}_{tag}{suffix}"


def project_mount(project_id, revision, path):
    return {
        "kind": "project_file",
        "name": _mount_name(path, ("project_file", project_id, revision)),
        "project_id": project_id, "revision": revision, "path": path,
    }


def upload_mount(item):
    return {
        "kind": "upload",
        "name": _mount_name(item.get("filename") or "source", ("upload", item["id"])),
        "file_id": item["id"],
    }


def upload_location(item):
    """Use one stable original for a preview, a mount alias and a later remount."""
    return {"kind": "upload", "id": item["id"], "version": item["sha256"]}


def artifact_mount(run_id, name, row_indices=None):
    return {
        "kind": "artifact",
        "name": _mount_name(name, ("artifact", run_id, row_indices)),
        "run_id": run_id,
        "artifact_name": name,
        **({"row_indices": row_indices} if row_indices is not None else {}),
    }


def artifact_bindings(run_id, name, row_indices=None):
    """A selected record set and its complete source always have distinct mount names."""
    bindings = {"complete_file": artifact_mount(run_id, name)}
    if row_indices:
        bindings["selected_file"] = artifact_mount(run_id, name, row_indices)
    return bindings


def frozen_mount(run_id, name):
    """Changing the local name must not change the selected frozen original."""
    return {"kind": "run_input", "name": name, "input_name": name, "run_id": run_id}


def source_table_summary(provenance):
    """Describe the frozen rows on both the run receipt and a later input read."""
    return {
        key: provenance[key]
        for key in ("source", "table", "tables", "columns", "record_kind", "population")
        if key in provenance
    }


def matching_input_read(run_id, name, provenance):
    return {
        "tool": "code.read",
        "arguments": {"run_id": run_id, "matching_file": name},
        **{key: provenance[key] for key in ("language_source", "society_collection_id")
           if key in provenance},
    }


class ResolvedCodeFile(Model):
    name: str
    kind: Literal[
        "materials",
        "context",
        "sample",
        "common_sample",
        "prediction_frame",
        "pairing_scenario",
        "observations",
        "source_table",
        "attributes",
        "matching",
        "phylogeny",
        "artifact",
        "recovery_file",
        "chart_members",
        "knowledge",
        "project_file",
        "upload",
    ]
    path: str
    format: str
    size: int
    sha256: str
    rows: int | None = None
    provenance: dict
    layout: dict = Field(default_factory=dict)
    preview: dict | None = None
    read_examples: dict[str, str] = Field(default_factory=dict)


def read_examples(path, fmt, object_name=None, *, upload=None):
    """Literal paths and JSON keys, independent of guessed filename extensions."""
    quoted = json.dumps(path, ensure_ascii=False)
    if fmt == "json":
        python = f"import json\nvalue = json.load(open({quoted}, 'rb'))"
        r = f"value <- jsonlite::fromJSON({quoted}, simplifyVector = FALSE)"
        if object_name is not None:
            key = json.dumps(object_name, ensure_ascii=False)
            python += f"[{key}]"
            r += f"[[{key}]]"
    elif fmt in {"csv", "tsv"}:
        encoding = text_encoding(upload or b"")
        separator = f", delimiter={chr(9)!r}" if fmt == "tsv" else ""
        python = (
            "import csv\n"
            f"value = list(csv.DictReader(open({quoted}, "
            f"encoding={encoding!r}, newline=''){separator}))"
        )
        reader = "read.delim" if fmt == "tsv" else "read.csv"
        options = ""
        if upload is not None:
            # Keep original keys and missing-value tokens until the fields are interpreted.
            r_encoding = "UTF-16" if encoding == "utf-16" else "UTF-8-BOM"
            options = (
                f', fileEncoding = "{r_encoding}", colClasses = "character", '
                'na.strings = character(), row.names = NULL'
            )
        r = f"value <- {reader}({quoted}, check.names = FALSE{options})"
    elif fmt == "xlsx":
        python = (
            "import openpyxl\n"
            f"book = openpyxl.load_workbook(open({quoted}, 'rb'), "
            "read_only=True, data_only=False)\n"
            "for sheet in book.worksheets:\n    sheet.reset_dimensions()"
        )
        # The maintained R runtime does not include an XLSX reader.
        return {"python": python}
    elif fmt == "pdf":
        python = (
            f"import pymupdf\ndoc = pymupdf.open({quoted})\n"
            "value = [page.get_text() for page in doc]"
        )
        r = f"value <- pdftools::pdf_text({quoted})"
    else:
        python = f"from pathlib import Path\nvalue = Path({quoted}).read_bytes()"
        r = f"value <- readBin({quoted}, 'raw', n = file.info({quoted})$size)"
    return {"python": python, "r": r}


def path_format(filename, media_type=None):
    suffix = PurePosixPath(filename).suffix.lower().removeprefix(".")
    if media_type == "text/plain" or suffix in {"txt", "md"}:
        return "text"
    return delimited_format(filename) or suffix


def json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    return "number"


def record_fields(records):
    """Observed field types across all records, including optional fields and nulls."""
    fields = {}
    for record in records:
        if isinstance(record, dict):
            for key, value in record.items():
                fields.setdefault(key, set()).add(json_type(value))
    return {key: sorted(types) for key, types in fields.items()}


def json_layout(value):
    """Describe access paths, without copying metadata, observations or numeric arrays.

    Field types are observed JSON types, not a validation schema. Nested objects
    remain objects; source row `values` receives a separate field description so
    readers can use native table columns without probing the exported wrapper.
    """
    layout = {"type": json_type(value)}
    if isinstance(value, dict):
        layout["fields"] = {key: json_type(item) for key, item in value.items()}
        collections = {}
        for key, items in value.items():
            if not isinstance(items, list):
                continue
            collection = {
                "count": len(items),
                "item_types": sorted({json_type(item) for item in items}),
            }
            fields = record_fields(items)
            if fields:
                collection["fields"] = fields
            if key == "rows":
                values = [
                    row["values"] for row in items if isinstance(row, dict) and "values" in row
                ]
                collection["values_fields"] = record_fields(values)
            collections[key] = collection
        if collections:
            layout["collections"] = collections
    elif isinstance(value, list):
        layout.update(
            count=len(value),
            item_types=sorted({json_type(item) for item in value}),
            fields=record_fields(value),
        )
    return layout


def file_layout(data, fmt):
    if fmt == "json":
        try:
            return json_layout(read_record_json(data))
        except (ValueError, RecursionError):
            # User artifacts may declare JSON while containing other bytes.
            return {"type": "unparsed", "declared_format": fmt}
    if fmt in {"csv", "tsv"}:
        try:
            columns = next(delimited_rows(data, fmt), [])
            return {"type": "table", "columns": columns, "cell_type": "string"}
        except (UnicodeDecodeError, csv.Error):
            return {"type": "unparsed", "declared_format": fmt}
    return {"type": "file", "format": fmt}


def preview_value(value, depth=0):
    """Small samples of complete values, with structure and omissions made explicit."""
    if isinstance(value, dict):
        fields = [key for key in islice(value, 12) if len(key) <= 100]
        view = {"type": "object", "field_count": len(value), "fields": fields}
        if depth < 3:
            view["example_fields"] = {
                key: preview_value(value[key], depth + 1)
                for key in fields[:6]
                if isinstance(value[key], (list, dict)) or depth > 0
            }
        return view
    if isinstance(value, list):
        view = {"type": "array", "count": len(value)}
        if value and depth < 3:
            view["first_item"] = preview_value(value[0], depth + 1)
        return view
    if isinstance(value, str) and len(value) > 120:
        return {"type": "string", "characters": len(value), "omitted": True}
    if isinstance(value, float) and not math.isfinite(value):
        return {"type": "number", "omitted": True}
    return value


def file_preview(data, fmt, payload=None):
    if fmt == "json":
        try:
            value = read_record_json(data) if payload is None else payload
        except (ValueError, RecursionError):
            return {"status": "unavailable", "reason": "unsupported_json"}
        if isinstance(value, dict):
            # Name actual top-level collections independently of metadata order.
            view = preview_value(value, depth=3)
            view["collections"] = {
                key: preview_value(items, depth=0)
                for key, items in islice(
                    ((key, items) for key, items in value.items()
                     if len(key) <= 100 and isinstance(items, list)), 6
                )
            }
            view["objects"] = {
                key: preview_value(value[key], depth=2)
                for key in view["fields"][:6] if isinstance(value[key], dict)
            }
        else:
            view = preview_value(value)
        if len(json.dumps(view, ensure_ascii=False)) > 6000:
            collections = view.get("collections")
            view = preview_value(value, depth=3)
            if collections:
                view["collections"] = {
                    key: {"type": item["type"], "count": item["count"]}
                    for key, item in collections.items()
                }
            view["examples_omitted"] = True
        return {"status": "available", "structure": view}
    if fmt in {"csv", "tsv"}:
        try:
            reader = delimited_rows(data, fmt)
            columns = next(reader, [])
            positions = list(islice((i for i, name in enumerate(columns) if len(name) <= 100), 12))
            view = {
                "status": "available",
                "column_count": len(columns),
                "columns": [{"position": i, "name": columns[i]} for i in positions],
            }
            try:
                view["first_rows"] = [
                    {str(i): preview_value(row[i]) for i in positions if i < len(row)}
                    for row in islice(reader, 2)
                ]
            except csv.Error:
                view["rows_unavailable"] = True
            return view
        except (UnicodeDecodeError, csv.Error):
            return {"status": "unavailable", "reason": "unsupported_table"}
    return None


class CodeValueInput(Model):
    name: str
    path: Literal["/work/input.json"] = "/work/input.json"
    format: Literal["json"] = "json"
    object_name: str
    layout: dict = Field(default_factory=dict)
    read_examples: dict[str, str]


def value_manifest(inputs):
    return [
        CodeValueInput(
            name=name,
            object_name=name,
            layout=json_layout(inputs[name]),
            read_examples=read_examples("/work/input.json", "json", name),
        )
        for name in inputs
    ]


def _observation_payload(population):
    payload = population.model_dump(mode="json")
    payload["coverage_stages"] = coverage_stages(population)
    for row in payload["observations"]:
        works = published_work_keys(row["source"], row.get("raw_record"))
        if works is not None:
            row["source_works"] = works
    return payload


def check_image_dependencies(service, owner, study, run_id):
    """Check a saved program's image sources before assistant access."""
    code_images.dependencies(service, owner, study, [run_id])


def resolve_files(service, owner, research_id, requests, directory, *, append=False, seal=True):
    from grammosaic.research import code

    directory.mkdir(exist_ok=append)
    resolved = []
    populations = {}
    previous_files = {}
    foundation = None
    connections = None
    scope = service, owner, research_id
    for item in requests:
        if item.kind == "run_input":
            if item.run_id not in previous_files:
                fields = code.read_run_fields(
                    service, owner, research_id, item.run_id, "resolved_files"
                )
                previous_files[item.run_id] = {
                    f["name"]: ResolvedCodeFile.model_validate(f) for f in fields["resolved_files"]
                }
            original = frozen_file(
                previous_files[item.run_id], item.run_id, item.input_name or item.name
            )
            grants = original.provenance.get("image_dependencies")
            code_images.check(*scope, grants)
            if original.provenance.get("borrowed"):
                # The identity and checksum are frozen. No private bytes survive in files/.
                (directory / item.name).touch(mode=0o444)
                resolved.append(original.model_copy(update={
                    "name": item.name,
                    "path": "/work/files/" + item.name,
                    "read_examples": read_examples("/work/files/" + item.name, original.format),
                }))
                continue
            path = code._safe_file(
                code._root(service, research_id, item.run_id) / "files", original.name
            )
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != original.sha256:
                raise ConflictError("Saved code input changed")
            if original.kind == "upload" and not grants and code_images.classify_upload(
                data, original.provenance["upload"]["filename"]
            ):
                raise InvalidInputError("这份冻结输入缺少图文授权记录，请重新选择原件。")
            target = directory / item.name
            target.write_bytes(data)
            target.chmod(0o444)
            # Downstream adoption and sample readers use the original kind and provenance.
            updates = {}
            if original.preview is None:
                updates["preview"] = file_preview(data, original.format)
            if item.name != original.name:
                path = "/work/files/" + item.name
                updates.update(
                    name=item.name,
                    path=path,
                    read_examples=read_examples(
                        path, original.format,
                        upload=data if original.kind in {"upload", "project_file"} else None,
                    ),
                )
            resolved.append(original.model_copy(update=updates))
            continue
        rows = None
        payload = None
        grants = []
        if (
            item.kind
            in {
                "materials",
                "context",
                "sample",
                "observations",
                "source_table",
                "matching",
                "attributes",
                "phylogeny",
            }
            and foundation is None
        ):
            foundation = service.exploration_assets()
            connections = foundation.connections
        if item.kind in {"materials", "context", "sample"}:
            from grammosaic.research.exploration_inputs import exploration_inputs
            from grammosaic.research.material_description import read_material_population
            from grammosaic.research.objects import ResearchExplorationQuery
            from grammosaic.research.transforms import saved_products

            selection = (
                tuple(item.material_ids),
                item.society_collection_id,
                item.matching_language_source,
                item.member_list_ref,
            )
            if selection not in populations:
                with service.database.session() as session:
                    record = service.owned(session, owner, research_id)
                    saved = {m["id"]: m for m in record.payload["materials"]}
                    if not set(item.material_ids) <= saved.keys():
                        raise ConflictError(
                            "Code inputs require saved materials from this research"
                        )
                    materials = [saved[mid] for mid in item.material_ids]
                    requested = ResearchExplorationQuery(
                        variables=item.material_ids,
                        society_collection_id=item.society_collection_id,
                        matching_language_source=item.matching_language_source,
                        member_list_ref=item.member_list_ref,
                    )
                    inputs = exploration_inputs(session, research_id, record.payload, requested)
                    products = saved_products(session, research_id, inputs)
                population = read_material_population(
                    foundation, service.evidence, requested, inputs, products
                )
                populations[selection] = materials, population
            materials, population = populations[selection]
            provenance = {
                "reading": "adopted_materials",
                "materials": materials,
                "read_assets_id": population.read_assets_id,
                "query": population.query.model_dump(mode="json"),
                "variables": [v.model_dump(mode="json") for v in population.variables],
            }
            if item.member_list_ref is not None:
                provenance["member_list"] = population.member_list.model_dump(mode="json")
            if item.kind == "materials":
                payload = _observation_payload(population)
                rows = len(population.observations)
                provenance["row_meaning"] = (
                    "original observation display rows; includes missing observations and repeats. "
                    "selection_eligible reports adopted category inclusion separately from source "
                    "validity; use sample members for the selected common sample"
                )
            elif item.kind == "context":
                payload = {
                    "foundation": connections.provenance(),
                    "objects": connections.objects(
                        object_ids=list(
                            dict.fromkeys(o.object_key for o in population.observations)
                        )
                    ),
                }
                provenance["foundation"] = payload["foundation"]
                provenance["row_meaning"] = "installed original and adopted object attributes"
                rows = len(payload["objects"])
            else:
                from grammosaic.data.exploration.sampling import (
                    sample_variables,
                    select_population_sample,
                )

                payload = select_population_sample(
                    foundation,
                    population,
                    population.observations,
                    sample_variables(population.query),
                )
                payload["coverage_stages"] = coverage_stages(population, payload)
                payload["read_assets_id"] = foundation.id
                provenance["query"]["matching_language_source"] = item.matching_language_source
                provenance["row_meaning"] = payload["candidate_unit"]
                provenance["matching"] = payload["matching"]
                rows = payload["counts"]["candidate_units"]
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "prediction_frame":
            from grammosaic.research.prediction_frames import prediction_frame

            payload, provenance = prediction_frame(service, owner, research_id, item)
            rows = len(payload["rows"])
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "pairing_scenario":
            from grammosaic.research.pairing_review import scenario_data

            overview, members = scenario_data(
                service, owner, research_id, item.scenario_ref, "members"
            )
            from grammosaic.research.pairing_scenarios import changed_links

            payload = {
                "overview": overview,
                "members": members,
                "changed_links": changed_links(members),
            }
            provenance = {
                key: overview[key]
                for key in ("sample_ref", "scenario_ref", "matching", "read_assets_id")
            }
            rows = len(members)
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "common_sample" and item.audit is not None:
            from grammosaic.research.sample_diagnosis import diagnose_sample

            payload = diagnose_sample(
                service,
                owner,
                research_id,
                AuditQuery(sample_ref=item.sample_ref, audit=item.audit),
                mount=True,
            )
            provenance = {
                k: payload[k] for k in ("sample_ref", "unit", "read_assets_id", "sample_reading")
            }
            provenance.update(
                weighting="members",
                row_meaning={
                    "candidates": "unweighted selected candidates before joint filtering",
                    "corresponding": (
                        "unweighted selected corresponding units before joint filtering"
                    ),
                    "joint": "unweighted selected complete units within this sample",
                }[item.audit.base],
            )
            rows = len(payload["rows"])
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "common_sample":
            from grammosaic.research.common_samples import materialize, source_categories
            from grammosaic.research.comparison_binding import resolve_selection
            item, comparison = resolve_selection(service, owner, research_id, item)
            payload = materialize(
                service, owner, research_id, item.sample_ref, weighting=item.weighting,
                estimate_query=item if item.estimate else None, comparison=comparison, mount=True,
            )
            for key, categories in source_categories(service, payload["columns"]).items():
                payload["columns"][key]["source_categories"] = categories
            provenance = {
                key: payload[key]
                for key in (
                    "sample_ref",
                    "unit",
                    "weighting",
                    "match_filter",
                    "read_assets_id",
                    "matching",
                )
            }
            if comparison:
                payload["comparison"] = comparison
                if comparison.get("outcome_id") and payload["unit"] == "language_society_pair":
                    from grammosaic.research.contribution_readings import contribution_summary

                    support = contribution_summary(payload["members"], comparison["outcome_id"])
                    payload["outcome_support"] = provenance["outcome_support"] = support
                provenance["comparison"] = comparison
                provenance["sample_reading"] = {
                    "design": item.design.model_dump(),
                    "weighting": item.weighting,
                }
            if item.estimate:
                provenance["sample_reading"]=payload["sample_reading"]
                provenance["estimate"]=payload["estimate"]
            if item.cell or item.column_ids:
                projection, indices, denominator = tabulate(
                    payload["columns"], payload["members"], item, expand=not item.cell
                )
                payload.update(projection)
                if item.cell:
                    payload["numerator_indices"] = list(indices)
                    if item.metric:
                        payload["denominator_indices"] = list(denominator)
                provenance["sample_reading"] = projection.get("sample_reading") or {
                    **provenance.get("sample_reading", {}),
                    "axes": item.column_ids,
                    "weighting": item.weighting,
                }
            rows = payload["count"]
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "observations":
            from grammosaic.data.exploration.reader import read_observations

            query = ExplorationQuery(
                variables=item.measurement_ids,
                society_collection_id=item.society_collection_id,
                **(item.scope or CombinedMaterialScope()).model_dump(),
            )
            unavailable = [
                identifier
                for identifier in item.measurement_ids
                if identifier not in service.evidence.cards
            ]
            if unavailable:
                raise InvalidInputError(
                    "Observation files require public source measurement IDs; "
                    "for research-derived measurements use kind='materials' with explicit "
                    "material_ids. Unavailable source IDs: " + ", ".join(unavailable)
                )
            population = read_observations(foundation, service.evidence, query)
            payload = _observation_payload(population)
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt, rows = "json", len(population.observations)
            provenance = {key: payload[key] for key in ("read_assets_id", "query", "variables")}
            provenance["reading"] = "public_source"
            provenance["materials"] = []
            provenance["row_meaning"] = (
                "original observation display rows; includes missing observations and repeats"
            )
        elif item.kind == "source_table":
            from grammosaic.data.sources.domain_files import read_source_table

            payload = read_source_table(
                foundation,
                item.source,
                table=item.table,
                columns=item.columns,
                record_ids=item.record_ids,
                filters=[(f.column, f.values) for f in item.filters or ()],
            )
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
            rows = len(payload["rows"] if item.table is not None else payload["tables"])
            provenance = {
                key: payload[key]
                for key in (
                    "source",
                    "source_identity",
                    "source_database_sha256",
                    "read_assets_id",
                    "foundation",
                )
                if key in payload
            }
            provenance.update(
                table=payload.get("table"),
                record_ids=item.record_ids,
                **({"filters": [f.model_dump() for f in item.filters]} if item.filters else {}),
                row_meaning="original table row"
                if item.table is not None
                else "source table schema",
            )
            if item.table is None:
                provenance["tables"] = [table["table"] for table in payload["tables"]]
            else:
                provenance.update(source_table_summary(payload))
        elif item.kind == "attributes":
            try:
                objects = connections.attributes(object_ids=item.object_keys)
            except KeyError as error:
                raise ConflictError("Unknown foundation object IDs: " + str(error)) from error
            payload = {
                "foundation": connections.provenance(),
                "objects": objects,
            }
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt, rows = "json", len(payload["objects"])
            provenance = {
                "foundation": payload["foundation"],
                "object_ids": item.object_keys,
                "row_meaning": (
                    "published source objects and current saved foundation associations"
                ),
            }
        elif item.kind == "phylogeny" and not item.reference_ids:
            from .relationship_inputs import mount_relationships

            payload=mount_relationships(service,owner,research_id,foundation,item)
            provenance={k:payload[k] for k in (
                "foundation","read_assets_id","sample_ref","scenario_ref","column_id","summary"
            )}
            provenance["row_meaning"]=(
                "Joint members, in sample order, with distinct original locations and tree "
                "references. No new outcomes or exclusions."
            )
            rows=len(payload["members"])
            data=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode()
            fmt="json"
        elif item.kind == "phylogeny":
            payload = {
                "foundation": connections.provenance(),
                "phylogeny": connections.phylogeny(item.reference_ids),
            }
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
            provenance = {
                "foundation": payload["foundation"],
                "reference_ids": item.reference_ids,
                "row_meaning": (
                    "saved foundation root paths and supplemental branches for explicit references"
                ),
            }
        elif item.kind == "matching":
            payload = connections.matching(item.language_source, item.society_collection_id)
            payload = {"foundation": connections.provenance(), **payload}
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt, rows = "json", len(payload["matches"])
            provenance = {
                "foundation": payload["foundation"],
                "profile": payload["profile"],
                "language_source": item.language_source,
                "society_collection_id": item.society_collection_id,
                "row_meaning": (
                    "saved foundation assignments including unmatched societies; "
                    "all source languages retained"
                ),
            }
        elif item.kind == "chart_members":
            from grammosaic.research.chart_records import table_fields
            from grammosaic.research.code_views import read_visual_selection

            selection = read_visual_selection(
                service, owner, research_id, item.run_id, item.artifact_name, item.selection_ids
            )
            source_runs = code_images.selection_runs(item.run_id, selection)
            grants = code_images.dependencies(*scope, source_runs)
            tables, excluded = {}, {}
            for mark in selection.items:
                members = [source for source in mark.sources if source.sample_members]
                if not any(s.member_role != "excluded" for s in members):
                    raise InvalidInputError(f"Mark {mark.label!r} has no declared sample members")
                for source in members:
                    key = source.table_key()
                    destination = excluded if source.member_role == "excluded" else tables
                    table = destination.setdefault(key, {
                        **table_fields(key, serialized=True), "sha256": source.sha256,
                        "columns": source.selection.columns, "rows": {},
                    })
                    for index, values in zip(
                        source.selection.row_indices, source.selection.rows, strict=True
                    ):
                        row = table["rows"].setdefault(index, {
                            "row_index": index, "values": values, "memberships": [],
                        })
                        membership = {"mark_id": mark.id, "group": source.member_group,
                                      "glottocode_column": source.glottocode_column}
                        if source.society_key_column:
                            membership["society_key_column"] = source.society_key_column
                        if source.language_key_column:
                            membership["language_key_column"] = source.language_key_column
                        if source.member_unit:
                            membership["member_unit"] = source.member_unit
                        if source.member_role:
                            membership["member_role"] = source.member_role
                        if membership not in row["memberships"]:
                            row["memberships"].append(membership)
            for table in (*tables.values(), *excluded.values()):
                table["rows"] = [table["rows"][i] for i in sorted(table["rows"])]
            payload = {
                "tables": list(tables.values()),
                "excluded_tables": list(excluded.values()),
                "encoding": selection.encoding,
                "source_sha256": selection.source_sha256,
                "marks": [
                    mark.model_dump(mode="json", exclude={"sources", "members", "linked_rows"})
                    | {"plot_rows": [
                        index for src in mark.sources
                        if src.table_key() == (
                            selection.encoding["source"]["run_id"],
                            selection.encoding["source"]["artifact_name"],
                        )
                        for index in src.selection.row_indices
                    ]}
                    for mark in selection.items
                ],
            }
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt, rows = "json", sum(len(t["rows"]) for t in payload["tables"])
            provenance = item.model_dump(exclude={"name", "kind"})
            provenance["source_runs"] = sorted(source_runs)
        elif item.kind == "recovery_file":
            grants = code_images.dependencies(*scope, [item.run_id])
            data, saved = code.recovery_input(
                service, owner, research_id, item.run_id, item.filename
            )
            fmt = path_format(item.filename)
            provenance = {
                "run_id": item.run_id,
                "checkpoint" if saved.checkpoint else "failed_output": saved.model_dump(),
                "requires_validation": True,
            }
        elif item.kind == "knowledge":
            from grammosaic.research.knowledge.assets import mount
            data, fmt, rows, provenance = mount(service,owner,research_id,item)
        elif item.kind == "project_file":
            from grammosaic.research.projects import read_member, textual_member

            project, member, data = read_member(
                *scope, item.project_id, item.revision, item.path
            )
            if textual_member(data, member.path) is None:
                raise InvalidInputError("请选择项目中的文本文件。图文资料请从已登记的原件读取。")
            fmt = path_format(member.path)
            if fmt not in {"csv", "tsv", "json"}:
                fmt = "text"
            provenance = {
                "project_file": {
                    "project_id": project.id, "revision": project.revision,
                    "path": member.path, "sha256": member.sha256,
                },
            }
        elif item.kind == "upload":
            from grammosaic.research.files import verified_original

            original, data = verified_original(service, owner, research_id, item.file_id)
            grants = code_images.upload_dependencies(*scope, original, data)
            fmt = path_format(original["filename"], original["media_type"])
            provenance = {
                "upload": original,
                "reading": (
                    "public_download" if original.get("public_source") else "user_uploaded_original"
                ),
            }
        else:
            manifest = None
            if item.source_pointer is not None:
                from grammosaic.research.code_results import result_source

                if item.row_indices is not None or item.pointer is not None:
                    raise InvalidInputError("请使用保存的原件位置或指定记录中的一种。")
                manifest = item.model_dump(include={"run_id", "artifact_name", "source_pointer"})
                location = result_source(
                    service,
                    owner,
                    research_id,
                    item.run_id,
                    item.artifact_name,
                    item.source_pointer,
                )
                item = item.model_copy(update={**location, "source_pointer": None})
            grants = code_images.dependencies(
                *scope, [item.run_id, manifest["run_id"]] if manifest else [item.run_id]
            )
            data, artifact = code.calculation_input(
                service, owner, research_id, item.run_id, item.artifact_name
            )
            media_type = artifact.media_type
            fmt = {
                "text/csv": "csv",
                "text/tab-separated-values": "tsv",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
                "application/json": "json",
                "text/html": "html",
                "image/svg+xml": "svg",
                "text/plain": "text",
            }.get(media_type, "binary")
            provenance = {
                "run_id": item.run_id,
                "artifact": artifact.model_dump(mode="json"),
                "media_type": media_type,
            }
            if manifest:
                provenance["via_result"] = manifest
            if item.row_indices is not None or item.pointer is not None:
                from grammosaic.research.code_results import select_bytes

                data, rows = select_bytes(
                    data, item.artifact_name, row_indices=item.row_indices, pointer=item.pointer
                )
                provenance["selection"] = item.model_dump(
                    include={"row_indices", "pointer"},
                    exclude_none=True,
                )
        # Explicit logical names never become arbitrary host paths or overlap reserved files.
        if grants:
            provenance["image_dependencies"] = grants
        target = directory / item.name
        borrowed = item.kind == "knowledge" and provenance.get("borrowed")
        target.write_bytes(b"" if borrowed else data)
        target.chmod(0o444)
        layout = (
            json_layout(payload)
            if fmt == "json" and payload is not None
            else file_layout(data, fmt)
        )
        if item.kind == "matching":
            layout["selection_rule"] = payload["selection_rule"]
            layout["observation_join"] = {
                "observations[].object_key": {
                    "language": "matches[].language_object_id",
                    "society": "matches[].society_object_id",
                },
                "assigned_rows": "matches[].state == 'matched'",
            }
        if item.kind in {"observations", "materials"}:
            from grammosaic.data.exploration.foundation_reading import observation_column_sources

            layout["column_sources"] = observation_column_sources(
                {variable.unit for variable in population.variables}
            )
        resolved.append(
            ResolvedCodeFile(
                name=item.name,
                kind=item.kind,
                path="/work/files/" + item.name,
                format=fmt,
                size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                rows=rows,
                provenance=provenance,
                layout=layout,
                preview=None if borrowed else file_preview(data, fmt, payload),
                read_examples=read_examples(
                    "/work/files/" + item.name, fmt,
                    upload=data if item.kind in {"upload", "project_file"} else None,
                ),
            )
        )
    if seal:
        directory.chmod(0o555)
    return resolved
