"""Assistant aliases for located saved facts, preserving the shared resolver contract."""

from grammosaic.app.evidence.references import EvidenceHandles as SharedHandles
from grammosaic.app.evidence.references import resolve
from grammosaic.assistant.tools.handlers.frozen_reviews import FROZEN_REVIEW_READS


class EvidenceHandles(SharedHandles):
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
        if result.get("tool") == "inclusion.list":
            ref, handle = result["result_ref"], self.references[result["result_ref"]]
            for index, _ in enumerate(value["jobs"]):
                self.locations[f"{handle}.job{index + 1}"] = ref + f"#/data/value/jobs/{index}"
            return
        if result.get("tool") == "research.actions":
            ref, handle = result["result_ref"], self.references[result["result_ref"]]
            for index, receipt in enumerate(value.get("receipts", [])):
                if receipt.get("action") == "start" and receipt.get("user_message_event_id"):
                    location = ref + f"#/data/value/receipts/{index}"
                    resolve({ref: result}, location)
                    self.locations[f"{handle}.start{index + 1}"] = location
            return
        if result.get("tool") == "analysis.result":
            ref, handle = result["result_ref"], self.references[result["result_ref"]]
            for field, items, alias in (
                ("/contrasts", value.get("contrasts", []), "contrast"),
                ("/ess/estimates", (value.get("ess") or {}).get("estimates", []), "ess"),
            ):
                for index, _ in enumerate(items):
                    location = ref + "#/data/value" + field + f"/{index}"
                    resolve({ref: result}, location)
                    self.locations[f"{handle}.{alias}{index + 1}"] = location
            return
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
        if result.get("tool") in FROZEN_REVIEW_READS or result.get("tool") == "analysis.predictive":
            self.register_review(result, value)
            return

    def register_review(self, result, owned):
        """Issue located handles without changing the saved envelope or inventing fact IDs."""
        ref, handle = result["result_ref"], self.references[result["result_ref"]]

        def add(alias, pointer):
            location = ref + "#" + pointer
            resolve({ref: result}, location)
            self.locations[handle + "." + alias] = location

        add("value", "/data/value/value")
        for index, measurement in enumerate(owned.get("measurements", [])):
            if "source" in measurement:
                add(f"measurement{index + 1}.source", f"/data/value/measurements/{index}/source")
        for field in ("plan", "location", "kind", "status", "input_id", "content_result_id"):
            if field in owned:
                add(field, "/data/value/" + field)
        value = owned["value"]
        if not isinstance(value, dict):
            return
        for field in value:
            pointer = field.replace("~", "~0").replace("/", "~1")
            alias = "value." + field if handle + "." + field in self.locations else field
            add(alias, "/data/value/value/" + pointer)
        for field, alias in (
            ("rows", "row"),
            ("issues", "issue"),
            ("parameters", "parameter"),
            ("original_sources", "source"),
            ("distributions", "distribution"),
        ):
            for index, _ in enumerate(value.get(field, [])):
                add(f"{alias}{index + 1}", f"/data/value/value/{field}/{index}")

        if result["tool"].startswith("inclusion."):
            for index, fact in enumerate(value.get("facts", [])):
                pointer = "/data/value/value" + fact["pointer"]
                if resolve({ref: result}, ref + "#" + pointer) != fact["value"]:
                    raise ValueError("Inclusion fact differs from its original pointer")
                add(f"fact{index + 1}", pointer)
                if "source" in fact:
                    add(f"fact{index + 1}.source", f"/data/value/value/facts/{index}/source")
            for field, item in value.items():
                if isinstance(item, dict) and "source" in item:
                    add(field + ".source", "/data/value/value/" + field + "/source")
            for index, member in enumerate(value.get("members", [])):
                add(f"member{index + 1}", f"/data/value/value/members/{index}")
                for field in ("source", "area_source"):
                    if field in member:
                        add(
                            f"member{index + 1}.{field}",
                            f"/data/value/value/members/{index}/{field}",
                        )
            for index, check in enumerate(value.get("predictive_checks", [])):
                if check.get("source") is not None:
                    add(
                        f"check{index + 1}.source",
                        f"/data/value/value/predictive_checks/{index}/source",
                    )


def evidence_read(reference):
    return {"tool": "evidence.result", "arguments": {"result_ref": reference}}
