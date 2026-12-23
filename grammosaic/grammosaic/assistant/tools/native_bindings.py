"""Native tool contracts bind issued scientific identities at the tool boundary."""

import json
from uuid import NAMESPACE_URL, uuid5

from grammosaic.assistant.tools.capability_routes import OBJECT_READERS
from grammosaic.assistant.tools.selection_bindings import allow_selection, resolve_selection
from grammosaic.assistant.tools.types import CODE_WORKSPACE_READ_ACTIONS
from grammosaic.assistant.workflows.advice import native_choice_schema

RECEIPT_READERS = frozenset().union(
    *OBJECT_READERS.values(),
    {
        "exploration.form",
        "exploration.diagnose",
        "exploration.pairing",
        "exploration.missing_records",
        "exploration.pairing_compare",
        "code.artifact",
        "code.workspace",
        "data.connections",
        "evidence.find_passages",
        "evidence.result",
        "literature.catalogue",
        "web.fetch",
        "research.history",
        "research.memory",
        "research.record.read",
        "research.worker.read",
        "workspace.read",
        "variables.source",
        "workspace.requirement.read",
    },
)


def opening_tools(permitted, references=()):
    """A reference opens its readers. Choose an analysis or an authoring action separately."""
    names = set()
    for reference in references:
        kind = reference["kind"]
        names.update(OBJECT_READERS.get(kind, ()))
        if kind == "code" and (reference.get("request") or reference).get("artifact_name"):
            names.add("code.artifact")
    return sorted(names & set(permitted))


def computation_inputs(reading):
    """Only host-issued bindings on a current object. Never traverse document text or rows."""
    if not isinstance(reading, dict) or reading.get("status") in {"error", "unavailable"}:
        return set()
    kinds = set()
    for key in ("code_file", "complete_file", "selected_file", "member_input", "mount_again"):
        mount = reading.get(key)
        if not isinstance(mount, dict):
            continue
        kind = mount.get("kind")
        if kind == "upload":
            file = reading.get("file") or reading.get("value") or reading
            if not isinstance(file, dict) or file.get("purpose") != "data":
                continue
            basename = str(file.get("filename", "")).lower()
            if not basename.endswith((".csv", ".tsv", ".tab", ".xlsx")):
                continue
        elif kind == "artifact" and mount.get("artifact_name"):
            if not mount["artifact_name"].lower().endswith((".csv", ".tsv", ".xlsx")):
                continue
        elif kind not in (
            "artifact",
            "chart_members",
            "run_input",
            "common_sample",
            "source_table",
        ):
            continue
        kinds.add(kind)
    for key in ("visual_selection", "selected_marks"):
        if isinstance(reading.get(key), dict):
            kinds.update(computation_inputs({"member_input": reading[key].get("member_input")}))
            denominator = ((reading[key].get("focus") or {}).get("denominator") or {})
            kinds.update(computation_inputs({"member_input": denominator.get("member_input")}))
    if reading.get("workspace_import") and "artifact" in kinds:
        kinds.add("script")
    if any(
        isinstance(item, dict) and (item.get("mount_again") or {}).get("kind") == "run_input"
        for item in reading.get("resolved_files") or ()
    ):
        kinds.add("run_input")
    return kinds


def receipt_inputs(receipt):
    if receipt.get("tool") not in {
        "workspace.reference", "code.artifact", "research.files", "code.read", "exploration.sample",
        "web.import_data",
    } or receipt.get("status") != "ok":
        return set()
    kinds = computation_inputs((receipt.get("data") or {}).get("value"))
    if receipt.get("tool") == "code.read" and receipt.get("table_mounts"):
        kinds.add("artifact")
    return kinds


def direct_readers(permitted, *projections):
    """Expose permitted native readers advertised by host-projected receipts."""
    remaining = set(permitted) & RECEIPT_READERS
    names = set()

    def add(name):
        if name in remaining:
            remaining.remove(name)
            names.add(name)

    pending = list(projections)
    while pending and remaining:
        value = pending.pop()
        if isinstance(value, (list, tuple)):
            pending.extend(item for item in value if isinstance(item, dict))
            continue
        if not isinstance(value, dict):
            continue
        if isinstance(value.get("sample_ref"), str):
            add("exploration.sample")
            add("exploration.diagnose")
            if value.get("matching") or value.get("view") in {"quality", "evidence"}:
                add("exploration.pairing")
                if value.get("view") in {"quality", "evidence"}:
                    add("exploration.pairing_compare")
        if value.get("design_ref") or value.get("design_refs") or value.get("formation_version"):
            add("exploration.form")
        if value.get("scenario_ref"):
            add("exploration.pairing")
        tool = value.get("tool")
        if tool == "knowledge.find":
            add("knowledge.read")
        if tool == "knowledge.read" and ((value.get("data") or {}).get("value") or {}).get("table"):
            add("knowledge.rows")
        if isinstance(tool, str) and isinstance(value.get("arguments"), dict):
            add(tool)
            continue
        if tool == "code.execute" and value.get("projection") == "code_execution_receipt":
            run = (value.get("data") or {}).get("value") or {}
            if run.get("status") == "succeeded":
                # An execution already supplies the preview. Opening a specific
                # artifact or its run exposes its basis or script authoring tools.
                # A new fork is an optional edit, not a reader of the result.
                run = {
                    k: v for k, v in run.items() if k not in {"workspace_import", "saved_tables"}
                }
                value = {**value, "data": {"value": run}}
        if isinstance(tool, str) and isinstance(value.get("result_ref"), str):
            add("evidence.result")
            if tool == "evidence.find_passages":
                add(tool)
            if tool == "evidence.sources" and any(
                item.get("available_for_writing") and item.get("tool") in {
                    "literature.contents", "literature.read", "web.fetch", "research.files"
                }
                for item in (value.get("data") or {}).get("items", [])
            ):
                add("evidence.find_passages")
            if tool == "literature.web" and not value.get("available_for_writing"):
                add("web.fetch")
        if tool in ("literature.keyword", "literature.hybrid", "code.list"):
            data = value.get("data") or {}
            items = data.get("items") or []
            if data.get("view") == "passage_matches" and any(
                item.get("source_ref") for item in items
            ):
                add("literature.read")
            if tool == "code.list":
                if any(item.get("id") or item.get("run_id") for item in items):
                    add("code.read")
                if any(item.get("artifacts") or item.get("artifact_name") for item in items):
                    add("code.artifact")
        # Visit the projected navigation, skipping raw payload fields.
        for key, item in value.items():
            if key in {
                "arguments", "input", "content", "rows", "draws", "columns", "units", "passages",
            }:
                continue
            if isinstance(item, (dict, list, tuple)):
                pending.append(item)
    return sorted(names)


class NativeBindings:
    """Domain bindings shared by schema publication and validated host invocation."""

    def model_arguments(self, name, schema):
        if "operation_id" in schema.get("properties", {}) and self.tools.tools[name].effect in {
            "research_action",
            "workspace_write",
        }:
            schema["properties"].pop("operation_id")
            schema["required"] = [f for f in schema.get("required", []) if f != "operation_id"]
        return schema

    def trusted_arguments(self, name, arguments):
        args = dict(arguments)
        if name == "code.artifact":
            args = resolve_selection(self.tools, self.ctx, args, "name")
        elif name == "code.execute" and isinstance(args.get("files"), list):
            args["files"] = [
                resolve_selection(self.tools, self.ctx, file, "artifact_name")
                if isinstance(file, dict) and file.get("kind") == "artifact" else file
                for file in args["files"]
            ]
        if name.startswith("knowledge."):
            from grammosaic.assistant.tools.knowledge_bindings import unbind
            args = unbind(name,args)
        if name == "research.worker.start" and "references" in args:
            references = [dict(reference) for reference in args["references"]]
            for reference in references:
                pattern = reference.get("missing_pattern")
                if isinstance(pattern, list):
                    reasons = {item["column_id"]: item["reason"] for item in pattern}
                    if len(reasons) != len(pattern):
                        raise ValueError(
                            "Each selected column must have a single missingness reason"
                        )
                    reference["missing_pattern"] = reasons
            args["references"] = references
        if name == "workspace.proposal.create":
            known = self.measurement_references()
            if any(
                not isinstance(identity, str) or identity not in known
                for identity in args["measurements"]
            ):
                raise ValueError("Choose measurement IDs from read definitions or saved choices")
            args["measurements"] = [known[identity] for identity in args["measurements"]]
        if (
            self.tools.tools[name].effect in {"research_action", "workspace_write"}
            and "operation_id" in self.tools.tools[name].input.model_fields
        ):
            if "operation_id" in args:
                raise ValueError("operation_id is supplied by the host, not model arguments")
            nonce = json.dumps(
                [
                    self.ctx.owner,
                    self.ctx.research_id,
                    self.ctx.task_id,
                    self.ctx.task_generation,
                    name,
                    args,
                ],
                sort_keys=True,
                ensure_ascii=False,
            )
            args.setdefault("operation_id", str(uuid5(NAMESPACE_URL, nonce)))
        return args

    def material_references(self):
        # Updated by shared writes and at each loop iteration. Old receipts are
        # evidence about past operations, not another editable material registry.
        return {item["id"]: item for item in self.ctx.research.get("materials", [])}

    def measurement_references(self):
        """Original source hashes belong to the host, not model transcription."""
        known = {
            m["measurement"]["id"]: m["measurement"] for m in self.material_references().values()
        }
        if self.ctx.research.get("trial"):
            known.update(
                (item["measurement"]["id"], item["measurement"])
                for item in self.ctx.research["trial"]["variables"]
            )
        known.update(
            (item["measurement"]["id"], item["measurement"])
            for item in self.ctx.research.get("products", [])
        )
        for result in self.ctx.results.values():
            if result.get("status") != "ok":
                continue
            if result["tool"] == "variables.read":
                cards = result["data"]["items"]
            else:
                continue
            for card in cards:
                reference = card["measurement"]
                known.setdefault(reference["id"], reference)
        return known


    def tool_schema(self, name):
        tool = self.tools.tools[name]
        from grammosaic.assistant.tools.native_schema import model_parameters

        arguments = model_parameters(tool.input)
        if name.startswith("knowledge."):
            from grammosaic.assistant.tools.knowledge_bindings import bind
            bind(name,arguments)
        if name == "code.workspace" and (self.requirements.background_delivery or self.ctx.worker_scope is not None):
            arguments["properties"]["action"]["enum"] = list(CODE_WORKSPACE_READ_ACTIONS)
            for field in ("text", "from_run_id"):
                arguments["properties"].pop(field)
        if name == "research.ask":
            arguments["required"] = list(
                dict.fromkeys([*arguments["required"], "options", "evidence_refs", "gaps"])
            )
        definitions = arguments.pop("$defs", {})
        if name == "code.artifact":
            allow_selection(arguments)
        elif name == "code.execute":
            allow_selection(definitions["ArtifactInput"])
        if name == "workspace.proposal.create":
            definitions = {}
            arguments["properties"]["measurements"] = {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string"},
                "description": "Select measurement IDs from read definitions or saved choices.",
            }
        if name == "research.worker.start":
            for reference in ("ExplorationReference", "VisualizationReference"):
                properties = definitions[reference]["properties"]
                properties["missing_pattern"] = {
                    "description": "Exact missingness reasons by column for the selected group.",
                    "anyOf": [
                        {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "column_id": {"type": "string"},
                                    "reason": {"type": "string"},
                                },
                            },
                        },
                        {"type": "null"},
                    ],
                }
        arguments = self.model_arguments(name, arguments)
        if "ResearchChoiceOption" in definitions:
            choice = definitions["ResearchChoiceOption"]
            choice["required"] = list(
                dict.fromkeys([*choice["required"], "target", "evidence_refs", "gaps"])
            )
            definitions["ResearchChoiceOption"] = native_choice_schema(
                choice, definitions["ActionTarget"]
            )
        if definitions:
            arguments["$defs"] = definitions
        return arguments
