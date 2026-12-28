"""Evidence for a selected public source, independent of the installed snapshot.

An edition records a row and the meaning of its codes. A later comparison
resolves the native identifier, never the old row number or a guessed recode.
It does not reproduce the old analysis, change a code or mark a source read.
"""

from __future__ import annotations

import hashlib
import sqlite3
from itertools import islice

from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.sources.foundation import DATABASES, VARIABLE_DATABASES, source_version
from grammosaic.errors import GrammosaicError
from grammosaic.research.knowledge.sources import fingerprint


def _identity(database, table, schema):
    primary = schema.get("primary_key")
    if isinstance(primary, str):
        return (primary,)
    if primary:
        return tuple(primary)
    # Node and edge ordinals are positions in a generated traversal.
    if database == "glottolog":
        return {"nodes": ("glottocode",), "edges": ("parent_id", "child_id")}.get(table, ())
    return ()


def _basic(row):
    return {k: v for k, v in row.items() if k != "_source_row"}


def _single(reader, table, where):
    if not where or any(v is None or v == "" for v in where.values()):
        return None
    matches = list(islice(reader.table(table, filters=where, raw=True), 2))
    return matches[0] if len(matches) == 1 else None


def _definition(reader, variable):
    record = _single(reader, "variables", {"variable_id": variable})
    if record is None:
        return None
    # A new classification can change the population of a surviving code
    # even when that code's own label and this observation stay unchanged.
    codes = {
        row["code_id"]: {k: v for k, v in _basic(row).items() if k not in {
            "code_id", "variable_id", "icon", "source_order"
        }}
        for row in reader.table("codes", filters={"variable_id": variable}, raw=True)
    }
    # A release can change the effective datatype or missing markers in the
    # schema without changing a single variable, observation or category row.
    domain = FoundationMeasurementSource(reader).value_domain(record)
    return {
        "variable": _basic(record),
        "codes": codes,
        "domain": domain.model_dump(mode="json", include={"datatype", "missing_markers"}),
    }


def _capture(reader, table, native, keys):
    key = {k: native[k] for k in keys}
    raw = _basic(native)
    item = {
        "version": source_version(reader),
        "table": table,
        "key": key,
        "ordinal": native["_source_row"],
        "record": raw,
    }
    if table in {"observations", "variables", "codes"} and (
        reader.database in VARIABLE_DATABASES and native.get("variable_id")
    ):
        item["definition"] = _definition(reader, native["variable_id"])
    return item


def _measurement(reader, name):
    definition = FoundationMeasurementSource(reader).definition(name)
    return {
        "version": source_version(reader),
        "measurement_version": content_reference(definition).digest,
        "definition": _definition(reader, name),
        "key": {"variable_id": name},
    }


def _selection(addr):
    if addr["type"] == "public" and not addr.get("path"):
        return addr.get("source"), None
    if addr["type"] == "measurement" and addr.get("measurement"):
        db, _, name = addr["measurement"].partition(":")
        if db in VARIABLE_DATABASES and name:
            return db, name
    return None, None


def _agrees_with_reading(anchor, row):
    """Check only the selected native cells, never an analysis value or its label."""
    if field := anchor.address.get("field"):
        expected = anchor.address.get("field_sha256") or fingerprint(anchor.excerpt)
        return field in row and fingerprint(row[field]) == expected
    cells = anchor.excerpt
    if not isinstance(cells, dict):
        return True
    # A source-table input can project just a few columns. An observation
    # may instead carry the native row alongside its derived interpretation.
    if anchor.target.kind != "input" and not (anchor.target.pointer or "").endswith("/raw_record"):
        cells = cells.get("raw_record")
    return not isinstance(cells, dict) or all(
        key in row and fingerprint(row[key]) == fingerprint(value)
        for key, value in cells.items()
    )


def capture(service, anchors):
    """Capture only selected records while their named release is available."""
    saved = {}
    for i, anchor in enumerate(anchors):
        addr = anchor.address
        database, name = _selection(addr)
        if database not in DATABASES:
            continue
        try:
            assets = service.exploration_assets()
            assets.check()
            with assets.open(database) as reader:
                if name:
                    basis = _measurement(reader, name)
                    if basis["measurement_version"] != addr["version"]:
                        continue
                else:
                    if source_version(reader) != addr["version"]:
                        continue
                    table = addr["table"]
                    keys = _identity(database, table, reader.schema(table))
                    row = _single(reader, table, {"_source_row": addr["ordinal"]})
                    if not row:
                        continue
                    if (
                        len(keys) == 1 and addr.get("record") and table != "nodes"
                        and str(row[keys[0]]) != addr["record"]
                    ):
                        continue
                    # A restored reading and an installed row can disagree even
                    # under the same release name and primary key.
                    if not _agrees_with_reading(anchor, row):
                        continue
                    basis = _capture(reader, table, row, keys)
            assets.check()
            saved[str(i)] = basis
        except (KeyError, ValueError, OSError, sqlite3.Error, GrammosaicError):
            # Historical references can still be saved as evidence. An
            # unavailable release must not be filled from the current one.
            continue
    return saved


def _diff(before, after):
    return {
        k: {"saved": before.get(k), "current": after.get(k)}
        for k in sorted(before.keys() | after.keys())
        if k not in before or k not in after
        or type(before[k]) is not type(after[k]) or before[k] != after[k]
    }


def _document(assets, addr):
    with assets.open_discovery(addr["source"]) as reader:
        current = (
            reader.section(addr["section_id"]) if addr.get("section_id")
            else reader.document(addr["document_id"])
        )
        if (
            not current or current["document_id"] != addr["document_id"]
            or (addr.get("section_id") and current["section_id"] != addr["section_id"])
            or not isinstance(current.get("text"), str)
            or hashlib.sha256(current["text"].encode()).hexdigest() != current["content_sha256"]
        ):
            return None
        return {"version": source_version(reader.source), "text_sha256": current["content_sha256"]}


def _current(assets, database, name, addr, old):
    if addr["type"] == "document":
        return _document(assets, addr)
    with assets.open(database) as reader:
        if name:
            return _measurement(reader, name)
        table = addr["table"]
        key = old.get("key") or {}
        keys = _identity(database, table, reader.schema(table))
        if not key or set(keys) != set(key):
            return None
        row = _single(reader, table, key)
        if row is None or (addr.get("field") and addr["field"] not in row):
            return None
        # Reject reuse of a native observation ID for a different endpoint.
        for k in ("language_id", "society_id", "variable_id"):
            if k in old["record"] and row.get(k) != old["record"][k]:
                return None
        return _capture(reader, table, row, keys)


def _meaning(sample):
    definition = sample["definition"]
    code = sample.get("record", {}).get("code_id")
    return {
        "name": definition["variable"].get("name"),
        "description": definition["variable"].get("description"),
        "category": definition["codes"].get(code),
    }


def compare(service, source, saved):
    """A finding about the selected evidence only. A changed field needs interpretation."""
    addr = source["address"]
    old = saved
    if addr["type"] == "document":
        database, name = addr["source"], None
        old = {"version": addr["version"], "text_sha256": addr["content_sha256"]}
    else:
        database, name = _selection(addr)
    result = {
        "status": "not_frozen",
        "saved_version": (old or {}).get("version") or addr.get("version"),
        "source_address": addr,
        "scope": "selected_source_only",
    }
    if "excerpt" in source:
        result["saved_excerpt"] = source["excerpt"]
    if not old or database not in DATABASES:
        return result
    result.update(key=old.get("key"), saved_record=old.get("record"))
    if old.get("definition"):
        result["saved_meaning"] = _meaning(old)
    try:
        assets = service.exploration_assets()
        assets.check()
        current = _current(assets, database, name, addr, old)
        assets.check()
    except (OSError, sqlite3.Error, GrammosaicError):
        return dict(result, status="unavailable")
    except (ValueError, KeyError, StopIteration):
        current = None
    if current is None:
        return dict(result, status="unresolved")
    result.update(
        current_version=current["version"],
        current_ordinal=current.get("ordinal"),
        current_record=current.get("record"),
    )
    differences = {}
    if "text_sha256" in old:
        if current["text_sha256"] != old["text_sha256"]:
            differences["text"] = {"saved": old["text_sha256"], "current": current["text_sha256"]}
    elif "record" in old:
        changes = _diff(old["record"], current["record"])
        if changes:
            differences["record"] = changes
        if addr.get("field") in old["record"]:
            result["selected_field_changed"] = addr["field"] in changes
    if "definition" in old:
        if current.get("definition"):
            result["current_meaning"] = _meaning(current)
        if not current.get("definition") or not old["definition"]:
            return dict(result, status="unresolved", differences=differences)
        for key in ("variable", "codes", "domain"):
            if key not in old["definition"]:
                return dict(result, status="not_frozen", differences=differences)
            if changes := _diff(old["definition"][key], current["definition"][key]):
                differences[key] = changes
    return dict(
        result,
        status="changed" if differences else (
            "same_version" if current["version"] == old["version"] else "same_content"
        ),
        differences=differences,
    )
