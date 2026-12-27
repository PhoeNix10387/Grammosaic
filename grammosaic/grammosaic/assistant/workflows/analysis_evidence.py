"""Assistant aliases for located saved facts, preserving the shared resolver contract."""

from copy import deepcopy

from grammosaic.research.evidence_readings import reading_target, resolve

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
_ADJUSTMENTS = {"key": True, "values": True}
_CODING_TABLE = {
    "fields": True, "unknown": True, "key": True, "adjustments": _ADJUSTMENTS,
    "origin": {"records": True, "adjustments": _ADJUSTMENTS},
}
_EDITION = {"table": _CODING_TABLE, "sources": {"excerpt": True, "quote": True}}
_INPUT_CONTENT = {
    "match": True, "entries": _EDITION, "json_fields": True,
    "left": {"where": True}, "right": {"where": True},
}
_ORIGINAL_CONTENT = {
    "value": True, "table": _TABLE_CONTENT,
    "reading": _EDITION,
}
_EVIDENCE_CONTENT = {"original": _ORIGINAL_CONTENT}
_VALUE_CONTENT = {
    **_EDITION, "part": True, "fields": True,
    "records": {
        "values": True, "left": {"values": True}, "right": {"values": True},
    },
    "selection": _TABLE_CONTENT, "saved_tables": {"columns": True, "rows": _PREVIEW_ROWS},
    "visual_selection": {"items": {"sources": {"selection": _TABLE_CONTENT}}},
    "evidence": _EVIDENCE_CONTENT,
}


def _literal_content(receipt):
    reread = receipt["tool"] == "evidence.result"
    issuer = receipt.get("reading_tool") if reread else receipt["tool"]
    # An upload carries the original rows. Several other tools use "rows" for
    # a host-generated directory containing links to the original observations.
    value = _VALUE_CONTENT
    if issuer in (None, "research.files"):
        value = {**value, **_TABLE_CONTENT}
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
            selected = selected.get(token, {})
    return {"data": {"value": selected}}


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
                if (isinstance(item.get("tool"), str) and isinstance(item.get("result_ref"), str)
                        and isinstance(item.get("data"), dict)):
                    literal = _literal_content(item)
                for key, entry in item.items():
                    field = _object_ref_field(key, item)
                    if key == "source_record" and item.get("kind") == "observation":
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
                        output[key] = visit(entry, literal.get(key) if literal else None)
                return output
            return item

        return visit(value)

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
                if key == "source_record" and value.get("kind") == "observation":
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
        """Provide ready-to-use links for the actual rows in a short reading."""
        from .tabular_feedback import COMPLETE_TABLE_ROWS, warn_table_links

        view = self.encode(receipt)
        ref = receipt.get("result_ref")
        handle = self.references.get(ref)
        if not handle or receipt.get("status") != "ok":
            return view

        def link_rows(table, path, *, upload=False, prefix=handle):
            if not isinstance(table, dict):
                return
            rows = table.get("rows")
            if not isinstance(rows, list) or not 0 < len(rows) <= COMPLETE_TABLE_ROWS:
                return
            numbers = table.get("row_numbers")
            if not numbers:
                indices = table.get("row_indices")
                if not indices and upload:
                    start = table.get("offset") or 0
                    indices = range(start, start + len(rows))
                numbers = [i + (2 if upload else 1) for i in indices or ()]
            if len(numbers) != len(rows):
                return
            links = []
            for i, number in enumerate(numbers):
                alias = f"{prefix}.row{number}"
                self.locations[alias] = f"{ref}#{path}/rows/{i}"
                links.append(f"[{number}]({alias})")
            table["reply_row_links"] = links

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
            if tool == "research.files" and value.get("format") in {"csv", "tsv"}:
                if (value.get("file") or {}).get("sha256"):
                    link_rows(value, "/data/value", upload=True)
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
            "objects": {field: dict(items) for field, items in self.object_handles.items() if items},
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
