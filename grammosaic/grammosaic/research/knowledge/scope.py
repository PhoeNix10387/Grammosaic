"""Preserve native records and reported contexts; do not infer independent observations."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from unicodedata import normalize

from research_data.observation_context import observation_context

from grammosaic.data.sources.foundation import snapshot_version
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError

_PUBLIC_TABLE_ROW = re.compile(r"/rows/(0|[1-9]\d*)(?:/values(?:/([^/]+))?)?")


def _address(source, table, ordinal, field=None, record=None, works=None):
    if (
        not isinstance(source, dict)
        or not source.get("source")
        or not source.get("version")
        or not table
        or not ordinal
    ):
        raise InvalidInputError("无法确定原数据库版本、表及记录位置。")
    address = {
        "type": "public",
        "source": source["source"],
        "version": source["version"],
        "table": table,
        "ordinal": ordinal,
    }
    if record is not None:
        address["record"] = str(record)
    if field:
        address["field"] = field
    if works:
        address["works"] = works
    return address


def sample_address(value, pointer):
    # observation_evidence uses positions within the returned page. Only the
    # native location identifies the underlying row across pages and readings.
    match = re.fullmatch(
        r"/data/value/(observation_evidence/observations|formation_rows)/(\d+)(?:/inputs/(\d+))?(?:/(value|raw_code|raw_value))?",
        pointer,
    )
    if not match:
        return None
    source = (
        value.get("observation_evidence", {}).get("observations")
        if match[1].startswith("observation")
        else value.get("formation_rows")
    )
    if not source or int(match[2]) >= len(source):
        return None
    row = source[int(match[2])]
    if match[3]:
        row = row["inputs"][int(match[3])]
    loc = row.get("location") or {}
    if not loc.get("ordinal"):
        return None
    path = loc.get("path")
    field = path[0] if path and len(path) == 1 and isinstance(path[0], str) else None
    address = _address(
        loc.get("source") or row.get("source"),
        loc.get("table"),
        loc["ordinal"],
        field,
        row.get("observation_id"),
        row.get("source_works"),
    )
    if path and not field:
        address["path"] = path
    return address


def public_record(item, data, pointer):
    match = _PUBLIC_TABLE_ROW.fullmatch(pointer)
    if item.kind != "source_table" or not match:
        raise InvalidInputError("请指定公共原表中的实际记录，例如 /rows/0/values/value。")
    payload = json.loads(data)
    index = int(match[1])
    if index >= len(payload.get("rows", [])):
        raise NotFoundError("选定的记录不在运行时使用的表中。")
    field = match[2].replace("~1", "/").replace("~0", "~") if match[2] else None
    record = payload["rows"][index]
    fields = record["values"]
    if field and field not in fields:
        raise InvalidInputError("该次输入没有所选字段。")
    evidence = observation_context(payload["source"], fields)
    source = {"source": payload["source"], "version": snapshot_version(payload["source_identity"])}
    address = _address(
        source,
        payload["table"],
        record["ordinal"],
        field,
        record["source_id"],
        evidence.get("source_works"),
    )
    return {
        "source_address": address,
        "value": fields[field] if field else fields,
        "sha256": item.sha256,
        "observation_evidence": evidence,
    }


def native_identity(address):
    if address["type"] == "public":
        return {
            k: address[k]
            for k in ("type", "source", "version", "table", "ordinal", "field", "path")
            if k in address
        }
    if address["type"] == "publication":
        return {
            k: address[k]
            for k in ("type", "release", "document_id", "file_sha256", "identity")
            if k in address
        }
    return address


def reread(service, address):
    """A verified public record can be read without opening its initial study."""
    from grammosaic.data.sources.domain_files import read_source_table

    if address["type"] != "public" or address.get("path"):
        raise InvalidInputError("这个位置没有可独立读取的公共原表记录。")
    assets = service.exploration_assets()
    try:
        result = read_source_table(
            assets,
            address["source"],
            table=address["table"],
            columns=[address["field"]] if address.get("field") else None,
            filters=[("_source_row", [str(address["ordinal"])])],
        )
    except (KeyError, ValueError) as error:
        raise ConflictError("这版原表或对应字段已不可用。") from error
    if snapshot_version(result["source_identity"]) != address["version"]:
        raise ConflictError("在用资料库的版本已经变化，不能替代这版原始记录。")
    rows = result["rows"]
    if (
        len(rows) != 1
        or rows[0]["ordinal"] != address["ordinal"]
        or (address.get("record") and rows[0]["source_id"] != address["record"])
    ):
        raise ConflictError("原记录的位置或标识与保存时不同。")
    return {"source_address": address, "value": rows[0]["values"]}


def _label(s):
    return " ".join(normalize("NFKC", s).casefold().split())


def _works(source):
    address = source["address"]
    if address["type"] == "publication":
        if address.get("work_id"):
            yield "literature:" + address["work_id"]
        if address.get("doi"):
            yield "doi:" + _label(address["doi"]).removeprefix("https://doi.org/")
    if address["type"] == "public":
        for work in address.get("works", []):
            yield ":".join([address["source"], address["version"], work])
    for item in source.get("context", {}).get("works", []):
        key = _label(item).removeprefix("https://doi.org/").removeprefix("doi:")
        yield ("doi:" if re.match(r"10\.\d+/", key) else "identified:") + key


def compare_sources(left, right):
    """Same book, same passage and same field observation are distinct relations."""
    sources = []
    matches = []
    for row in (left, right):
        linked = defaultdict(list)
        contexts = []
        for i, s in enumerate(row.payload["sources"]):
            linked["location", s["key"]].append(i)
            for work in set(_works(s)):
                linked["work", work].append(i)
            if ctx := s.get("context"):
                contexts.append({"index": i, "scope": ctx, "role": s.get("role")})
                if ctx.get("observation"):
                    linked["identified_observation", _label(ctx["observation"])].append(i)
        sources.append(contexts)
        matches.append(linked)
    a, b = matches
    overlap = [
        dict(by=label, key=value, left=a[label, value], right=b[label, value])
        for label, value in sorted(a.keys() & b.keys())
    ]
    return {
        "left": sources[0],
        "right": sources[1],
        "overlap": overlap,
        "independence": "not_inferred",
        "scope_equivalence": "not_inferred",
    }
