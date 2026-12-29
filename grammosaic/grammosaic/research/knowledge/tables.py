"""Keyed coding versions. Project user-selected columns; never collapse repeated objects."""

from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path

from sqlalchemy import select

from grammosaic.data.sources.record_files import delimited_rows
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.knowledge import assets
from grammosaic.research.knowledge.models import SourceChoice, TableInfo
from grammosaic.research.knowledge.sources import locate
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import CodeRecordLinks, StudyKnowledgeRow


def parse(data, fmt="csv"):
    try:
        rows = delimited_rows(data, fmt)
        names = next(rows, [])
        if not names or len(set(names)) != len(names):
            raise InvalidInputError("编码表必须有可区分的表头。")
        records = [dict(zip(names, r, strict=True)) for r in rows]
        return names, records
    except (csv.Error, ValueError, UnicodeError) as exc:
        raise InvalidInputError("请核对表头、分隔符和记录宽度，不能按完整表读取。") from exc


def csv_bytes(names, records):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(names)
    writer.writerows([row[key] for key in names] for row in records)
    return text.getvalue().encode()


def undetermined_codes(table):
    """Resolve a code in its edition and field, preserving exact CSV strings."""
    unknown = {field: set(values) for field, values in table["unknown"].items()}
    zero_markers = {v["column"] for v in table.get("labels", []) if v["code"] == ""}

    def unavailable(field, value):
        if value in unknown.get(field, ()):
            return True
        if value == "":
            return field not in zero_markers
        return not value.strip()

    return unavailable


def project(records, table):
    if not records:
        raise InvalidInputError("所选表没有可定位的记录。")
    names = set(table.fields)
    if not names.issuperset(table.key) or len(set(table.key)) != len(table.key):
        raise InvalidInputError("请在所存字段中包括完整的记录键。")
    if not names.issuperset(table.unknown) or any(
        not names.issuperset(link.columns) for link in table.links
    ):
        raise InvalidInputError("未定值及来源关系只能声明在所选字段上。")
    labels = {(item.column, item.code) for item in table.labels}
    if len(labels) != len(table.labels) or any(column not in names for column, _ in labels):
        raise InvalidInputError(
            "每个分类名称应对应表内一列的一个取值。同一列的同一值只能命名一次。"
        )
    zero_markers = [item.column for item in table.labels if item.code == ""]
    for field in zero_markers:
        if "" in table.unknown.get(field, ()):
            raise InvalidInputError(f"{field} 列的空串同时有分类名称和未定声明。请只保留一种。")
    seen = set()
    for i, row in enumerate(records):
        missing = names.difference(row)
        if missing:
            raise InvalidInputError(f"原表第 {i + 1} 条没有所选字段 " + ", ".join(sorted(missing)))
        # CSV writes a null as an empty field. Avoid turning it into an observed code.
        for field in zero_markers:
            if row[field] is None:
                raise InvalidInputError(
                    f"第 {i + 1} 条 {field} 列为空值，空串已用作分类。请另设未定码。"
                )
        key = tuple("" if row[col] is None else str(row[col]) for col in table.key)
        if key in seen or not all(k.strip() for k in key):
            raise InvalidInputError(f"第 {i + 1} 条对象键缺失或重复。请保留可区分实际记录的字段。")
        if any(isinstance(row[f], float) and not math.isfinite(row[f]) for f in names):
            raise InvalidInputError("非有限数值须明确编码为未定。")
        seen.add(key)
    return csv_bytes(table.fields, records)


def _material(ctx, ref, selected):
    """Use the existing adopted-material reader, including user transformations."""
    from grammosaic.data.exploration.formation import source_record_id
    from grammosaic.data.exploration.observation_evidence import observation_evidence
    from grammosaic.research.exploration_inputs import exploration_inputs
    from grammosaic.research.knowledge.sources import fingerprint
    from grammosaic.research.material_description import read_material_population
    from grammosaic.research.objects import ResearchExplorationQuery
    from grammosaic.research.transforms import saved_products

    service, owner, study = ctx
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        material = next(
            (m for m in record.payload["materials"] if m["id"] == ref.material_id), None
        )
        if not material or not material.get("adoption"):
            raise InvalidInputError("请选择本研究当前已采用的材料。")
        query = ResearchExplorationQuery(
            variables=[ref.material_id], society_collection_id=ref.society_collection_id
        )
        inputs = exploration_inputs(session, study, record.payload, query)
        definition = inputs.columns[0][1].measurement_ref
        products = saved_products(session, study, inputs)
    population = read_material_population(
        service.exploration_assets(), service.evidence, query, inputs, products
    )
    fields = (
        "object_key",
        "object_id",
        "name",
        "glottocode",
        "observation_id",
        "ordinal",
        "raw_value",
        "raw_code",
        "physical_state",
        "value",
        "status",
        "transform_reason",
        "source",
        "source_version",
        "selection_eligible",
        "variable_id",
    )
    rows = []
    card, = population.variables
    for row in population.observations:
        record = {key: getattr(row, key) for key in fields}
        if "record_key" in selected:
            record["record_key"] = source_record_id(
                card.column_id, row.object_key, row.ordinal, row.observation_id
            )
        if "record_kind" in selected:
            record["record_kind"] = observation_evidence(card, row).record_kind
        rows.append(record)
    return (
        rows,
        fingerprint([population.read_assets_id, material["adoption"], rows]),
        material["adoption"],
        definition,
    )


def _lineage(ctx, ref, records):
    service, owner, study = ctx
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        links = session.scalars(
            select(CodeRecordLinks).filter_by(run_id=ref.run_id, output=ref.artifact_name)
        )
        found = {}
        for link in links:
            if len(link.positions) != len(records):
                raise ConflictError("输出行和脚本的原行关系数量不同，不能沿用这份关系。")
            found.setdefault(link.mount, {})[link.column] = link.positions
        return found


def _adjust(ctx, table):
    from grammosaic.research.knowledge.store import local

    ref = table.origin
    service, owner, study = ctx
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        parent = local(session, study, ref.id)
        source, records = table_data(session, parent)
        links = (
            json.loads(assets.read_bytes(session, parent, "links.json"))
            if source["linked_inputs"]
            else {}
        )
        rule = parent.payload.get("criterion_id")
    if table.key != source["key"] or table.unit != source["unit"]:
        raise InvalidInputError("局部修订需保留原来的单位和记录键。更换对象时请另存新表。")
    changes = {tuple(x.key): x for x in ref.adjustments}
    if len(changes) != len(ref.adjustments):
        raise InvalidInputError("请合并同一条记录的局部调整。")
    rows = []
    positions = []
    edited = {}
    for index, row in enumerate(records):
        adjustment = changes.pop(tuple(row[k] for k in table.key), None)
        if adjustment:
            if adjustment.exclude:
                continue
            if not set(adjustment.values) <= (set(table.fields) - set(table.key)) & set(row):
                raise InvalidInputError("局部修订只适用于选定的非键字段。")
            if set(adjustment.values).intersection(source.get("source_fields", ())):
                raise InvalidInputError("请把改判写入研究取值或状态列，保留记录定位与原码。")
            for field, value in adjustment.values.items():
                if row[field] != value:
                    edited.setdefault(field, []).append(len(rows))
            row.update(adjustment.values)
        rows.append(row)
        positions.append(index)
    if changes:
        raise InvalidInputError("部分调整所指的记录键不在该版原表中。")
    # A correction to one row must not quietly turn the other rows' unknown
    # codes into observations, or erase the meaning of a stable category.
    unknown = {k: v for k, v in source["unknown"].items() if k in table.fields}
    unknown.update(table.unknown)
    from grammosaic.research.knowledge.models import CodeMeaning

    provided = {(v.column, v.code) for v in table.labels}
    labels = [
        CodeMeaning(**v)
        for v in source.get("labels", [])
        if v["column"] in table.fields and (v["column"], v["code"]) not in provided
    ]
    fields = table.model_copy(update={"labels": labels + table.labels, "unknown": unknown})
    lineage = {
        mount: {name: [values[i] for i in positions] for name, values in columns.items()}
        for mount, columns in links.items()
    }
    return fields, rows, source, positions, edited, lineage, rule


def prepare(ctx, draft, chosen):
    """Read and verify selected immutable sources before opening a write transaction."""
    from grammosaic.research.code import calculation_input
    from grammosaic.research.files import verified_original

    anchors = list(chosen)
    data = {}
    table = draft.table
    payload = {}
    if not table:
        return anchors, payload, data
    for link in table.links:
        if link.source_index is not None and link.source_index >= len(anchors):
            raise InvalidInputError("原行关系指向了未选中的出处。")
    ref = table.origin
    recipe = original = None
    criterion = None
    relations = {}
    target = None
    source_fields = []
    if ref.kind == "manual":
        records = ref.records
    elif ref.kind == "edition":
        table, records, source, positions, edited, relations, parent_rule = _adjust(ctx, table)
        original = source["sha256"]
        source_fields = [k for k in source.get("source_fields", ()) if k in table.fields]
        payload["base_positions"] = positions
        # Store addresses only. Later correction checks need no table or script reads.
        payload["edited_positions"] = edited
        if not table.criterion_id:
            criterion = source.get("criterion")
            if parent_rule:
                payload["criterion_id"] = parent_rule
        target = RecordTarget(kind="knowledge", id=ref.id)
    elif ref.kind == "material":
        records, original, adoption, measurement = _material(ctx, ref, table.fields)
        source_fields = [
            k for k in table.fields if k not in {"value", "status", "transform_reason"}
        ]
        target = RecordTarget(kind="measurement", id=measurement.id, version=measurement.digest)
        payload["material_basis"] = {"id": ref.material_id, "adoption": adoption}
    else:
        if ref.kind == "upload":
            file, raw = verified_original(*ctx, ref.file_id)
            name = file["filename"]
            target = RecordTarget(kind="upload", id=file["id"], version=file["sha256"])
        else:
            raw, _ = calculation_input(*ctx, ref.run_id, ref.artifact_name)
            name = ref.artifact_name
            target = RecordTarget(kind="code", id=ref.run_id, artifact_name=name)
        fmt = Path(name).suffix.lower()[1:]
        if fmt not in {"csv", "tsv"}:
            raise InvalidInputError("可从 CSV 或 TSV 保存编码，其他格式可先用工作区整理。")
        original = assets.digest(raw)
        _, records = parse(raw, fmt)
        if ref.kind == "artifact":
            recipe, scripts = assets.program(ctx, ref.run_id, name)
            payload["local_program"] = ref.run_id
            data.update(scripts)
            relations = _lineage(ctx, ref, records)
    if relations:
        data["links.json"] = assets.to_bytes(relations)
    if target:
        if not any(x.target == target for x in anchors):
            anchors.append(locate(ctx, SourceChoice(target=target)))
        payload["table_origin"] = target.model_dump(mode="json", exclude_none=True)
    data["table.csv"] = project(records, table)
    info = TableInfo(
        **table.model_dump(exclude={"origin", "criterion_id"}),
        rows=len(records),
        origin=ref.kind,
        sha256=assets.digest(data["table.csv"]),
        original_sha256=original,
        criterion=criterion,
        recipe=recipe,
        linked_inputs=sorted(relations),
        adjustments=getattr(ref, "adjustments", []),
        source_fields=source_fields,
    )
    payload["table"] = info.model_dump(mode="json", exclude_none=True)
    return anchors, payload, data


def finalize(session, service, owner, study, draft, payload):
    from grammosaic.research.knowledge.store import local

    if basis := payload.get("material_basis"):
        record = service.owned(session, owner, study)
        current = next((m for m in record.payload["materials"] if m["id"] == basis["id"]), {})
        if current.get("adoption") != basis["adoption"]:
            raise ConflictError("材料版本已经变化。请核对这次要保存的输入。")
    if draft.table and (identity := draft.table.criterion_id):
        rule = local(session, study, identity)
        if rule.kind != "criterion":
            raise InvalidInputError("请选择本研究的一份比较判据。")
        payload["table"]["criterion"] = {
            "title": rule.title,
            "version": rule.revision,
            **{
                k: rule.payload[k]
                for k in ("statement", "scope", "protocol", "unresolved")
                if k in rule.payload
            },
        }
        payload["criterion_id"] = identity
    elif "criterion_id" in payload:
        local(session, study, payload["criterion_id"])


def table_data(session, row):
    table = row.payload.get("table")
    if not table:
        raise InvalidInputError("这条记录没有编码表。")
    raw = assets.read_bytes(session, row, "table.csv", table["sha256"])
    return table, parse(raw)[1]


def accessible(session, owner, study, identity):
    from grammosaic.research.knowledge.personal import edition

    row = session.scalar(select(StudyKnowledgeRow).filter_by(research_id=study, id=identity))
    return row if row is not None else edition(session, owner, identity)


def page(service, owner, study, query, *, assistant=False):
    from grammosaic.research.knowledge.access import track

    with service.database.session() as session:
        service.require_owner(session, owner, study)
        row = accessible(session, owner, study, query.id)
        info, records = table_data(session, row)
        indexes = query.rows if query.rows is not None else range(len(records))
        if any(i >= len(records) for i in indexes):
            raise InvalidInputError("所选记录超出此版的编码范围。")
        fields = (
            list(dict.fromkeys(info["key"] + query.fields))
            if query.fields
            else list(info["fields"])
        )
        if not set(fields + list(query.match)).issubset(info["fields"]):
            raise InvalidInputError("请从此版的字段中选择。")
        matches = [i for i in indexes if all(records[i][k] == v for k, v in query.match.items())]
        stop = query.offset + query.limit
        positions = matches[query.offset : stop]
        lineage = (
            json.loads(assets.read_bytes(session, row, "links.json"))
            if info["linked_inputs"]
            else {}
        )
        results = []
        for i in positions:
            item = {"index": i, "values": {f: records[i][f] for f in fields}}
            if lineage:
                item["original_rows"] = {
                    mount: {key: values[i] for key, values in columns.items()}
                    for mount, columns in lineage.items()
                }
            if isinstance(row, StudyKnowledgeRow):
                item["target"] = {"kind": "knowledge", "id": row.id, "row_indices": [i]}
            results.append(item)
        if assistant and not isinstance(row, StudyKnowledgeRow):
            track(session, study, [row.id], assistant)
        return {
            "id": row.id,
            "collection": "study" if isinstance(row, StudyKnowledgeRow) else "personal",
            "complete_file": assets.table_file(row.id),
            "columns": fields,
            "records": results,
            "total": len(matches),
            "next_offset": stop if stop < len(matches) else None,
        }
