"""Native tool contracts bind issued scientific identities at the tool boundary."""

import json
import re
from dataclasses import replace
from uuid import NAMESPACE_URL, uuid5

from grammosaic.assistant.tools.capability_routes import (
    OBJECT_READERS,
    TABLE_BASIS,
    WORKSPACE_OVERVIEW,
)
from grammosaic.assistant.tools.selection_bindings import (
    allow_selection,
    resolve_basis,
    resolve_selection,
)
from grammosaic.assistant.tools.types import (
    CODE_WORKSPACE_READ_ACTIONS,
    CODE_WRITES,
    REPORT_SUGGESTION_FIELDS,
)
from grammosaic.assistant.workflows.advice import native_choice_schema
from grammosaic.assistant.workflows.tabular_feedback import complete_upload_page

RECEIPT_READERS = frozenset().union(
    *OBJECT_READERS.values(),
    {
        "knowledge.choices",
        "data.source_schema",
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
        "evidence.page",
        "web.fetch",
        "research.history",
        "research.memory",
        "research.record.read",
        "workspace.read",
        "variables.source",
        "workspace.requirement.read",
    },
)


def addressed_readers(request):
    """Offer readers for explicit identifiers. No retrieval, selection or consent from prose."""
    from research_data.source_catalog import PUBLIC_SOURCES

    if request.get("source") != "actual_user_message":
        return set()
    text = request.get("text") or ""
    readers = set()
    if re.search(r"(?<![A-Za-z0-9])10\.\d{4,9}/[^\s<>]+", text):
        readers.add("literature.catalogue")
    # Data source identifiers next to non-Latin text are still explicit.
    # EDGE is also an ordinary English word.
    for name in re.findall(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)?", text):
        source = name.lower()
        if source == "d-place":
            source = "dplace"
        if source in PUBLIC_SOURCES and (source != "edge" or name == "EDGE"):
            readers.add("data.source_schema")
            break
    return readers


def opening_tools(permitted, references=()):
    """A reference opens its readers. Choose an analysis or an authoring action separately."""
    names = set()
    for reference in references:
        kind = reference["kind"]
        names.update(OBJECT_READERS.get(kind, ()))
        if kind == "code" and (reference.get("request") or reference).get("artifact_name"):
            names.add("code.artifact")
    return sorted(names & set(permitted))


def _record_inputs(reading):
    # Only the chart projection can issue these controls. Never descend into
    # arbitrary "items" arrays, which may be data from an uploaded document.
    for key in ("visual_selection", "selected_marks"):
        chart = reading.get(key)
        if not isinstance(chart, dict):
            continue
        for mark in _views(chart.get("items")):
            yield from _views(mark.get("record_inputs"))


def _tabular_upload(file):
    return (
        isinstance(file, dict) and file.get("purpose") == "data"
        and str(file.get("filename", "")).lower().endswith((".csv", ".tsv", ".tab", ".xlsx"))
    )


def has_upload_source(inquiry, files):
    """Use only the selected output's declared readers and this study's own file directory."""
    ids = {
        action["arguments"]["file_id"]
        for source in inquiry.get("source_tables") or ()
        if (action := source.get("read")) and action.get("tool") == "research.files"
        and (action.get("arguments") or {}).get("file_id")
    }
    return bool(ids) and any(f.get("id") in ids and _tabular_upload(f) for f in files)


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
            if not _tabular_upload(file):
                continue
        elif kind == "project_file":
            project = reading.get("project") or {}
            if (
                key != "complete_file" or not isinstance(reading.get("text"), str)
                or not project.get("id") or project["id"] != mount.get("project_id")
                or project.get("revision") != mount.get("revision")
                or (reading.get("member") or {}).get("path") != mount.get("path")
            ):
                continue
        elif kind == "artifact" and mount.get("artifact_name"):
            if not mount["artifact_name"].lower().endswith((".csv", ".tsv", ".xlsx")):
                continue
        elif kind not in (
            "knowledge",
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
    for entry in _record_inputs(reading):
        kinds.update(computation_inputs({"selected_file": entry.get("selected_file")}))
    # A linked run can supply existing scripts even when copying one is forbidden.
    if (
        "artifact" in kinds
        and isinstance(run := reading.get("run_read"), dict) and run.get("tool") == "code.read"
        and isinstance(read := reading.get("read"), dict) and read.get("tool") == "code.artifact"
    ):
        project = reading.get("project_read")
        if isinstance(project, dict) and project.get("tool") == "research.files":
            kinds.add("project")
        else:
            kinds.add("script")
    if any(
        isinstance(item, dict) and (item.get("mount_again") or {}).get("kind") == "run_input"
        for item in reading.get("resolved_files") or ()
    ):
        kinds.add("run_input")
    return kinds


def receipt_inputs(receipt, *, defer_upload=False):
    if receipt.get("tool") == "workspace.read" and receipt.get("status") == "ok":
        trace = (receipt.get("data") or {}).get("evidence") or {}
        if (trace.get("target") or trace.get("position") or {}).get("kind") == "code":
            kinds = computation_inputs(trace.get("original"))
            for link in trace.get("inputs", ()):
                kinds.update(computation_inputs(link))
            return kinds
    if receipt.get("status") == "ok" and receipt.get("tool") in {
        "knowledge.choices", "knowledge.read", "knowledge.rows", "knowledge.adopt",
    }:
        value = (receipt.get("data") or {}).get("value") or {}
        if receipt["tool"] == "knowledge.choices":
            tables = (
                use for q in value.get("questions", []) for use in q.get("uses", [])
            )
        elif receipt["tool"] == "knowledge.read":
            tables = [value.get("table") or {}]
        else:
            tables = [value]
        if any((table.get("complete_file") or {}).get("kind") == "knowledge" for table in tables):
            return {"knowledge"}
        return set()
    if receipt.get("tool") not in {
        "project.inspect", "project.edit", "code.execute",
        "workspace.reference", "code.artifact", "research.files", "code.read", "exploration.sample",
        "web.import_data",
    } or receipt.get("status") != "ok":
        return set()
    value = (receipt.get("data") or {}).get("value")
    if (
        defer_upload and receipt["tool"] == "research.files"
        and isinstance(value, dict) and complete_upload_page(value)
    ):
        return set()
    if receipt["tool"] == "code.execute":
        return {"project"} if isinstance(value, dict) and value.get("project") else set()
    kinds = computation_inputs(value)
    if receipt["tool"] in {"project.inspect", "project.edit"} or (
        receipt["tool"] in {"research.files", "code.read"} and isinstance(value, dict)
        and value.get("project")
    ):
        kinds.add("project")
    if receipt.get("tool") == "code.read":
        if receipt.get("table_mounts"):
            kinds.add("artifact")
        if isinstance(value, dict) and value.get("workspace_import"):
            kinds.add("script")
    return kinds


# Traverse only views that the host constructs. In particular, values supplied by an
# artifact, table, knowledge edition or an arbitrary evidence pointer are not views.
_VIEW_GROUPS = frozenset({
    "artifacts", "saved_tables", "files", "resolved_files", "input_files",
    "visual_selection", "selected_marks", "focus", "denominator", "missing_diagnosis",
    "common_samples", "common_sample", "matched_sample", "descriptive", "diagnosis",
    "left", "right", "selected_passages", "publication", "publications", "categories",
    "priorities", "source_tables", "object_lookup", "objects", "candidates", "matches",
    "card", "retrieval_paths", "targets", "background_status", "pairing_scenarios",
    "source_details", "sections", "documents",
    "active_work", "completed_code_runs", "current_work", "index", "references",
    "memory", "reports", "readings", "analyses", "visualizations", "evidence_uses",
    "adopted", "knowledge_choices", "pairings", "sample_checks", "material_uses",
    "working_materials",
})
_ACTION_SLOTS = frozenset({
    "read", "read_match", "next_search", "workspace_import", "other_saved_runs",
    "project_read", "diff_read",
    "all_matches", "outline", "expand", "public_source_directory",
    "designs", "runs", "report", "details",
})


def _views(value):
    if isinstance(value, dict):
        yield value
    elif isinstance(value, (list, tuple)):
        yield from (item for item in value if isinstance(item, dict))


def _actions(view):
    for field, item in view.items():
        if (field == "records" and isinstance(item, dict)
                and item.get("tool") == "exploration.diagnose"):
            yield item
        elif field.endswith("_reads") and isinstance(item, dict):
            yield from (action for action in item.values() if isinstance(action, dict))
        elif field in _ACTION_SLOTS or field.endswith(("_read", "_reads")):
            yield from _views(item)


def _receipt_views(receipt):
    """Use the verified reader and the selected position, never fields inside raw content."""
    data = receipt.get("data")
    if not isinstance(data, dict):
        return
    tool = receipt.get("tool")
    body = data.get("value")
    if tool == "evidence.result":
        reference = receipt.get("object_ref") or (receipt.get("input") or {}).get("result_ref")
        if not isinstance(reference, str):
            return
        path = reference.partition("#")[2]
        issuer = receipt.get("reading_tool")
        if not path:
            if (isinstance(body, dict) and body.get("result_ref") == reference
                    and isinstance(body.get("data"), dict)):
                yield body
        elif issuer and issuer != tool:
            if path == "/data" and isinstance(body, dict):
                yield {"tool": issuer, "data": body}
            elif path == "/data/value":
                yield {"tool": issuer, "data": data}
            elif (path == "/data/value/members"
                  and issuer in ("workspace.reference", "workspace.visualization.read")):
                yield from _views(body)
        return
    yield data
    if isinstance(body, dict):
        if (tool == "code.execute" and receipt.get("projection") == "code_execution_receipt"
                and body.get("status") == "succeeded"):
            # Show the computed preview before offering optional edits to its script.
            body = {k: v for k, v in body.items() if k not in {"workspace_import", "saved_tables"}}
        yield body
        if tool == "data.connections" and body.get("kind") == "coverage":
            yield from _views((body.get("summary") or {}).get("matched_sample"))
        if tool == "research.memory":
            yield from _views(body.get("entries"))
        if tool == "exploration.sample":
            yield from _views((body.get("observation_evidence") or {}).get("works"))
    if tool == "literature.catalogue":
        yield from _views(data.get("study_matches"))
    if tool in {
        "code.list", "variables.read", "variables.source", "variables.keyword",
        "variables.semantic", "literature.keyword", "literature.hybrid",
        "literature.catalogue", "evidence.sources",
    }:
        yield from _views(data.get("items"))
    if tool == "workspace.read" and isinstance(data.get("evidence"), dict):
        yield from _views(data["evidence"].get("original"))
    if tool == "workspace.read" and isinstance(audit := data.get("audit"), dict):
        yield from _views(audit.get("items"))
    if tool == "workspace.report.read" and isinstance(body, dict):
        reading = (receipt.get("input") or {}).get("reading")
        yield from _views(body.get("recorded_disagreements"))
        if reading == "audit":
            yield from _views(body.get("items"))
            yield from _views(body.get("current_request"))
            yield from _views(body.get("commissions"))
        elif reading == "trace":
            for section in (
                "evidence", "results", "comparisons", "editions", "unassigned_run_diagnostics",
            ):
                yield from _views(body.get(section))
            for judgment in _views(body.get("judgments")):
                yield judgment
                yield from _views(judgment.get("update"))
                for finding in _views(judgment.get("finding")):
                    yield from _views(finding.get("original_reads"))
                    yield from _views(finding.get("reads"))
    if tool == "workspace.read" and isinstance(judgments := data.get("judgments"), dict):
        yield judgments
        for answer in _views(judgments.get("answers")):
            yield answer
            yield from _views(answer.get("evidence_roles"))
            yield from _views(answer.get("record_objections"))


def _workspace_projection(requests):
    """Keep every issued address callable, including mixed audit and table reads."""
    group = WORKSPACE_OVERVIEW
    for request in requests:
        part = request.get("part", "overview")
        if part in ("overview", "audit", "inquiry", "judgments") and not (
            "target" in request or "member_offset" in request
        ):
            continue
        target = request.get("target")
        if (
            part != "evidence" or not isinstance(target, dict) or target.get("kind") != "code"
            or {"member_focus", "sample_reading", "source_record"}.intersection(target)
        ):
            return None
        group = TABLE_BASIS
    return group


def direct_readers(permitted, *projections, selected=None):
    """Resolve actions only in host navigation slots, never by searching document content."""
    allowed = set(permitted) & RECEIPT_READERS
    names = set()
    workspace_reads = []

    def action(item):
        tool = item.get("tool")
        if isinstance(tool, str) and isinstance(item.get("arguments"), dict):
            names.add(tool)
            if tool == "workspace.read":
                workspace_reads.append(item["arguments"])

    pending = [view for projection in projections for view in _views(projection)]
    while pending:
        view = pending.pop()
        tool = view.get("tool")
        if isinstance(tool, str) and isinstance(view.get("arguments"), dict):
            action(view)
            continue
        for item in _actions(view):
            action(item)
        for entry in _record_inputs(view):
            if isinstance(entry.get("read"), dict):
                action(entry["read"])
        locator = view.get("locate_text")
        if (isinstance(locator, dict) and locator.get("tool") == "evidence.find_passages"
                and isinstance(locator.get("result_ref"), str)):
            names.add("evidence.find_passages")
        for field in _VIEW_GROUPS.intersection(view):
            pending.extend(_views(view[field]))
        if isinstance(view.get("sample_ref"), str):
            names.update(("exploration.sample", "exploration.diagnose"))
            if view.get("view") in ("quality", "evidence", "languages"):
                names.update(("exploration.pairing", "exploration.pairing_compare"))
            elif view.get("matching"):
                names.add("exploration.pairing")
        if view.get("design_ref") or view.get("design_refs") or view.get("formation_version"):
            names.add("exploration.form")
        if view.get("scenario_ref"):
            names.add("exploration.pairing")
        if not isinstance(tool, str):
            continue
        pending.extend(_receipt_views(view))
        data = view.get("data") or {}
        if not isinstance(data, dict):
            continue
        if tool in {"variables.read", "data.assets"} and view.get("status") == "ok":
            names.add("data.source_schema")
        if tool == "knowledge.find":
            names.add("knowledge.read")
        if tool == "knowledge.read" and (data.get("value") or {}).get("table"):
            names.add("knowledge.rows")
        if isinstance(view.get("result_ref"), str):
            names.add("evidence.result")
            if tool == "evidence.find_passages":
                names.add(tool)
            if tool == "evidence.sources" and any(
                item.get("available_for_writing") and item.get("tool") in (
                    "literature.contents", "literature.read", "web.fetch", "research.files"
                )
                for item in _views(data.get("items"))
            ):
                names.add("evidence.find_passages")
            if tool == "literature.web" and not view.get("available_for_writing"):
                names.add("web.fetch")
        if tool in ("literature.keyword", "literature.hybrid", "code.list"):
            items = data.get("items")
            if data.get("view") == "passage_matches" and any(
                item.get("source_ref") for item in _views(items)
            ):
                names.add("literature.read")
            if tool == "code.list":
                if any(item.get("id") or item.get("run_id") for item in _views(items)):
                    names.add("code.read")
                if any(i.get("artifacts") or i.get("artifact_name") for i in _views(items)):
                    names.add("code.artifact")
    if (
        selected is not None
        and workspace_reads
        and "workspace.read" in allowed
        and (group := _workspace_projection(workspace_reads))
    ):
        selected.append(group)
    return sorted(names & allowed)


class NativeBindings:
    """Domain bindings shared by schema publication and validated host invocation."""

    operation_limits = frozenset()

    @property
    def workspace_read_only(self):
        return self.requirements.background_delivery or "edit" in self.operation_limits

    @property
    def no_calculations(self):
        return self.requirements.background_delivery or "compute" in self.operation_limits

    @property
    def report_suggestions_only(self):
        limits = self.operation_limits
        return "report" in limits and "report_suggestion" not in limits

    @property
    def code_writes(self):
        """Only suggested writes. The workspace reader remains independently available."""
        writes = CODE_WRITES.intersection(self.permitted_routes())
        return writes - {"code.workspace", "code.edit"} if self.workspace_read_only else writes

    def model_tool(self, name):
        """Use the same permissions for the unopened index and the opened contract."""
        tool = self.tools.tools[name]
        if name == "workspace.report.generate" and self.report_suggestions_only:
            return replace(
                tool, discovery_summary="Propose local report changes for researcher review.",
                description="Read the maintained primary report with reading=revision. "
                "Send its report_id, a suggestion explaining the change, and text_edits or "
                "citation_edits. Leave adoption to the researcher. No publication.",
            )
        if not (self.workspace_read_only if name == "code.workspace" else self.no_calculations):
            return tool
        if name == "exploration.read":
            return replace(
                tool, discovery_summary="Reopen observations for the submitted selection.",
                description="Use an exact attached read_query or the previous subject's supplied "
                "query. Only offset and limit may change.",
            )
        if name == "exploration.sample":
            return replace(
                tool, discovery_summary="Read the original frozen sample and its observations.",
                description="Reopen frozen members, levels, relationships and formation. "
                "Use the saved evidence receipt for an earlier estimate or table.",
            )
        if name == "exploration.form":
            return replace(
                tool, discovery_summary="Reopen the original sample design.",
                description="Read a frozen design by design_ref and mode=read. "
                "Use exploration.sample for each saved selection.",
            )
        if name == "exploration.imputation":
            return replace(
                tool, discovery_summary="Inspect auxiliary coverage on an existing sample.",
                description="Read support, work overlap and coding notes on the frozen sample "
                "before intersection. To read prior estimates use their original receipt.",
            )
        if name != "code.workspace":
            return tool
        return replace(
            tool,
            discovery_summary="List, read, search or diff saved scripts.",
            description=(
                "Inspect saved files. List entries or supply name to read, search a literal "
                "query or diff against a parent or from_name/from_revision. Use revision for "
                "historical source and start_line/line_count to page."
            ),
        )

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
        elif name == "workspace.read" and args.get("part") == "evidence":
            args["target"] = resolve_basis(self.tools, self.ctx, args.get("target"))
        elif name == "code.execute" and isinstance(args.get("files"), list):
            args["files"] = [
                resolve_selection(self.tools, self.ctx, file, "artifact_name")
                if isinstance(file, dict) and file.get("kind") == "artifact" else file
                for file in args["files"]
            ]
        if name.startswith("knowledge."):
            from grammosaic.assistant.tools.knowledge_bindings import unbind
            args = unbind(name, args)
        if name == "workspace.proposal.create":
            measurements = args.get("measurements")
            if not isinstance(measurements, list) or not measurements:
                raise ValueError("measurements: supply a nonempty array of measurement IDs.")
            known = self.measurement_references()
            for index, identity in enumerate(measurements):
                if not isinstance(identity, str) or identity not in known:
                    raise ValueError(
                        f"measurements.{index}: choose measurement IDs from read definitions "
                        "or saved choices."
                    )
            args["measurements"] = [known[identity] for identity in measurements]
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
            bind(name, arguments)
        if name == "code.workspace" and self.workspace_read_only:
            arguments["properties"]["action"]["enum"] = list(CODE_WORKSPACE_READ_ACTIONS)
            for field in ("text", "from_run_id"):
                arguments["properties"].pop(field)
        if name == "workspace.report.generate" and self.report_suggestions_only:
            fields = arguments["properties"] = {
                k: v for k, v in arguments["properties"].items() if k in REPORT_SUGGESTION_FIELDS
            }
            fields["report_id"] = {"type": "string", "minLength": 1}
            fields["suggestion"] = {"type": "string", "minLength": 1}
            fields["text_edits"]["description"] = "Propose wording changes to these passages."
            fields["complete"] = {"type": "boolean", "enum": [False], "default": False}
            arguments["required"] = ["report_id", "suggestion"]
        elif name == "workspace.report.generate" and not self.current_delegation():
            arguments["properties"].pop("closure_record_id")
        if self.no_calculations and name == "research.review":
            arguments["properties"].pop("allow_calculation")
        if self.no_calculations and name == "exploration.sample":
            fields = arguments["properties"]
            fields.pop("estimate", None)
            fields.pop("weighting", None)
            fields["view"]["enum"].remove("table")
        if self.no_calculations and name in {"exploration.form", "exploration.imputation"}:
            design = name == "exploration.form"
            keys = ("mode", "design_ref") if design else (
                "mode", "sample_ref", "target_column", "predictor_columns"
            )
            fields = {k: arguments["properties"][k] for k in keys}
            fields["mode"] = {"type": "string", "const": "read" if design else "coverage"}
            arguments["properties"] = fields
            if design:
                arguments["required"] = list(keys)
        if name == "research.ask":
            arguments["required"] = list(
                dict.fromkeys([*arguments["required"], "options", "evidence_refs", "gaps"])
            )
        definitions = arguments.pop("$defs", {})
        if name == "code.artifact":
            allow_selection(arguments)
        elif name == "workspace.read":
            allow_selection(arguments, field="target")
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
