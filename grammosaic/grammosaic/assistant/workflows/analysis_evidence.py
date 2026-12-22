"""Assistant aliases for located saved facts, preserving the shared resolver contract."""

from grammosaic.app.evidence.references import EvidenceHandles as SharedHandles
from grammosaic.app.evidence.references import resolve


# These argument roles carry evidence locators. A chart's comparison
# "reference" is a label, whereas input_refs[].reference mounts an original.
_LOCATION_FIELDS = frozenset({
    "result_ref", "result_refs", "evidence_refs", "source_ref", "source_refs",
    "basis_refs", "selection_ref", "same_work_as", "keep_readings", "recommended_ref",
    "references",
})


class EvidenceHandles(SharedHandles):
    def decode_inputs(self, value):
        """Expand only addresses. Example numbers, codes and prose are literal data."""
        def visit(item, owner=None, field=None):
            if isinstance(item, dict):
                return {
                    key: self.decode_object(item, key, visit(v, field, key))
                    for key, v in item.items()
                }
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
        # A saved receipt is immutable. Its child locations share that identity.
        if result["result_ref"] in self.references:
            return
        super().register(result)
        if result.get("status") != "ok":
            return
        if result.get("tool") in {"research.history", "evidence.sources"}:
            self.register_history(result["data"])
        if result.get("tool") in {"variables.keyword", "variables.semantic"}:
            ref = result["result_ref"]
            for index, _ in enumerate(result["data"]["items"]):
                location = ref + f"#/data/items/{index}/card"
                resolve({ref: result}, location)
                self.locations[self.references[ref] + f".card{index + 1}"] = location
            return
        value = (result.get("data") or {}).get("value", {})
        if result.get("tool") in {"research.memory", "variables.read"}:
            ref, handle = result["result_ref"], self.references[result["result_ref"]]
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
            return
def evidence_read(reference):
    return {"tool": "evidence.result", "arguments": {"result_ref": reference}}
