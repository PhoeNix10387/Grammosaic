"""Assistant aliases for located saved facts, preserving the shared resolver contract."""

from copy import deepcopy

from grammosaic.research.evidence_readings import reading_target, resolve
from grammosaic.research.table_locations import upload_row_indices

# These argument roles carry evidence locators. A chart's comparison
# "reference" is a label, whereas input_refs[].reference mounts an original.
_LOCATION_FIELDS = frozenset({
    "result_ref", "result_refs", "evidence_refs", "source_ref", "source_refs",
    "basis_refs", "selection_ref", "same_work_as", "keep_readings", "recommended_ref",
    "references",
})


_OBJECT_REFS = {
    "sample_ref": ("sample:", "sample"),
    "scenario_ref": ("pairing-scenario:", "pairing"),
    "design_ref": ("design:", "design"),
    "preview_id": ("sample-preview:", "preview"),
}


def _object_ref_field(key, value):
    if key == "selected_scenario":
        return "scenario_ref"
    if key == "id" and (
        value.get("kind") == "common_sample"
        or value.get("kind") == "observation" and value.get("source_record")
    ):
        return "sample_ref"
    return key


# The values at these host-owned positions are literal research data. The same
# subtree policy follows a pointer into an original, including a selected scalar.
_PREVIEW_ROWS = object()  # Literal CSV cells plus host links in place of long arrays.
_TABLE_CONTENT = {"columns": True, "rows": True}
_PREVIEW_TABLE = {"columns": True, "rows": _PREVIEW_ROWS}
# These are exact column names in targets, readers, lookup directories and
# receipts. Replacing one with a handle can silently select a different column.
_COLUMN_NAMES = {"column", "lookup_column"}
# A quantity's reference identifies evidence. Its comparison labels, reported
# values and original column names can contain those same strings as data.
_QUANTITY_CONTENT = {
    "values": True, "semantics": True,
    "context": {"basis": True},
}
_RECORD_CONTENT = {"quantity_readings": _QUANTITY_CONTENT}
_MEMORY_CONTENT = {"entries": _RECORD_CONTENT}
_ADJUSTMENTS = {"key": True, "values": True}
_CODING_TABLE = {
    "fields": True, "unknown": True, "key": True, "adjustments": _ADJUSTMENTS,
    "origin": {"records": True, "adjustments": _ADJUSTMENTS},
}
_EDITION = {"table": _CODING_TABLE, "sources": {"excerpt": True, "quote": True}}
_INPUT_CONTENT = {
    "match": True, "entries": _EDITION, "json_fields": True,
    "lookup_values": True, "files": {"path": True}, "project": True,
    "left": {"where": True}, "right": {"where": True},
}
_ORIGINAL_CONTENT = {
    "value": True, "table": _TABLE_CONTENT,
    "reading": _EDITION,
}
_EVIDENCE_CONTENT = {"original": _ORIGINAL_CONTENT}
_VALUE_CONTENT = {
    **_EDITION, **_RECORD_CONTENT, **_MEMORY_CONTENT, "part": True, "fields": True,
    "records": {
        "values": True, "left": {"values": True}, "right": {"values": True},
    },
    "selection": _TABLE_CONTENT, "saved_tables": _TABLE_CONTENT,
    "visual_selection": {"items": {"sources": {"selection": _TABLE_CONTENT}}},
    "evidence": _EVIDENCE_CONTENT,
}


def _literal_field(scope, key):
    if key in _COLUMN_NAMES:
        return True
    return scope.get(key) if scope else None


def _literal_content(receipt):
    reread = receipt["tool"] == "evidence.result"
    issuer = receipt.get("reading_tool") if reread else receipt["tool"]
    # An upload carries the original rows. Several other tools use "rows" for
    # a host-generated directory containing links to the original observations.
    value = _VALUE_CONTENT
    if issuer in (None, "research.files"):
        value = {**value, **_TABLE_CONTENT, "lookup": True}
        if issuer == "research.files":
            value = {
                **value, "text": True, "members": True, "member": True,
                "next_read": True, "complete_file": True,
            }
    elif issuer in {"project.inspect", "project.edit"}:
        value = {
            **value, "path": True, "new_path": True, "query": True, "results": True,
            "next_read": True,
        }
    elif issuer == "code.artifact":
        value = {**value, "columns": True, "selection": _PREVIEW_TABLE,
                 "svg_labels": True, "content_preview": True}
    elif issuer in ("code.execute", "code.read"):
        value = {
            **value, "saved_tables": _PREVIEW_TABLE, "project_file": True, "project": True,
            "project_members": True,
            "resolved_files": {"project_read": True, "provenance": {"project_file": True}},
        }
    elif issuer == "knowledge.rows":
        value = {**value, "columns": True}
    content = {
        "input": _INPUT_CONTENT, "data": {"evidence": _EVIDENCE_CONTENT, "value": value},
    }
    if not reread:
        return content
    pointer = reading_target(receipt).partition("#")[2]
    if not pointer:
        return {}  # A complete observation has its own envelope.
    selected = content
    for token in pointer.split("/")[1:]:
        if selected is True or selected is _PREVIEW_ROWS:
            break
        if not token.isdecimal():
            selected = _literal_field(selected, token)
    return {"data": {"value": selected}, **_RECORD_CONTENT}


class EvidenceHandles:
    def __init__(self):
        self.references = {}
        self.locations = {}
        self.object_handles = {key: {} for key in _OBJECT_REFS}
        self.object_addresses = {key: {} for key in _OBJECT_REFS}

    def _register_children(self, result, ref, handle):
        if result.get("tool") == "evidence.result":
            # A fragment cannot issue new society, candidate or group aliases.
            return
        value = (result.get("data") or {}).get("value", {})
        if isinstance(value, dict):
            for index, _ in enumerate(
                value["review_groups"] if isinstance(value.get("review_groups"), list) else ()
            ):
                ref_field = ref + f"#/data/value/review_groups/{index}"
                self.locations[f"{handle}.group{index + 1}"] = ref_field
            if result.get("tool") == "data.context":
                for index, _ in enumerate(value.get("objects", [])):
                    for field in ("record", "periods", "states", "candidates", "facts"):
                        self.locations[f"{handle}.object{index + 1}.{field}"] = (
                            ref + f"#/data/value/objects/{index}/{field}"
                        )
                self.locations[f"{handle}.observations"] = ref + "#/data/value/observations"
            elif result.get("tool") in {"data.page", "data.lookup"}:
                for index, _ in enumerate(value.get("rows", [])):
                    self.locations[f"{handle}.row{index + 1}"] = ref + f"#/data/value/rows/{index}"
            elif result.get("tool") == "code.artifact":
                for index, _ in enumerate((value.get("comparison") or {}).get("shared") or []):
                    self.locations[f"{handle}.change{index + 1}"] = (
                        ref + f"#/data/value/comparison/shared/{index}"
                    )
                for index, item in enumerate((value.get("results") or {}).get("items") or []):
                    if item.get("record_target") and "values" in item:
                        self.locations[f"{handle}.item{index + 1}"] = (
                            ref + f"#/data/value/results/items/{index}"
                        )
        if not isinstance(value, dict):
            return
        direct = isinstance(value.get("society"), dict)
        items = [value] if direct else value.get("items")
        if not isinstance(items, list):
            return
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not isinstance(item.get("society"), dict):
                continue
            base = "/data/value" if direct else f"/data/value/items/{index}"
            for suffix, path, present in (
                ("source", "/society", True),
                (
                    "observations",
                    "/member/values",
                    isinstance(item.get("member"), dict) and "values" in item["member"],
                ),
                ("languages", "/languages", "languages" in item),
            ):
                if present:
                    self.locations[f"{handle}.m{index + 1}.{suffix}"] = ref + "#" + base + path

    def encode(self, value):
        # One snapshot per payload preserves alias precedence even when a new
        # source alias was issued since the previous model request.
        reverse = {ref: alias for alias, ref in self.locations.items()}

        def visit(item, literal=None):
            if literal is True:
                return deepcopy(item)
            if literal is _PREVIEW_ROWS and not isinstance(item, list):
                if not isinstance(item, dict):
                    return item
                literal = None
            if isinstance(item, str):
                alias = reverse.get(item) or self.references.get(item)
                if alias is not None:
                    return alias
                # The same root handle can address every JSON pointer, including
                # a selected source fragment lacking a dedicated named alias.
                if "#/" in item:
                    root, _, fragment = item.partition("#")
                    if root in self.references and fragment.startswith("/"):
                        return self.references[root] + "#" + fragment
                return item
            if isinstance(item, list):
                return [visit(entry, literal) for entry in item]
            if isinstance(item, dict):
                output = {}
                if literal is _PREVIEW_TABLE and "rows_ref" not in item:
                    literal = _TABLE_CONTENT
                if (isinstance(item.get("tool"), str) and isinstance(item.get("result_ref"), str)
                        and isinstance(item.get("data"), dict)):
                    literal = _literal_content(item)
                for key, entry in item.items():
                    field = _object_ref_field(key, item)
                    if key in {"source_record", "selected_source"}:
                        output[key] = deepcopy(entry)
                    elif (
                        field in _OBJECT_REFS
                        and isinstance(entry, str)
                        and entry.startswith(_OBJECT_REFS[field][0])
                    ):
                        handle = self.object_handles[field].get(entry)
                        if handle is None:
                            handle = (
                                f"{_OBJECT_REFS[field][1]}."
                                f"{len(self.object_handles[field]) + 1}"
                            )
                            self.object_handles[field][entry] = handle
                            self.object_addresses[field][handle] = entry
                        output[key] = handle
                    else:
                        output[key] = visit(entry, _literal_field(literal, key))
                return output
            return item

        # Opening context embeds the same records as a later memory refresh.
        return visit(value, {**_MEMORY_CONTENT, "research_memory": _MEMORY_CONTENT})

    def decode_object(self, parent, key, value):
        field = _object_ref_field(key, parent)
        if field in self.object_addresses and isinstance(value, str):
            return self.object_addresses[field].get(value, value)
        return value

    def decode(self, value):
        if isinstance(value, str):
            if value in self.locations:
                return self.locations[value]
            handle, marker, pointer = value.partition("#")
            reference = self.locations.get(handle)
            if marker and reference is not None and "#" not in reference:
                return reference + marker + pointer
            return value
        if isinstance(value, list):
            return [self.decode(v) for v in value]
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                if key in _COLUMN_NAMES or key in {"source_record", "selected_source"}:
                    output[key] = deepcopy(item)
                elif (
                    _object_ref_field(key, value) in self.object_addresses and isinstance(item, str)
                ):
                    output[key] = self.decode_object(value, key, item)
                else:
                    output[key] = self.decode(item)
            return output
        return value

    def catalogue(self, result):
        self.register(result)
        handle = self.references[result["result_ref"]]
        return {
            h: {"pointer": r.partition("#")[2], "result": handle}
            for h, r in self.locations.items()
            if h.startswith(handle + ".")
        }

    def encode_receipt(self, receipt):
        """Link verified upload pages and individual records visible in short readings."""
        from .tabular_feedback import COMPLETE_TABLE_ROWS, warn_table_links

        view = self.encode(receipt)
        ref = receipt.get("result_ref")
        handle = self.references.get(ref)
        if not handle or receipt.get("status") != "ok":
            return view

        def link_rows(table, path, *, upload=False, prefix=handle, indices=None):
            if not isinstance(table, dict):
                return
            rows = table.get("rows")
            if indices is None:
                indices = table.get("row_indices") or ()
                if not isinstance(rows, list) or len(rows) != len(indices):
                    return
            if not indices:
                return
            if upload:
                label = "原表记录"
                if "lookup" in table or "differing_columns" in table:
                    complete = (
                        table.get("offset") == 0 and not table.get("next_offset")
                        and len(indices) == table.get("total_rows")
                    )
                    label = "匹配记录" if complete else "本页匹配记录"
                table["reply_rows_link"] = f"[{label}]({handle}#{path}/rows)"
            if not isinstance(rows, list) or len(rows) > COMPLETE_TABLE_ROWS:
                return
            links = []
            for i, index in enumerate(indices):
                number = index + (2 if upload else 1)
                alias = f"{prefix}.row{number}"
                self.locations[alias] = f"{ref}#{path}/rows/{i}"
                links.append(f"[{number}]({alias})")
            table["reply_row_links"] = links

        def link_upload(table, path):
            if not isinstance(table, dict) or table.get("format") not in {"csv", "tsv"}:
                return
            file = table.get("file") or {}
            if not file.get("id") or not file.get("sha256"):
                return
            if isinstance(rows := table.get("rows"), list):
                count = len(rows)
            else:
                # A large page's directory can point to its saved matches without
                # implying that the assistant has seen the original cells.
                count = table.get("page_rows")
                citation = (table.get("source") or {}).get("row_citation") or {}
                if (
                    type(count) is not int or not table.get("page_rows_ref")
                    or not table.get("row_numbers") or not citation.get("rows")
                ):
                    return
            if indices := upload_row_indices(table, count):
                link_rows(table, path, upload=True, indices=indices)

        data = view.get("data") or {}
        tool = view["tool"]
        if tool == "workspace.read" and (trace := data.get("evidence")):
            target = trace.get("target") or {}
            if target.get("kind") in {"upload", "code", "knowledge"}:
                link_rows(
                    (trace.get("original") or {}).get("table"), "/data/evidence/original/table",
                    upload=target["kind"] == "upload",
                )
        elif isinstance(value := data.get("value"), dict):
            if tool in {"code.execute", "code.read", "code.artifact"}:
                warn_table_links(tool, value, self.locations)
            if tool == "research.files":
                link_upload(value, "/data/value")
            elif tool == "evidence.result":
                # Only a verified reader envelope can issue links on a re-read.
                # A user cell or JSON fragment with similar keys is literal data.
                root, _, path = reading_target(receipt).partition("#")
                if receipt.get("reading_tool") == "research.files":
                    if path == "/data/value":
                        link_upload(value, "/data/value")
                    elif path == "/data":
                        link_upload(value.get("value"), "/data/value/value")
                elif not path:
                    saved = receipt["data"]["value"]
                    if (
                        saved.get("result_ref") == root and saved.get("tool") == "research.files"
                        and saved.get("status") == "ok"
                    ):
                        link_upload(
                            (value.get("data") or {}).get("value"), "/data/value/data/value"
                        )
            elif tool == "code.artifact":
                link_rows(value.get("selection"), "/data/value/selection")
            elif tool in {"code.execute", "code.read"}:
                for n, table in enumerate(value.get("saved_tables") or []):
                    link_rows(
                        table, f"/data/value/saved_tables/{n}", prefix=f"{handle}.table{n + 1}"
                    )
        return view

    def decode_inputs(self, value):
        """Expand only addresses. Example numbers, codes and prose are literal data."""
        def visit(item, owner=None, field=None):
            if isinstance(item, dict):
                result = {
                    key: self.decode_object(item, key, visit(v, field, key))
                    for key, v in item.items()
                }
                # A web PageSource addresses the whole fetch receipt, even
                # when a file version is supplied. Keep any fragment intact
                # so PageSource rejects partial references instead of widening them.
                if (
                    field == "source"
                    and result.get("kind") == "web"
                    and isinstance(result.get("id"), str)
                ):
                    result["id"] = self.decode(result["id"])
                # RecordTarget stores the root ID and the JSON pointer separately.
                # Only a typed evidence address may consume an E/H alias. The same
                # strings can name languages, codes, examples or literal table cells.
                if (
                    field in {"target", "basis", "source", "replacement"}
                    and isinstance(result.get("kind"), str)
                    and result.get("kind") in {"passage", "observation", "measurement"}
                    and not result.get("version")
                    and isinstance(result.get("id"), str)
                ):
                    root, mark, pointer = self.decode(result["id"]).partition("#")
                    if root.startswith(("result:", "web-result:")):
                        if mark:
                            if result.get("pointer") not in (None, pointer):
                                raise ValueError(
                                    "The evidence link and target specify different positions."
                                )
                            result["pointer"] = pointer
                        result["id"] = root
                return result
            if isinstance(item, list):
                return [visit(v, owner, field) for v in item]
            if isinstance(item, str) and (
                field in _LOCATION_FIELDS or (owner == "input_refs" and field == "reference")
            ):
                return self.decode(item)
            return item

        return visit(value)

    def thread_addresses(self):
        return {
            "references": dict(self.references), "locations": dict(self.locations),
            "objects": {
                field: dict(items) for field, items in self.object_handles.items() if items
            },
        }

    def restore_addresses(self, addresses):
        self.references.update(addresses.get("references", {}))
        self.locations.update(addresses.get("locations", {}))
        for field, items in addresses.get("objects", {}).items():
            self.object_handles[field].update(items)
            self.object_addresses[field].update({alias: ref for ref, alias in items.items()})

    def register_history(self, value):
        """Short aliases for owned history locators; original bodies remain on demand."""
        if isinstance(value, str) and value.startswith(("result:", "web-result:")):
            if value not in self.locations.values():
                self.locations[f"H{sum(key.startswith('H') for key in self.locations) + 1}"] = value
        elif isinstance(value, dict):
            for item in value.values():
                self.register_history(item)
        elif isinstance(value, list):
            for item in value:
                self.register_history(item)

    def register(self, result):
        ref = result["result_ref"]
        if ref in self.references:
            return
        handle = f"E{len(self.references) + 1}"
        self.references[ref] = handle
        self.locations[handle] = ref
        self._register_children(result, ref, handle)
        if result.get("status") != "ok":
            return
        if result.get("tool") in {"research.history", "evidence.sources"}:
            self.register_history(result["data"])
        if result.get("tool") in {"variables.keyword", "variables.semantic"}:
            for index, _ in enumerate(result["data"]["items"]):
                location = ref + f"#/data/items/{index}/card"
                resolve({ref: result}, location)
                self.locations[f"{handle}.card{index + 1}"] = location
            return
        value = (result.get("data") or {}).get("value", {})
        if result.get("tool") in {"code.execute", "code.read", "research.files"} and isinstance(
            value, dict
        ):
            sections = (
                (("files", "file"),) if result["tool"] == "research.files"
                else (("artifacts", "file"), ("saved_tables", "table"))
            )
            for field, label in sections:
                for index, _ in enumerate(value.get(field) or ()):
                    self.locations[f"{handle}.{label}{index + 1}"] = (
                        f"{ref}#/data/value/{field}/{index}"
                    )
        if result.get("tool") in {"research.memory", "variables.read"}:
            if result["tool"] == "research.memory":
                paths = {
                    suffix: f"/data/value/entries/{index}" + ending
                    for index, _ in enumerate(value.get("entries", []))
                    for suffix, ending in (
                        (f"memory{index + 1}", ""),
                        (f"memory{index + 1}.text", "/text"),
                    )
                }
            else:
                paths = {
                    f"definition{index + 1}": f"/data/items/{index}"
                    for index, _ in enumerate(result["data"].get("items", []))
                }
            for alias, path in paths.items():
                location = ref + "#" + path
                resolve({ref: result}, location)
                self.locations[handle + "." + alias] = location


def evidence_read(reference):
    return {"tool": "evidence.result", "arguments": {"result_ref": reference}}
