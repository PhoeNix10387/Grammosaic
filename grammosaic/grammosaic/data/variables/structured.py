"""Shared variable definitions for source reading, exploration and preparation."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from grammosaic.platform.contracts import Model


class DefinitionText(Model):
    kind: Literal["chapter", "wiki"]
    text: str


class VariableMeaning(Model):
    name: str
    definition: str | None
    definition_status: Literal["present", "chapter", "missing", "pending"]
    additional_definitions: list[DefinitionText] = Field(default_factory=list)
    topics: dict[str, Any] = Field(default_factory=dict)
    source_notes: dict[str, Any] = Field(default_factory=dict)
    source_context: dict[str, Any] = Field(default_factory=dict)


class VariableValues(Model):
    declared_type: str | None
    datatype: Any = None
    unit: str | None
    codes: list[dict[str, Any]] = Field(default_factory=list)
    declared_values: dict[str, Any] | None = None
    missing_markers: list[Any] | None = None


class VariableRecords(Model):
    unit: str
    field_role: Literal[
        "candidate_measurement", "supporting_field", "record_identity", "nested_record"
    ]
    kind: str | None
    nested_fields: dict[str, Any] = Field(default_factory=dict)
    field_paths: list[str] = Field(default_factory=list)


class VariableReading(Model):
    table: str
    selector: dict[str, Any]
    value_path: list[str]
    code_field: str | None
    object_field: str
    object_table: str
    object_key: str
    glottocode_field: str | None


class VariableCard(Model):
    version: Literal["structured-variable-card-v1"] = "structured-variable-card-v1"
    id: str
    database: Literal["wals", "grambank", "dplace", "autotyp"]
    source_version: str | None
    meaning: VariableMeaning
    values: VariableValues
    records: VariableRecords
    reading: VariableReading
    limitations: list[str] = Field(default_factory=list)
    source_field_coverage: dict[str, Any] | None = None
    source_metadata: dict[str, Any]
    value_semantics: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def _column(schema: dict, term: str, *, required: bool = True) -> dict | None:
    columns = [
        column
        for column in schema.get("tableSchema", {}).get("columns", [])
        if str(column.get("propertyUrl", "")).endswith("#" + term)
    ]
    if len(columns) == 1:
        return columns[0]
    if not columns and not required:
        return None
    raise ValueError(f"Expected one CLDF {term} column")


def _reference(schema: dict, column: str) -> dict:
    references = [
        key["reference"]
        for key in schema.get("tableSchema", {}).get("foreignKeys", [])
        if key.get("columnReference") == [column]
    ]
    if len(references) != 1 or len(references[0].get("columnReference", [])) != 1:
        raise ValueError(f"Expected one single-column source reference for {column}")
    return references[0]


def _cldf_reading(card: dict, tables: dict) -> tuple[VariableReading, dict]:
    candidates = []
    for table, schema in tables.items():
        if not str(schema.get("dc:conformsTo", "")).endswith("#ValueTable"):
            continue
        parameter = _column(schema, "parameterReference")
        reference = _reference(schema, parameter["name"])
        if reference["resource"] == card["source_table"]:
            candidates.append((table, schema, parameter))
    if len(candidates) != 1:
        raise ValueError("Expected one observation table for the selected variable")
    table, schema, parameter = candidates[0]
    value = _column(schema, "value")
    code = _column(schema, "codeReference", required=False)
    entity = _column(schema, "languageReference")
    reference = _reference(schema, entity["name"])
    entity_table = reference["resource"]
    glottocode = _column(tables[entity_table], "glottocode", required=False)
    return (
        VariableReading(
            table=table,
            selector={parameter["name"]: card["parameter"]["ID"]},
            value_path=[value["name"]],
            code_field=code["name"] if code else None,
            object_field=entity["name"],
            object_table=entity_table,
            object_key=reference["columnReference"][0],
            glottocode_field=glottocode["name"] if glottocode else None,
        ),
        value,
    )


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def describe_variable(card: dict, tables: dict, preparation: dict | None = None) -> VariableCard:
    """Restructure published information without selecting a model representation or encoding.

    Source material remains complete in source_metadata. Reading bindings identify source-local
    rows and objects; a Glottocode field does not establish a cross-database correspondence.
    """
    source = card["database"]
    if source not in {"wals", "grambank", "dplace", "autotyp"}:
        raise ValueError(f"Unsupported variable-card source: {source}")
    if not card["id"].startswith(source + ":"):
        raise ValueError("Variable identity disagrees with its source")
    parameter = card["parameter"]
    context = card.get("context", {})
    documentation = card.get("documentation", {})
    preparation = preparation or {}
    provenance = preparation.get("provenance", {})
    source_version = provenance.get("commit") or provenance.get("version")
    if not source_version:
        source_version = card.get("source_snapshot") or (
            Path(preparation["source"]).name if preparation.get("source") else None
        )

    definition = _text(parameter.get("Description")) or _text(parameter.get("description"))
    status = (
        "pending"
        if definition and "<pending>" in definition.lower()
        else ("present" if definition else "missing")
    )
    additional = []
    chapter = _text(context.get("chapter_text"))
    if chapter:
        if definition is None:
            definition, status = chapter, "chapter"
        else:
            additional.append(DefinitionText(kind="chapter", text=chapter))
    wiki = _text((context.get("wiki") or {}).get("text"))
    if wiki:
        additional.append(DefinitionText(kind="wiki", text=wiki))
    topics = {}
    for key, value in (
        ("category", parameter.get("category")),
        ("area", context.get("area")),
        ("feature_groupings", context.get("feature_groupings")),
    ):
        if value is not None:
            topics[key] = deepcopy(value)
    annotations = {
        key: deepcopy(parameter[key])
        for key in (
            "Boundness",
            "Flexivity",
            "Gender_or_Noun_Class",
            "Informativity",
            "Locus_of_Marking",
            "Word_Order",
        )
        if parameter.get(key) is not None
    }
    if annotations:
        topics["source_annotations"] = annotations

    if source == "autotyp":
        table = card["source_table"]
        fields = (tables[table].get("metadata") or {}).get("fields", {})
        register = (tables["Register"].get("metadata") or {}).get("fields", {})
        if "LID" not in fields or "LID" not in register:
            raise ValueError("AUTOTYP reading requires the declared source LID binding")
        if parameter["ID"] not in fields:
            raise ValueError("AUTOTYP field is absent from its table metadata")
        reading = VariableReading(
            table=table,
            selector={},
            value_path=[parameter["ID"]],
            code_field=None,
            object_field="LID",
            object_table="Register",
            object_key="LID",
            glottocode_field="Glottocode" if "Glottocode" in register else None,
        )
        value_column = {}
    else:
        reading, value_column = _cldf_reading(card, tables)
    column_spec = parameter.get("ColumnSpec") or {}
    missing = column_spec.get("null", value_column.get("null"))
    if missing is not None and not isinstance(missing, list):
        missing = [missing]
    result = VariableCard(
        id=card["id"],
        database=source,
        source_version=source_version,
        meaning=VariableMeaning(
            name=parameter.get("Name") or parameter["ID"],
            definition=definition,
            definition_status=status,
            additional_definitions=additional,
            topics=topics,
            source_notes={
                key: deepcopy(parameter[key])
                for key in ("comment", "source_comment", "changes")
                if parameter.get(key) is not None
            },
            source_context={
                key: deepcopy(value)
                for key, value in context.items()
                if key not in {"chapter_text", "wiki", "area", "feature_groupings"}
            },
        ),
        values=VariableValues(
            declared_type=parameter.get("type") or parameter.get("data"),
            datatype=deepcopy(column_spec.get("datatype", value_column.get("datatype"))),
            unit=parameter.get("unit"),
            codes=deepcopy(card.get("codes", [])),
            declared_values=deepcopy(parameter.get("values")),
            missing_markers=deepcopy(missing),
        ),
        records=VariableRecords(
            unit=card.get("unit_of_record")
            or (
                "source table record; inspect nested/repeated observations"
                if source == "autotyp"
                else "society observation"
                if source == "dplace"
                else "language observation"
            ),
            field_role=card.get("field_role", "candidate_measurement"),
            kind=parameter.get("kind"),
            nested_fields=deepcopy(parameter.get("fields", {})),
            field_paths=deepcopy(card.get("field_paths", [])),
        ),
        reading=reading,
        limitations=deepcopy(documentation.get("warnings", [])),
        source_field_coverage=deepcopy(card.get("source_field_coverage")),
        source_metadata=deepcopy(card),
    )
    if source in {"grambank", "wals", "dplace"}:
        from grammosaic.data.variables.value_semantics import build_semantics

        result.value_semantics = build_semantics(result)
    return result
