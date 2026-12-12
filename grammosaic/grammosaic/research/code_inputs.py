"""Resolve public data and research products into immutable code input files."""

import base64
import csv
import hashlib
import io
import json
import math
from itertools import islice
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, model_validator

from grammosaic.data.exploration.sampling import coverage_stages
from grammosaic.data.exploration.types import ExplorationQuery, MatchingLanguageSource
from grammosaic.data.samples.analysis_wide import VERSION as WIDE_VERSION
from grammosaic.data.samples.analysis_wide_reader import WideQuery
from grammosaic.data.sources.domain_files import PublicSource
from grammosaic.data.sources.record_files import delimited_rows, read_record_json, text_encoding
from grammosaic.errors import AssetChangedError, ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import PlanScope


class NamedInput(Model):
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


class MaterialsInput(NamedInput):
    """Read explicit saved material adoptions and their saved scopes."""

    kind: Literal["materials", "context", "sample"]
    material_ids: list[str] = Field(min_length=1)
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
    scope: PlanScope | None = None
    society_collection_id: str | None = Field(default=None, min_length=1)


class RawFieldFilter(Model):
    column: str = Field(min_length=1)
    values: list[str] = Field(min_length=1, description="Match one of these exact source cell values.")


class SourceTableInput(NamedInput):
    """JSON object. Native fields are under rows[].values. Omit table for the database's table and column directory."""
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
        if self.table is None and (self.columns is not None or self.record_ids is not None or self.filters):
            raise ValueError("A column or record selection requires a source table")
        return self


class CommonSampleInput(NamedInput):
    kind: Literal["common_sample"]
    sample_ref: str = Field(min_length=1, description="Mount exact previously evaluated members, with original identities and values.")
    weighting: Literal["members", "equal_language"] = "members"


class PairingScenarioInput(NamedInput):
    kind: Literal["pairing_scenario"]
    scenario_ref: str = Field(min_length=1, description="Saved pairing comparison with both member sets, observations and weights.")


class AttributesInput(NamedInput):
    kind: Literal["attributes"]
    object_keys: list[str] = Field(min_length=1)


class MatchingInput(NamedInput):
    kind: Literal["matching"]
    language_source: Literal["grambank", "wals"]
    society_collection_id: str = Field(min_length=1)


class PhylogenyInput(NamedInput):
    kind: Literal["phylogeny"]
    reference_ids: list[str] = Field(min_length=1)


class PreparationInput(NamedInput):
    kind: Literal["preparation"]
    preparation_job_id: str = Field(
        min_length=1,
        validation_alias=AliasChoices("preparation_job_id", "preparation_id"),
        description="Owned preparation work ID from a saved code_input reference.",
    )
    content_digest: str | None = Field(
        default=None, min_length=1, description="Optional assertion of the original frozen content."
    )
    query: WideQuery | None = Field(
        default=None, description="Omit or use null for the complete original frozen rows."
    )


def preparation_code_input(preparation_job_id: str, content_digest: str) -> dict:
    return PreparationInput(
        kind="preparation",
        name=f"preparation-{preparation_job_id}.csv",
        preparation_job_id=preparation_job_id,
        content_digest=content_digest,
    ).model_dump(mode="json")


def preparation_mount(job):
    return {
        "preparation_job_id": job["id"],
        "content_digest": job.get("source_preparation_id"),
        "code_input": preparation_code_input(job["id"], job["source_preparation_id"])
        if (
            job["status"] == "ready"
            and job.get("ordinary_version") == WIDE_VERSION
            and job.get("source_preparation_id")
        )
        else None,
    }


class ArtifactInput(NamedInput):
    kind: Literal["artifact"]
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1)


class ChartMembersInput(NamedInput):
    """Union of declared member rows per original table, with mark and group membership retained."""

    kind: Literal["chart_members"]
    run_id: str = Field(min_length=1)
    artifact_name: str = Field(min_length=1)
    selection_ids: list[str] = Field(min_length=1)


class FrozenRunInput(NamedInput):
    """Mount an existing input by its original name. Its original JSON, CSV or other format is retained."""

    kind: Literal["run_input"]
    run_id: str = Field(min_length=1)


class UploadInput(NamedInput):
    kind: Literal["upload"]
    file_id: str = Field(min_length=1)


class ModelInput(NamedInput):
    kind: Literal["model_input"]
    input_job_id: str = Field(min_length=1)


class PosteriorInput(NamedInput):
    kind: Literal["posterior"]
    result_id: str = Field(min_length=1)


CodeFileInput = Annotated[
    MaterialsInput
    | ObservationsInput
    | SourceTableInput
    | CommonSampleInput
    | PairingScenarioInput
    | AttributesInput
    | MatchingInput
    | PhylogenyInput
    | PreparationInput
    | ArtifactInput
    | ChartMembersInput
    | FrozenRunInput
    | UploadInput
    | ModelInput
    | PosteriorInput,
    Field(discriminator="kind"),
]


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
        "pairing_scenario",
        "observations",
        "source_table",
        "attributes",
        "matching",
        "phylogeny",
        "preparation",
        "artifact",
        "chart_members",
        "upload",
        "model_input",
        "posterior",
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
            "read_only=True, data_only=False)"
        )
        r = f"value <- readxl::read_excel({quoted})"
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


def path_format(filename):
    from pathlib import Path

    suffix = Path(filename).suffix.lower().removeprefix(".")
    return "text" if suffix in {"txt", "md"} else suffix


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


def resolve_files(service, owner, research_id, requests, directory):
    from grammosaic.research import code

    directory.mkdir()
    resolved = []
    populations = {}
    previous_files = {}
    foundation = None
    connections = None
    for item in requests:
        if item.kind == "run_input":
            if item.run_id not in previous_files:
                fields = code.read_run_fields(service, owner, research_id, item.run_id, "resolved_files")
                previous_files[item.run_id] = {
                    f["name"]: ResolvedCodeFile.model_validate(f) for f in fields["resolved_files"]
                }
            original = previous_files[item.run_id].get(item.name)
            if original is None:
                raise InvalidInputError(f"Choose a resolved_files name from run {item.run_id}")
            path = code._safe_file(code._root(service, item.run_id) / "files", original.name)
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != original.sha256:
                raise ConflictError("Saved code input changed")
            target = directory / original.name
            target.write_bytes(data)
            target.chmod(0o444)
            # Downstream adoption and sample readers use the original kind and provenance.
            if original.preview is None:
                original = original.model_copy(update={"preview": file_preview(data, original.format)})
            resolved.append(original)
            continue
        rows = None
        payload = None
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
            from grammosaic.research.material_description import read_material_population
            from grammosaic.research.measurement_interpretations import exploration_inputs
            from grammosaic.research.objects import ResearchExplorationQuery
            from grammosaic.research.transforms import saved_products

            selection = (tuple(item.material_ids), item.society_collection_id)
            if selection not in populations:
                with service.database.session() as session:
                    record = service.owned(session, owner, research_id)
                    saved = {m["id"]: m for m in record.payload["materials"]}
                    if not set(item.material_ids) <= saved.keys():
                        raise ConflictError(
                            "Code inputs require saved materials from this research"
                        )
                    materials = [saved[mid] for mid in item.material_ids]
                    service.validate_measurements(
                        record,
                        list(
                            {m["measurement"]["id"]: m["measurement"] for m in materials}.values()
                        ),
                    )
                    requested = ResearchExplorationQuery(
                        variables=item.material_ids,
                        society_collection_id=item.society_collection_id,
                    )
                    inputs = exploration_inputs(session, research_id, record.payload, requested)
                    products = saved_products(session, research_id)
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
            if item.kind == "materials":
                payload = population.model_dump(mode="json")
                payload["coverage_stages"] = coverage_stages(population)
                rows = len(population.observations)
                provenance["row_meaning"] = (
                    "original observation display rows; includes missing observations and repeats. "
                    "selection_eligible reports adopted category inclusion separately from source "
                    "validity; use sample members for the selected common sample"
                )
            elif item.kind == "context":
                payload = {
                    "foundation": connections.provenance(),
                    "objects": connections.attributes(
                        object_ids=list(
                            dict.fromkeys(o.object_key for o in population.observations)
                        )
                    ),
                }
                provenance["foundation"] = payload["foundation"]
                provenance["row_meaning"] = "installed original and adopted object attributes"
                rows = len(payload["objects"])
            else:
                from grammosaic.data.exploration.sampling import sample_variables, select_sample

                payload = select_sample(
                    population.variables,
                    population.observations,
                    sample_variables(population.query),
                    foundation,
                    society_collection_id=population.query.society_collection_id,
                    matching_language_source=item.matching_language_source,
                )
                payload["coverage_stages"] = coverage_stages(population, payload)
                payload["read_assets_id"] = foundation.id
                provenance["query"]["matching_language_source"] = item.matching_language_source
                provenance["row_meaning"] = payload["candidate_unit"]
                provenance["matching"] = payload["matching"]
                rows = payload["counts"]["candidate_units"]
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "pairing_scenario":
            from grammosaic.research.pairing_review import scenario_data

            overview, members = scenario_data(service, owner, research_id, item.scenario_ref, "members")
            payload = {"overview": overview, "members": members}
            provenance = {key: overview[key] for key in ("sample_ref", "scenario_ref", "matching", "read_assets_id")}
            rows = len(members)
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "common_sample":
            from grammosaic.research.common_samples import materialize
            payload = materialize(service, owner, research_id, item.sample_ref, weighting=item.weighting)
            provenance = {key: payload[key] for key in ("sample_ref", "unit", "weighting", "match_filter", "read_assets_id", "matching")}
            rows = payload["count"]
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "observations":
            from grammosaic.data.exploration.reader import read_observations

            query = ExplorationQuery(
                variables=item.measurement_ids,
                society_collection_id=item.society_collection_id,
                **(item.scope or PlanScope()).model_dump(),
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
            payload = population.model_dump(mode="json")
            payload["coverage_stages"] = coverage_stages(population)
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
                table=item.table,
                record_ids=item.record_ids,
                **({"filters": [f.model_dump() for f in item.filters]} if item.filters else {}),
                row_meaning="original table row"
                if item.table is not None
                else "source table schema",
            )
            if item.table is None:
                provenance["tables"] = [table["table"] for table in payload["tables"]]
            else:
                provenance["columns"] = payload["columns"]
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
        elif item.kind == "preparation":
            from grammosaic.app.preparations.read_requests import WideRead
            from grammosaic.app.preparations.review import FrozenAccessError, FrozenReviewService

            identity = item.preparation_job_id
            mount = f"Preparing code input {item.name!r} for preparation_job_id={identity!r}"
            try:
                owned = service.preparations.get(owner, research_id, identity)
            except NotFoundError as error:
                raise NotFoundError(
                    f"{mount}: no owned preparation job found. "
                    "Copy the saved code_input or use its preparation_job_id. "
                    "The frozen content digest identifies the data."
                ) from error
            if owned["status"] != "ready":
                raise ConflictError(
                    f"{mount}: preparation job is {owned['status']}; expected ready."
                )
            if not owned.get("source_preparation_id"):
                raise ConflictError(f"{mount}: preparation job has no frozen content binding.")
            if item.content_digest and item.content_digest != owned["source_preparation_id"]:
                raise ConflictError(f"{mount}: frozen content_digest does not match this job.")
            query = item.query or WideQuery()
            command = WideRead(
                source_preparation_id=owned["source_preparation_id"],
                preparation_id=owned.get("preparation_id"),
                expected_generation=owned["generation"],
                query=query,
            )
            reader = FrozenReviewService(service.preparations, None)

            def export(r, frozen_query=query):
                return {
                    "csv": r.export_csv(frozen_query),
                    "binding": r.binding().model_dump(mode="json"),
                    "schema": r.schema(),
                }

            try:
                value = reader._read(
                    owner,
                    research_id,
                    identity,
                    command,
                    export,
                    lambda value, **fields: {**fields, **value},
                    invalid_query=True,
                )
            except FrozenAccessError as error:
                issue = error.issues[0]
                detail = f"{issue.stage} ({error.code}). {issue.message}"
                raise ConflictError(f"{mount}: {detail}") from error
            data = value.pop("csv").encode()
            rows = sum(1 for _ in csv.DictReader(io.StringIO(data.decode())))
            fmt = "csv"
            provenance = {
                **value,
                "content_digest": owned["source_preparation_id"],
                "query": query.model_dump(mode="json"),
            }
        elif item.kind in {"model_input", "posterior"}:
            payload, provenance, rows = scientific_file(service, owner, research_id, item)
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt = "json"
        elif item.kind == "chart_members":
            from grammosaic.research.code_views import read_visual_selection

            selection = read_visual_selection(
                service, owner, research_id, item.run_id, item.artifact_name, item.selection_ids
            )
            tables = {}
            for mark in selection.items:
                members = [source for source in mark.sources if source.sample_members]
                if not members:
                    raise InvalidInputError(f"Mark {mark.label!r} has no declared sample members")
                for source in members:
                    key = source.reference.run_id, source.reference.artifact_name
                    table = tables.setdefault(key, {
                        "run_id": key[0], "artifact_name": key[1],
                        "columns": source.selection.columns, "rows": {},
                    })
                    for index, values in zip(source.selection.row_indices, source.selection.rows, strict=True):
                        row = table["rows"].setdefault(index, {
                            "row_index": index, "values": values, "memberships": [],
                        })
                        membership = {"mark_id": mark.id, "group": source.member_group,
                                      "glottocode_column": source.glottocode_column}
                        if source.member_unit:
                            membership["member_unit"] = source.member_unit
                        if source.member_role:
                            membership["member_role"] = source.member_role
                        if membership not in row["memberships"]:
                            row["memberships"].append(membership)
            for table in tables.values():
                table["rows"] = [table["rows"][i] for i in sorted(table["rows"])]
            payload = {"tables": list(tables.values())}
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            fmt, rows = "json", sum(len(t["rows"]) for t in payload["tables"])
            provenance = item.model_dump(exclude={"name", "kind"})
        elif item.kind == "upload":
            from grammosaic.research.files import verified_original

            original, data = verified_original(service, owner, research_id, item.file_id)
            fmt = path_format(original["filename"])
            provenance = {"upload": original, "reading": "user_uploaded_original"}
        else:
            path, media_type = code.read_artifact(
                service, owner, research_id, item.run_id, item.artifact_name
            )
            data = path.read_bytes()
            original = code.read_run(service, owner, research_id, item.run_id)
            artifact = next(a for a in original.artifacts if a.name == item.artifact_name)
            if hashlib.sha256(data).hexdigest() != artifact.sha256:
                raise ConflictError("Saved code artifact changed")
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
        # Explicit logical names never become arbitrary host paths or overlap reserved files.
        target = directory / item.name
        target.write_bytes(data)
        target.chmod(0o444)
        layout = json_layout(payload) if fmt == "json" and payload is not None else file_layout(data, fmt)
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
            from grammosaic.data.sources.foundation import FoundationData

            if isinstance(foundation, FoundationData):
                layout["column_sources"] = observation_column_sources(
                    {variable.unit for variable in population.variables}
                )
        elif item.kind == "preparation":
            layout["column_sources"] = {
                column: meaning
                for column, meaning in provenance["schema"].get("column_sources", {}).items()
                if column in layout.get("columns", [])
            }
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
                preview=file_preview(data, fmt, payload),
                read_examples=read_examples(
                    "/work/files/" + item.name, fmt, upload=data if item.kind == "upload" else None
                ),
            )
        )
    directory.chmod(0o555)
    return resolved


def scientific_file(service, owner, research_id, item):
    """Export only the exact owned sealed input or existing joint draws; never calculate."""
    from research_methods.models.binary.posterior import read_shared_posterior

    from grammosaic.modeling.methods import additive_service

    relationships = service.relationships
    if item.kind == "model_input":
        owned = relationships.resolve_input(owner, research_id, item.input_job_id)
        input_id = owned["value"]["input_id"]
        _, binding, _ = relationships._input_binding(
            owner, research_id, item.input_job_id, input_id
        )
        directory = relationships._path(binding["directory"])
        metadata = relationships._read(
            additive_service.read_input, directory, expected_input_id=input_id
        )
        # read_input validates this manifest and every original artifact's checksum.
        manifest = json.loads((directory / "manifest.json").read_text())
        artifacts = {}
        for name, checksum in manifest["files"].items():
            path = directory / name
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != checksum:
                raise ConflictError("Frozen model input artifact changed during export")
            if path.suffix == ".json":
                artifact = {"format": "json", "value": json.loads(raw)}
            elif path.suffix == ".mtx":
                artifact = {"format": "matrix_market", "text": raw.decode()}
            elif path.suffix == ".csv":
                artifact = {"format": "csv", "text": raw.decode()}
            else:
                # Retain native prepared R objects losslessly without invoking a runtime.
                artifact = {"format": "base64", "bytes": base64.b64encode(raw).decode("ascii")}
            artifacts[name] = {"sha256": checksum, **artifact}
        identity = {
            "input_job_id": item.input_job_id,
            "input_id": input_id,
            "plan_id": owned["plan"]["id"],
            "plan_revision": owned["plan"]["revision"],
        }
        return (
            {"identity": identity, "input": metadata, "manifest": manifest, "artifacts": artifacts},
            {
                **identity,
                "artifact_count": len(artifacts),
                "row_meaning": (
                    "original sealed scientific input; matrix axes and mappings in input/artifacts"
                ),
            },
            None,
        )

    owned = relationships.resolve_result(owner, research_id, item.result_id)
    input_id = owned["value"]["input"]["input_id"]
    result_id = owned["value"]["result_id"]
    _, binding, _, run_id = relationships._result_binding(
        owner, research_id, item.result_id, input_id, result_id
    )
    directory = relationships._path(binding["directory"])
    try:
        result = additive_service.read_result(
            directory, expected_input_id=input_id, expected_result_id=result_id
        )
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise AssetChangedError("原拟合结果未通过完整性校验，无法导出后验样本。") from error
    contributions = json.loads((directory / "input-contributions.json").read_text())
    posterior = read_shared_posterior(
        directory,
        input_id=input_id,
        binding=result.joint_posterior,
        contributions=contributions,
        specification=result.specification.model_dump(mode="json"),
    )
    identity = {
        "result_id": item.result_id,
        "content_result_id": result_id,
        "run_id": run_id,
        "input_job_id": owned["input_job_id"],
        "input_id": input_id,
        "posterior_sha256": result.joint_posterior.sha256,
    }
    axes = {
        "linear_predictors": ["saved_joint_draw", "language_keys"],
        "hyperparameter_draws.values": ["same_saved_joint_draw", "hyperparameter_draws.names"],
        "observed_y": ["language_keys"],
        "focal_global_coefficients": (
            "category/continuous blocks keyed by original parameter name; each value has "
            "the same saved_joint_draw axis"
        ),
        "family_coefficients": (
            "each enabled block uses [saved_joint_draw, original family latent column]; "
            "families are sorted unique contribution family_root values; coefficient columns "
            "are family-major, then the original normalized Helmert contrast direction "
            "(one direction for a continuous term); see original terms/specification"
        ),
        "response_scale": "Bernoulli logit; expit(eta) is the conditional probability of event y=1",
        "linear_predictor_conditioning": "original observed design with all fitted latent effects",
        "draw_order": "original stored order; rows across draw arrays are the same joint draw",
        "observation_model": posterior["observation_model"],
    }
    return (
        {
            "identity": identity,
            "axes": axes,
            "posterior": posterior,
            "conditioning": {
                "specification": result.specification.model_dump(mode="json"),
                "bindings": result.bindings.model_dump(mode="json"),
                "terms": owned["value"]["input"]["terms"],
                "contributions": contributions,
                "fit_runtime": result.runtime,
            },
        },
        {
            **identity,
            "draws": posterior["draws"],
            "languages": len(posterior["language_keys"]),
            "observation_model": posterior["observation_model"],
            "sampling_seed": posterior["sampling_seed"],
            "row_meaning": "one original saved joint posterior draw; no resampling",
        },
        posterior["draws"],
    )
