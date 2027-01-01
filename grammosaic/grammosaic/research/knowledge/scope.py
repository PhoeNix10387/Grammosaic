"""Preserve native records and reported contexts; do not infer independent observations."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from unicodedata import normalize

from research_data.observation_context import observation_context
from research_literature.catalog.bibliography import doi

from grammosaic.data.sources.foundation import DATABASES, VARIABLE_DATABASES, snapshot_version
from grammosaic.errors import AssetUnavailableError, ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.passages import split_span

_PUBLIC_TABLE_ROW = re.compile(r"/rows/(0|[1-9]\d*)(?:/values(?:/([^/]+))?)?")


def _address(source, table, ordinal, field=None, record=None, works=None):
    if (
        not isinstance(source, dict)
        or source.get("source") not in DATABASES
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


def _observation_address(service, row, location, key):
    """The location's path names a value, not the entire row or its interpretation."""
    source = location.get("source") or row.get("source")
    if not isinstance(source, dict) or source.get("source") not in VARIABLE_DATABASES:
        return None
    native = row.get("raw_record")
    field = None
    if key == "raw_code" and location.get("table") == "observations":
        field = "code_id"
    elif key == "raw_value":
        path = location.get("path")
        if not (isinstance(path, list) and len(path) == 1 and isinstance(path[0], str) and path[0]):
            return None
        field = path[0]
    elif key and key.startswith("raw_record/") and key.count("/") == 1:
        field = key.split("/")[1].replace("~1", "/").replace("~0", "~")
        if not field or field not in (native or {}):
            return None
    elif key and not (key == "raw_record" and native):
        # Analysis values and semantic labels stay tied to the selected reading.
        return None

    try:
        address = _address(
            source, location.get("table"), location.get("ordinal"), field,
            row.get("observation_id"), row.get("source_works"),
        )
    except InvalidInputError:
        return None

    if key in ("raw_code", "raw_value"):
        # Only a selected cell in a projection can require a read. Listing
        # observations or citing a complete source row never enters this branch.
        if native is None:
            try:
                native = reread(service, address)["value"]
            except (
                AssetUnavailableError, ConflictError, InvalidInputError, NotFoundError, OSError,
            ):
                return None
        if not (
            key in row and field in native
            and type(row[key]) is type(native[field]) and row[key] == native[field]
        ):
            return None
    return address


def feature_addresses(value, pointer, *, service):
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
            key = None if all_rows or pointer == prefix else pointer.removeprefix(prefix + "/")
            location = observation.get("source_location") or {}
            address = _observation_address(service, observation, location, key)
            if not address and key in observation:
                # The export may still name the available row. Its pointer
                # must not identify the projected member as an exact match.
                address = _observation_address(service, observation, location, None)
                key = None
            if address:
                # A whole list is not the same coordinate as its first observation.
                address["pointer"] = pointer if key else prefix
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


def sample_address(value, pointer, *, service):
    # observation_evidence uses positions within the returned page. Only the
    # native location identifies the underlying row across pages and readings.
    match = re.fullmatch(
        r"/data/value/(observation_evidence/observations|formation_rows)/(\d+)(?:/inputs/(\d+))?(?:/(raw_code|raw_value))?",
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
    return _observation_address(service, row, row.get("location") or {}, match[4])


_COMPONENTS = {
    "observation": ("observations", "observation_id"),
    "variable": ("variables", "variable_id"),
    "language": ("languages", "language_id"),
    "society": ("societies", "society_id"),
    "chapter": ("chapters", "chapter_id"),
    "code": ("codes", "code_id"),
    "dataset": ("datasets", "contribution_id"),
    "examples": ("examples", "example_id"),
    "coders": ("contributors", "contributor_id"),
}


def component_address(value, pointer):
    """The compiler's example and a value citing a book have separate native coordinates."""
    if not pointer.startswith("/data/value/"):
        return None
    part, *tail = pointer.removeprefix("/data/value/").split("/")
    if part not in _COMPONENTS:
        return None
    table, identity = _COMPONENTS[part]
    row = value.get(part)
    if isinstance(row, list):
        if not tail or not tail[0].isdigit():
            return None
        index = int(tail.pop(0))
        row = row[index] if index < len(row) else None
    if not row or not row.get(identity) or len(tail) > 1 or (tail and tail[0] not in row):
        return None
    return _address(
        value["source_location"]["source"], table, row["_source_row"],
        tail[0] if tail else None, row[identity],
        value.get("source_works") if part == "observation" else None,
    )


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
            for k in (
                "type", "release", "document_id", "file_sha256", "reading_id",
                "representation_sha256", "identity", "text_range",
            )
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
        if identifier := doi(address.get("doi")):
            yield "doi:" + identifier
    if address["type"] == "public":
        for work in address.get("works", []):
            yield ":".join([address["source"], address["version"], work])
    for item in source.get("context", {}).get("works", []):
        if identifier := doi(item):
            yield "doi:" + identifier
        else:
            yield "identified:" + _label(item)


def _coordinates(source):
    """Facts about a carrier are weaker than facts about a field observation."""
    address = source["address"]
    kind = address["type"]
    if kind == "public" and address.get("table") == "observations":
        yield "native_row", (address["source"], address["version"], address["ordinal"])
    if kind not in {"publication", "upload", "page_image", "web"}:
        return
    digest = address.get("file_sha256") or address.get("sha256")
    page = address.get("page")
    if kind == "upload" and address.get("page_start") == address.get("page_end"):
        page = address.get("page_start")
    # A data file may have multiple rows; opening the same CSV is not a page match.
    if not digest or address.get("rows") is not None:
        return
    yield "file", digest
    if page and not address.get("chapter"):
        yield "physical_page", (digest, page)


def compare_sources(left, right):
    """Same book, same passage and same field observation are distinct relations."""
    sources = []
    matches = []
    for row in (left, right):
        linked = defaultdict(list)
        contexts = []
        for i, s in enumerate(row.payload["sources"]):
            linked["location", s["key"]].append(i)
            for kind, position in _coordinates(s):
                linked[kind, position].append(i)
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
