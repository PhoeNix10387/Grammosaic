"""Resolve a chosen original once. Never identify records by language or by cell value."""

import hashlib
import json

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research.knowledge.models import Anchor
from grammosaic.research.objects import RecordTarget
from grammosaic.research.table_locations import table_target, unique_column, upload_table


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def canonical(ctx, target):
    """Translate a receipt position back to the native file, table cell or publication."""
    from grammosaic.research.cited_objects import cited_objects
    from grammosaic.research.evidence_readings import (
        original_evidence_location,
        read_saved_evidence,
        resolve_owned,
    )

    if target.kind not in {"passage", "observation", "measurement"} or target.version:
        return target, None
    if target.kind == "measurement" and target.id in ctx[0].evidence.cards:
        # A public catalogue ID denotes the installed definition, never a
        # chapter or one of its examples. Freeze its version on selection.
        ref = ctx[0].source_measurement_reading(target.id).measurement_ref
        return target.model_copy(update={"version": ref.digest}), None
    saved = read_saved_evidence(*ctx, target.id)
    if saved.get("result_ref") != target.id or saved.get("research_id") != ctx[2]:
        raise NotFoundError()
    pointer = target.pointer or "/data"
    if pointer != "/data" and not pointer.startswith("/data/"):
        raise InvalidInputError("请选择实际读到的来源位置。")
    try:
        reference = target.id + "#" + pointer
        resolve_owned(*ctx, saved, reference)
        if saved.get("tool") == "evidence.result":
            saved, address = original_evidence_location(
                saved, lambda root: read_saved_evidence(*ctx, root), reference
            )
            root, _, pointer = address.partition("#")
            if not saved or saved.get("research_id") != ctx[2] or saved.get("result_ref") != root:
                raise NotFoundError()
            pointer = pointer or "/data"
            target = target.model_copy(update={"id": root, "pointer": pointer})
            resolve_owned(*ctx, saved, address)
        locations = cited_objects(saved, pointer, for_write=True)
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise NotFoundError("无法定位这处记录。") from exc
    if len(locations) == 1 and locations[0].kind in {
        "upload",
        "code",
        "common_sample",
        "message",
        "knowledge",
    }:
        return locations[0], None
    return target.model_copy(update={"pointer": pointer}), saved


def _from_receipt(saved, target):
    from grammosaic.research.evidence_readings import upload_reading

    value = saved["data"].get("value") or {}
    if saved["tool"] == "research.files" and isinstance(value, dict):
        item = value.get("file") or {}
        if not item.get("sha256"):
            raise InvalidInputError("请选择上传原件中的具体位置。")
        address = {"type": "upload", "sha256": item["sha256"]}
        if path := (item.get("archive") or {}).get("path"):
            address["member"] = path
        if target.pointer.startswith("/data/value/rows/"):
            # Sheet-specific readings retain the sheet as well as original row numbers.
            selected = table_target(
                RecordTarget(kind="upload", id=item["id"]),
                upload_table(value),
                target.pointer.removeprefix("/data/value"),
            )
            if selected is None:
                raise InvalidInputError("请在原表中选择可唯一定位的行和列。")
            address["rows"] = selected.row_indices
            if value.get("sheet"):
                address["sheet"] = value["sheet"]
            if selected.column:
                address["field"] = selected.column
        elif data := upload_reading(value, target.pointer):
            address.update(data["reading"]["location"])
            if len(address) == 2:
                address["pointer"] = target.pointer
        else:
            raise InvalidInputError("请选择具体的原文、记录或单元格。")
        return address
    if saved["tool"] == "exploration.sample" and isinstance(value, dict):
        from grammosaic.research.knowledge.scope import sample_address

        return sample_address(value, target.pointer)
    if saved["tool"] == "variables.source":
        from grammosaic.research.knowledge.scope import document_address

        return document_address(saved["data"], target.pointer)
    return None


def _text(content):
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for value in content:
            yield from _text(value)
    elif isinstance(content, dict):
        for key in (
            "text",
            "quote",
            "hit",
            "content",
            "passage",
            "passages",
            "source_text",
            "section",
            "document",
            "source_details",
        ):
            yield from _text(content.get(key))


def _table_value(trace):
    table, field = trace.original.get("table"), trace.target.column
    if not table:
        return None
    if field:
        cols = table["columns"]
        if not unique_column(cols, field):
            raise InvalidInputError("所选字段在原表中无法唯一定位。")
        index = cols.index(field)
        if any(len(row) <= index for row in table["rows"]):
            raise InvalidInputError("所选记录中缺少这个字段。")
        cells = [row[index] for row in table["rows"]]
        return cells[0] if len(cells) == 1 else cells
    return {"columns": table["columns"], "rows": table["rows"]}


def locate(ctx, choice):
    return _locate(ctx, choice, *canonical(ctx, choice.target))


def _available_definitions(saved, pointer):
    """Use the definition pinned in the reading, not a catalogue hash or today's version."""
    from grammosaic.data.measurements.models import ContentReference

    data = saved["data"]
    if saved["tool"] == "variables.read":
        readings = (
            (f"/data/items/{i}", item, "definition")
            for i, item in enumerate(data.get("items") or [])
        )
    else:
        readings = [("/data/value", data.get("value"), "measurement")]
    for path, item, field in readings:
        if not isinstance(item, dict):
            continue
        # Interpretations, publications, and source table metadata are not
        # definitions, even if returned alongside the same measurement.
        if pointer in {"/data", "/data/items", path}:
            selected = f"{path}/{field}"
        elif any(
            pointer == key or pointer.startswith(key + "/")
            for key in (f"{path}/{field}", path + "/measurement_ref")
        ):
            selected = pointer
        else:
            continue
        try:
            ref = ContentReference.model_validate(item.get("measurement_ref"))
        except ValueError:
            yield None
            continue
        definition = item.get(field)
        if not isinstance(definition, dict) or definition.get("id") != ref.id:
            yield None
            continue
        yield {
            "type": "measurement", "source": ref.id, "version": ref.digest, "pointer": selected
        }


def input_addresses(ctx, choice):
    """Describe available inputs without claiming that they contributed to an output row."""
    from grammosaic.research.knowledge.scope import feature_addresses

    target, saved = canonical(ctx, choice.target)
    if (
        saved
        and saved["tool"] in {"variables.read", "measurement.read"}
        and (definitions := list(_available_definitions(saved, target.pointer)))
    ):
        return definitions
    if saved and saved["tool"] == "data.connections" and target.kind == "observation":
        value = saved["data"].get("value")
        if isinstance(value, dict) and value.get("kind") == "object_features":
            return list(feature_addresses(value, target.pointer)) or [None]
    origin = _locate(ctx, choice, target, saved)
    address = origin.address
    if address.get("local"):
        return [None]
    return [{
        **address,
        "source": address.get("source") or address.get("measurement") or origin.label,
        "version": address.get("version") or address.get("sha256") or origin.key,
    }]


def _locate(ctx, choice, target, saved):
    from grammosaic.research.evidence_trace import read_original

    if target.kind not in {
        "passage",
        "observation",
        "upload",
        "message",
        "code",
        "common_sample",
        "measurement",
        "record",
        "input",
        "knowledge",
        "inquiry",
    }:
        raise InvalidInputError("请引用一处原件、明确的研究记录或计算结果。")
    trace = read_original(*ctx, target)
    target = trace.target
    excerpt = _table_value(trace)
    meta = trace.original
    address = None
    if target.kind in {"upload", "code", "knowledge"} and meta.get("sha256"):
        address = {"type": target.kind, "sha256": meta["sha256"]}
        if meta.get("path"):
            address["member"] = meta["path"]
        if target.row_indices:
            address["rows"] = target.row_indices
        if target.column:
            address["field"] = target.column
        if target.pointer:
            address["pointer"] = target.pointer
        if target.selection_ids:
            address["marks"] = target.selection_ids
        if target.kind in {"code", "knowledge"}:
            address["execution"] = fingerprint([ctx[2], target.id, target.artifact_name])
    elif target.kind == "input":
        if not meta.get("source_address"):
            raise InvalidInputError("请在实际读取的公共原表中选定一条记录或一个字段。")
        address = meta["source_address"]
        excerpt = meta.get("value")
    elif target.kind == "measurement" and target.version:
        address = {"type": "measurement", "measurement": target.id, "version": target.version}
        if target.pointer:
            address["pointer"] = target.pointer
    elif trace.publication:
        address = {
            "type": "publication",
            **trace.publication.model_dump(
                mode="json", exclude={"result_ref", "classification"}, exclude_none=True
            ),
        }
    elif saved:
        address = _from_receipt(saved, target)
        if address and address["type"] == "public":
            excerpt = meta.get("value", meta.get("text"))
    if not address:
        # A local coordinate is still useful even when the source cannot be
        # resolved outside the study. Never expose the originating study ID.
        address = {
            "type": target.kind,
            "local": fingerprint([ctx[2], target.model_dump(mode="json", exclude_none=True)]),
        }
    if excerpt is None and saved and address["type"] == "upload" and address.get("rows"):
        excerpt = meta.get("value", meta.get("text"))
    if choice.quote is not None:
        # A table may be returned with its edition's statement and neighbouring
        # cells. Only the data at the chosen address may support a quotation.
        if target.row_indices or target.column or address.get("rows"):
            selected = excerpt.get("rows", excerpt) if isinstance(excerpt, dict) else excerpt
        else:
            selected = [
                excerpt, meta.get("text"), meta.get("value"), meta.get("web_excerpt"),
                meta.get("passages"),
            ]
        if not any(choice.quote in text for text in _text(selected)):
            raise InvalidInputError("引文未出现在所选位置。可选择更准确的原文，或将转述写入注释。")
        excerpt = choice.quote
    from grammosaic.research.knowledge.scope import native_identity

    identity = native_identity(address)
    return Anchor(
        key=fingerprint(identity),
        label=trace.title,
        address=address,
        target=target,
        role=choice.role,
        citation=choice.citation,
        described_by=choice.described_by,
        context=choice.context,
        rights=choice.rights,
        excerpt=excerpt,
    )


def source_key(ctx, target: RecordTarget):
    from grammosaic.research.knowledge.models import SourceChoice

    return locate(ctx, SourceChoice(target=target)).key
