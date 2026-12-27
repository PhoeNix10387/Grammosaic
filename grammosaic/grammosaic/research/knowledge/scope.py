"""Preserve native records and reported contexts; do not infer independent observations."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from unicodedata import normalize

from research_data.observation_context import observation_context

from grammosaic.data.sources.foundation import snapshot_version
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.passages import split_span

_PUBLIC_TABLE_ROW = re.compile(r"/rows/(0|[1-9]\d*)(?:/values(?:/([^/]+))?)?")


def _address(source, table, ordinal, field=None, record=None, works=None):
    if (
        not isinstance(source, dict)
        or not source.get("source")
        or not source.get("version")
        or not table
        or type(ordinal) is not int
        or ordinal < 1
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


def feature_addresses(value, pointer):
    """Enumerate only native observations under the selected object-feature reading."""
    items = value.get("items") or []
    root = "/data/value/items"
    for i, item in enumerate(items):
        path = f"{root}/{i}"
        all_rows = pointer in ("/data", "/data/value", root, path, path + "/observations")
        if not all_rows and not pointer.startswith(path + "/observations/"):
            continue
        observations = item.get("observations") or []
        if not observations:
            # No observation has been supplied for this measurement.
            yield None
        for j, observation in enumerate(observations):
            prefix = f"{path}/observations/{j}"
            if not all_rows and pointer != prefix and not pointer.startswith(prefix + "/"):
                continue
            location = observation.get("source_location") or {}
            field = None
            if pointer.startswith(prefix + "/raw_record/"):
                field = pointer.removeprefix(prefix + "/raw_record/").split("/")[0]
                field = field.replace("~1", "/").replace("~0", "~")
            elif pointer == prefix + "/raw_code":
                # Only the explicit measurement reading carries this native
                # field. A general catalogue reading may expose a derived code.
                record = observation.get("raw_record") or {}
                if "code_id" in record and observation.get("raw_code") == record["code_id"]:
                    field = "code_id"
            elif pointer == prefix + "/raw_value":
                fields = location.get("path")
                if fields and len(fields) == 1 and isinstance(fields[0], str):
                    field = fields[0]
            try:
                address = _address(
                    location.get("source"), location.get("table"), location.get("ordinal"),
                    field, observation.get("observation_id"),
                )
            except InvalidInputError:
                yield None
                continue
            # A whole list is not the same coordinate as its first observation.
            address["pointer"] = prefix if all_rows else pointer
            yield address


def _selected_document(items, path):
    if not isinstance(items, list):
        return None
    match = re.fullmatch(
        r"/data/items/(0|[1-9][0-9]{0,17})(?:/source_details(?:/(section|document)(?:/text)?)?)?",
        path,
    )
    if match and int(match[1]) < len(items):
        item = items[int(match[1])]
    elif path in {"/data", "/data/items"} and len(items) == 1:
        item = items[0]
    else:
        return None
    details = item.get("source_details") if isinstance(item, dict) else None
    if not isinstance(details, dict) or details.get("publication"):
        return None
    parts = [k for k in ("section", "document") if details.get(k)]
    if len(parts) != 1 or (match and match[2] not in (None, parts[0])):
        return None
    return details, parts[0]


def document_address(data, pointer):
    """Identify returned source text, never a directory of potential readings."""
    path, span = split_span(pointer or "")
    selected = _selected_document(data.get("items"), path)
    if not selected:
        return None
    details, kind = selected
    part = details[kind]
    source = details.get("source") or {}
    if not isinstance(part, dict) or not isinstance(source, dict):
        return None
    text = part.get("text")
    database, version = source.get("database"), source.get("version")
    document = part.get("document_id")
    if (
        not all(isinstance(v, str) and v.strip() for v in (text, database, version, document))
        or hashlib.sha256(text.encode()).hexdigest() != part.get("content_sha256")
        or not re.fullmatch(r"[\w.-]+", database)
        or not re.fullmatch(r"[\w.+-]+", version)
        or not re.fullmatch(re.escape(database) + r":document:[\w.:%~-]+", document)
    ):
        return None
    address = dict(
        type="document", source=database, version=version, document_id=document,
        record=document, content_sha256=part["content_sha256"],
    )
    if kind == "section":
        section = part.get("section_id")
        prefix = document.replace(":document:", ":section:", 1)
        pattern = re.escape(prefix) + r":[0-9]+"
        if not isinstance(section, str) or not re.fullmatch(pattern, section):
            return None
        address.update(record=section, section_id=section)
    if span:
        if not path.endswith("/text") or not 0 <= span[0] < span[1] <= len(text):
            return None
        if span != (0, len(text)):
            address["text_range"] = list(span)
    citation = details.get("bibliography")
    url = citation.get("url") if isinstance(citation, dict) else None
    if isinstance(url, str) and re.fullmatch(
        r"https://(?:grambank\.clld\.org/parameters|d-place\.org/parameters|wals\.info/chapter)"
        r"/[\w.%~-]+", url,
    ):
        address["url"] = url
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


def public_address(payload, record, *, field=None, works=None):
    """A native row keeps its original ordinal under filtering, projection and reordering."""
    source = {"source": payload["source"], "version": snapshot_version(payload["source_identity"])}
    return _address(
        source, payload["table"], record["ordinal"], field, record["source_id"], works
    )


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
    address = public_address(payload, record, field=field, works=evidence.get("source_works"))
    return {
        "source_address": address,
        "value": fields[field] if field else fields,
        "sha256": item.sha256,
        "observation_evidence": evidence,
    }


def native_identity(address):
    if address["type"] == "document":
        # The same source section can be reached from several measurement pages.
        return {k: v for k, v in address.items() if k != "url"}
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
            filters=[("_source_row", [address["ordinal"]])],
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
