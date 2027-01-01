"""Open-code inputs, artifacts and execution outcomes."""

import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

import research_methods

from grammosaic.assistant.project_readings import project_reader
from grammosaic.assistant.tools.types import CODE_WRITES, INLINE_CODE_CHARACTERS
from grammosaic.research.chart_records import table_fields
from grammosaic.research.cited_objects import original_reader
from grammosaic.research.code_basis import bound_inputs
from grammosaic.research.code_inputs import (
    artifact_mount,
    frozen_mount,
    matching_input_read,
    source_table_summary,
    upload_location,
    upload_mount,
)
from grammosaic.research.delivery import TABLE_MEDIA_TYPES, visible_output_name
from grammosaic.research.evidence_parts import ChartUpload

from .analysis_evidence import evidence_read
from .object_facts import artifact_access, large_table_position, workspace_import
from .tabular_feedback import (
    COMPLETE_TABLE_CHARACTERS,
    compact_table,
    positioned_table,
    selected_records,
    selection_directory,
)

_FILE_DETAILS = ("provenance", "layout", "read_examples")
_FILE_READ_NOTE = (
    "file_read opens the frozen descriptor; detail_refs locate its individual fields."
)
_INLINE_STDERR_CHARACTERS = 8000
_INSTALLED_ROOTS = (
    (str(Path(__file__).resolve().parents[2]) + "/", "grammosaic/"),
    (str(Path(research_methods.__file__).resolve().parent) + "/", "research_methods/"),
    (str(Path(sys.prefix).resolve()) + "/", "<runtime>/"),
    (str(Path(sys.base_prefix).resolve()) + "/", "<runtime>/"),
)
_WORKSPACE_LOCATION = re.compile(
    r'^[ \t]*File "(?:/work/)?scripts/(?P<python>[^"\n]+)", line (?P<py_line>[1-9][0-9]{0,8})\b'
    r'|^[ \t]*(?:Error[^\n]*?:[ \t]+)?(?:/work/)?scripts/'
    r'(?P<r>[^:\n]+):(?P<r_line>[1-9][0-9]{0,8}):',
    re.MULTILINE,
)


def _svg_labels(content):
    """Read plot labels, not paths, embedded images or each mark's tooltip."""
    try:
        if "<!ENTITY" in content:
            return None
        root = ElementTree.fromstring(content)
    except (ElementTree.ParseError, ValueError):
        return None
    if root.tag.rsplit("}", 1)[-1] != "svg":
        return None
    parts = [root.get("aria-label", "")]
    for node in root:
        if node.tag.rsplit("}", 1)[-1] in {"title", "desc"}:
            parts.append("".join(node.itertext()))
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "text":
            parts.append("".join(node.itertext()))
    return "\n".join(s for part in parts if (s := part.strip()))


def artifact_text_overview(receipt):
    """Keep original bytes available to code without putting a whole plot in a CLI turn."""
    value = receipt["data"]["value"]
    content = value.get("content")
    if not isinstance(content, str):
        return None
    svg = value.get("media_type") == "image/svg+xml" or value["name"].lower().endswith(".svg")
    if not svg and len(content) <= COMPLETE_TABLE_CHARACTERS:
        return None
    view = {k: v for k, v in value.items() if k != "content"}
    view["content_ref"] = receipt["result_ref"] + "#/data/value/content"
    view["content_characters"] = len(content)
    if svg:
        labels = _svg_labels(content)
        if labels:
            view["svg_labels"] = labels[:COMPLETE_TABLE_CHARACTERS]
            view["labels_truncated"] = len(labels) > COMPLETE_TABLE_CHARACTERS
        view["reading_note"] = (
            "SVG text only where available. Geometry, embedded images and mark tooltips were "
            "not inspected. Read the source table for exact values or mount complete_file in code."
        )
    else:
        view["content_preview"] = content[:COMPLETE_TABLE_CHARACTERS]
        view["reading_note"] = (
            "Only the beginning is shown. Mount complete_file in code for the whole file."
            + (" Read selected JSON fields with code.artifact and pointer."
               if value["name"].lower().endswith(".json") else "")
        )
    return view


def _diagnostic_preview(text):
    """Make system traceback frames portable. Keep script paths and output data intact."""
    if not text:
        return text
    for root, label in _INSTALLED_ROOTS:
        if root in text:
            text = text.replace('File "' + root, 'File "' + label)
    return text


def workspace_failure(value, snapshot, code_writes):
    stderr = value.get("stderr") or ""
    last_line = stderr.rstrip().rpartition("\n")[-1].strip()
    sites = {}
    entry_lines = (value.get("code") or "").splitlines()
    for match in _WORKSPACE_LOCATION.finditer(stderr):
        name = match["python"] or match["r"]
        if name in snapshot["files"]:
            line = int(match["py_line"] or match["r_line"])
            source_window = {
                "action": "read", "name": name,
                "start_line": max(1, line - 3), "line_count": 7,
            }
            start_line = source_window["start_line"]
            sites[name, line] = {
                "name": name,
                "revision": snapshot["files"][name],
                "line": line,
                "context_read": {
                    "tool": "code.workspace",
                    "arguments": {**source_window, "revision": snapshot["files"][name]},
                },
            }
            if name == snapshot["entry"] and line <= len(entry_lines):
                sites[name, line]["context"] = [
                    {"line": i, "text": source[:300]}
                    for i, source in enumerate(
                        entry_lines[start_line - 1 : start_line + 6], start_line
                    )
                ]
    failure = {
        "message": value.get("error") or last_line[:1000]
        or f"Execution ended with status {value['status']} (exit code {value.get('exit_code')}).",
        "entry": snapshot["entry"],
        "locations": list(sites.values())[-8:],
    }
    if not {"code.edit", "code.execute"} <= code_writes:
        return {**failure, "instruction": (
            "Inspect stderr, the pinned source and any saved artifacts. "
            "Identify the failed run and explain the obstacle."
        )}
    retry = {
        key: value[key]
        for key in ("title", "language", "analysis_id", "science_choices", "background")
        if value.get(key) is not None
    }
    if analysis_id := (value.get("analysis") or {}).get("id"):
        retry["analysis_id"] = analysis_id
    mounted = {item["name"] for item in value.get("resolved_files") or []}
    declared = {item["name"] for item in value.get("files") or [] if item.get("name")}
    can_inherit = mounted == declared
    if len(snapshot["files"]) > 1:
        retry["workspace_snapshot"] = {
            "entry": snapshot["entry"],
            "files": [{"name": name, "revision": rev} for name, rev in snapshot["files"].items()],
        }
        retry_note = (
            " In the retry snapshot, replace each edited file's revision "
            "with its edit receipt."
        )
    else:
        retry["workspace_entry"] = snapshot["entry"]
        retry_note = ""
    return {
        **failure,
        **({"retry": {
            "tool": "code.execute",
            "arguments": {**retry, "inherit_inputs_from_run_id": value["id"]},
        }} if can_inherit else {"input_block": (
            "This run did not freeze all its declared files. Resolve the missing bindings and "
            "supply the required inputs explicitly before retrying."
        )}),
        "instruction": (
            "Read the pinned source at the reported "
            "locations before editing. When the task permits "
            "editing, use code.edit(name, base_revision, "
            "edits=[{old_text, new_text}]) for targeted "
            "replacements. If the edit reports a revision conflict, "
            "read the current source without a revision argument "
            "and reassess the repair. If no line was "
            "reported, inspect stderr and the pinned entry. "
            "Retry after repairing the cause." + retry_note + " "
            "Use artifact_reads to inspect files saved by this run. "
            "If the repair is blocked, state the concrete obstacle and identify this failed run."
        ),
    }


def run_file_preview(preview):
    """Show the frozen input's shape in run status. Its file reader supplies examples."""
    if not isinstance(preview, dict) or preview.get("status") != "available":
        return preview
    def shape(node):
        retained = {k: v for k, v in node.items()
                    if k not in {"example_fields", "first_item", "objects", "collections"}}
        if isinstance(first := node.get("first_item"), dict):
            retained["first_item"] = shape(first)
        for group in ("collections", "objects"):
            if group in node:
                retained[group] = {name: shape(item) for name, item in node[group].items()}
        return retained

    summary = {k: v for k, v in preview.items() if k != "first_rows"}
    if isinstance(structure := preview.get("structure"), dict):
        summary["structure"] = shape(structure)
    return summary


def _share_source_shapes(files):
    """Share only identical nested metadata shapes in this execution's projected files."""
    seen = {}
    for item in files:
        preview = item.get("preview") or {}
        if (
            item.get("kind") != "source_table" or not item.get("preview_read")
            or not isinstance(preview, dict) or preview.get("status") != "available"
        ):
            continue
        structure = preview.get("structure")
        if not isinstance(structure, dict) or not structure.get("objects") or not item.get("name"):
            continue
        key = json.dumps({"objects": structure["objects"]}, ensure_ascii=False, sort_keys=True)
        first = seen.setdefault(key, item["name"])
        pointer = {"objects_same_as_input": first}
        if first != item["name"] and len(json.dumps(pointer, ensure_ascii=False)) < len(key):
            shape = {k: v for k, v in structure.items() if k != "objects"}
            item["preview"] = {**preview, "structure": {**shape, **pointer}}


def code_target_reads(targets):
    reads = []
    for target in targets:
        if target.get("kind") != "code":
            continue
        args = {"run_id": target["id"]}
        if target.get("artifact_name") or target.get("pointer"):
            artifact = original_reader(target)
            if artifact not in reads:
                reads.append(artifact)
        run = {"tool": "code.read", "arguments": args}
        if run not in reads:
            reads.append(run)
    return reads


def _input_file(item, location, *, include_source):
    """Keep a selected input usable without echoing all the resolved indices."""
    origin = item.get("run_id")
    if not origin:
        return item
    source = dict(item)
    if item.get("kind") == "artifact" and item.get("artifact_name"):
        args = {"run_id": origin, "name": item["artifact_name"]}
        if rows := item.get("row_indices"):
            if not compact_table(rows):
                source["row_indices"] = {"selection_ref": location + "/row_indices"}
            args["row_indices"] = source["row_indices"]
        if include_source:
            source["source_read"] = {"tool": "code.artifact", "arguments": args}
    elif include_source and item.get("kind") == "run_input":
        source["source_read"] = {
            "tool": "code.read",
            "arguments": {"run_id": origin, "input_file": item.get("input_name") or item["name"]},
        }
    return source


def _saved_table(table, location):
    return {**positioned_table(table, location), "attach_ref": location}


def _artifact_feedback(item, location):
    # Reuse the existing URL slot. Only whole delivered tables get a download action.
    shown = {**item, "attach_ref": location}
    if item.get("media_type") not in TABLE_MEDIA_TYPES:
        return shown
    url = shown.pop("url", None)
    if (
        url and item.get("size") and not item.get("view_error")
        and visible_output_name(item["name"])
    ):
        shown["download_url"] = url + "#download"
    return shown


def _chart_source(value, csv_files):
    source = {"tool": "chart.save", "run_id": value["id"], "csv_files": csv_files}
    # A missing source still makes the declared column ambiguous. Other
    # columns on the same input remain usable when their indices verified.
    candidates = {}
    for item, use in bound_inputs(value):
        output, column = use["output"], use.get("source_rows_column")
        if column and output in csv_files:
            candidates.setdefault((output, column), {})[use["name"]] = item
    for artifact in value["artifacts"]:
        for link in artifact.get("unresolved_row_links") or ():
            key = artifact["name"], link["source_rows_column"]
            candidates.setdefault(key, {})[link["name"]] = {}
    available = {}
    for (output, column), mounts in candidates.items():
        if len(mounts) != 1:
            continue
        mount, item = next(iter(mounts.items()))
        if (
            item.get("kind") == "artifact"
            and (item.get("artifact_name") or item.get("format") == "csv")
            or item.get("kind") == "upload" and item.get("format") in {"csv", "tsv"}
        ):
            available.setdefault(output, {})[column] = mount
    if available:
        source.update(
            linked_records=available,
            members="For actual participants, use chart.member_links with source_rows_column "
            "and member_unit. Other linked rows remain calculation inputs.",
        )
    return source


def log_reader(run_id, field):
    return {
        "tool": "code.read",
        "arguments": {"run_id": run_id, "text": {"field": field, "offset_bytes": 0}},
    }


def _rebuild_feedback(view, details, base):
    def detail(field):
        details[field] = evidence_read(base + "/" + field)

    if comparison := view.get("comparison"):
        # Digests and dependency inventories are addresses, not numerical comparisons.
        for field in list(view):
            if field.endswith("_changes") and view.get(field):
                detail(field)
                view[field] = list(view[field])[:12]
        if any(isinstance(v, list) and len(v) > 12 for v in comparison.values()):
            detail("comparison")
            view["comparison"] = {
                k: {"count": len(v), "first": v[:12]} if isinstance(v, list) and len(v) > 12 else v
                for k, v in comparison.items()
            }
    if not (facts := view.get("rebuild")):
        return
    detail("rebuild")
    run = view["run_id"]
    scope = dict(facts)
    products = scope.pop("outputs")
    scope["output_count"] = len(products)
    scope["output_names"] = list(products)[:12]
    scope["indexed_results"] = [
        {"tool": "code.artifact", "arguments": {"run_id": run, "name": file}}
        for file in facts["indexed_results"][:6]
    ]
    if len(facts["case_seeds"]) > 12:
        scope["case_seeds"] = {"recorded": len(facts["case_seeds"])}
    if len(facts["recovery_inputs"]) > 12:
        scope["recovery_inputs"] = {"count": len(facts["recovery_inputs"])}
    view["rebuild"] = scope
    view["evidence_scope"] = (
        "The host records what was available and passed, including supplied seeds. "
        "Actual members, weights and seed use are unknown without output-level evidence. "
        "Read named results or the relevant detail table."
    )
    if project := view["invocation"].get("project"):
        view["project_read"] = project_reader(project["project_id"], project["revision"])
        view["cwd"] = project["cwd"]
        if sum(map(len, project["argv"])) <= 400:
            view["argv"] = project["argv"]
        else:
            details["argv"] = evidence_read(base + "/invocation/project/argv")
    for field in ("science_choices", "workspace_snapshot"):
        if view.pop(field, None):
            detail(field)


def code_run_feedback(result, name, data, value, *, code_writes=CODE_WRITES):
    # Execution is a receipt, not another copy of the files supplied to code.
    # Preserve errors immediately; stdout can contain entire printed datasets.
    view = dict(value)
    tables = [
        item["name"] for item in value.get("artifacts", [])
        if str(item.get("name", "")).lower().endswith((".csv", ".tsv", ".xlsx"))
    ]
    csv_files = [name for name in tables if name.lower().endswith(".csv")]
    details = {}
    if command := value.get("project"):
        view["project_read"] = project_reader(command["project_id"], command["revision"])
        if (command.get("paths") or command.get("software")
                or sum(map(len, command.get("argv", ()))) > 400):
            view["project"] = {
                k: command[k] for k in ("project_id", "revision", "cwd") if k in command
            }
            details["project"] = evidence_read(result["result_ref"] + "#/data/value/project")
        members = view.pop("project_members", None)
        if members is not None:
            view["project_file_count"] = sum(digest is not None for digest in members.values())
            details["project_members"] = evidence_read(
                result["result_ref"] + "#/data/value/project_members"
            )
    else:
        view.pop("project", None)
    logs = (value.get("environment") or {}).get("log_files") or {}
    if environment := view.get("environment"):
        identity = {"executable", "runtime_sha256", "invocation_sha256", "software_sha256"}
        if identity.intersection(environment):
            view["environment"] = {k: v for k, v in environment.items() if k not in identity}
            details["environment"] = evidence_read(
                result["result_ref"] + "#/data/value/environment"
            )
        if software := environment.get("software"):
            brief = dict(software)
            brief["packages"] = [
                {k: p[k] for k in ("language", "name", "version", "source")}
                for p in software["packages"]
            ]
            if software.get("failure") and value.get("error"):
                brief["failure"] = {"stage": software["failure"]["stage"]}
            view["environment"] = {**view["environment"], "software": brief}
    base = result["result_ref"] + "#/data/value"
    if name == "code.read":
        _rebuild_feedback(view, details, base)
    if name == "code.read" and value.get("runtime"):
        # Supply the installation and mismatch record first. A real inventory can
        # contain hundreds of unrelated packages and the entire project manifest.
        for key in ("software", "runtime", "invocation"):
            if key in view:
                view.pop(key)
                details[key] = evidence_read(result["result_ref"] + "#/data/value/" + key)
        if value.get("software"):
            view["software_scope"] = (
                "Requested packages and first differences only. Read software for all findings, "
                "runtime for both complete inventories and invocation for exact inputs."
            )
    for field in ("timing", "cases"):
        if view.pop(field, None):
            details[field] = evidence_read(result["result_ref"] + "#/data/value/" + field)
    if not view.get("case_keys"):
        view.pop("case_keys", None)
    if (view.get("progress") or {}).get("preview"):
        view["preview_scope"] = (
            "Interim text explicitly shared by the running program. Check final products "
            "before treating it as a completed result."
        )
    if files := view.pop("recovery_files", None):
        limit = (value.get("environment") or {}).get("file_limit_bytes")
        checkpoint = value.get("recovery_state") == "checkpoint"
        if checkpoint:
            guidance = (
                "The program stopped. Inspect its saved state before explicitly resuming "
                "in a new execution. Verify the frozen inputs, settings and completed steps. "
                "A checkpoint is not a result or a request to repeat the calculation."
            )
        else:
            guidance = (
                "Inspect saved files before repeating work. Mount explicitly in code.execute "
                "and validate completeness, dimensions, settings and diagnostics. "
                "These files are not research results."
            ) if "code.execute" in code_writes else "Unverified files from a failed run."
        view["recovery"] = {
            "state": "checkpoint" if checkpoint else "unverified_failed_output",
            "use": guidance,
            "files": [
                {
                    "bytes": item["size"],
                    **(
                        {"warning": "At the per-file limit. May be truncated. Check before use."}
                        if limit and item["size"] >= limit else {}
                    ),
                    "mount": {
                        "name": f"check_{index}",
                        "kind": "recovery_file",
                        "run_id": value["id"],
                        "filename": item["name"],
                    },
                }
                for index, item in enumerate(files, 1)
            ],
        }
    if outcomes := view.get("case_results"):
        remaining = [item["key"] for item in outcomes if item["status"] != "succeeded"]
        if (
            "code.execute" in code_writes and remaining
            and value.get("environment", {}).get("runtime_sha256")
        ):
            view["repeat_incomplete_cases"] = {
                "tool": "code.execute",
                "arguments": {
                    "title": value.get("title") or "Repeat incomplete cases",
                    "repeat_run_id": value["id"], "case_keys": remaining,
                },
            }
    else:
        view.pop("case_results", None)
    deferred_fields = (
        ("inputs", "input_manifest", "stdout", "code", "resolved_operation_basis")
        if name == "code.execute"
        or value.get("status") == "succeeded"
        or value.get("workspace_snapshot")
        or value.get("project")
        else ("inputs", "input_manifest", "stdout", "resolved_operation_basis")
    )
    if assessment := view.pop("assessment", None):
        view["assessment_summary"] = {
            key: assessment[key]
            for key in ("target", "kind", "unit", "strategy", "origin", "designs")
        }
        view["assessment_summary"]["nominated"] = len(assessment["auxiliaries"])
        details["assessment"] = evidence_read(result["result_ref"] + "#/data/value/assessment")
    for field in deferred_fields:
        if field not in view:
            continue
        original = view.pop(field)
        if field == "stdout" and field in logs:
            # The overview stores only a labelled tail. Its length is not the log length.
            continue
        if not original:
            view[field] = original
            continue
        details[field] = {
            "tool": "evidence.result",
            "arguments": {"result_ref": result["result_ref"] + "#/data/value/" + field},
        }
        if field == "stdout":
            characters, lines = len(original), len(original.splitlines())
            # Newlines in a formatted table or JSON do not change the requested scope.
            inline = (result.get("input") or {}).get(
                "return_stdout"
            ) and characters <= INLINE_CODE_CHARACTERS
            details[field].update(characters=characters, lines=lines, inline=bool(inline))
            if inline:
                view[field] = original
        elif field == "inputs":
            view["input_names"] = list(original)
        elif field == "input_manifest" and "input_names" not in view:
            view["input_names"] = [item["name"] for item in original]
    if name == "code.execute" and (result.get("input") or {}).get("code"):
        details["code"] = evidence_read(result["result_ref"] + "#/input/code")
    if run_id := value.get("id"):
        if snapshot := value.get("workspace_snapshot"):
            files = [
                {"name": file, "revision": revision} for file, revision in snapshot["files"].items()
            ]
            view["workspace_snapshot"] = {"entry": snapshot["entry"], "files": files}
            view["workspace_source_reads"] = [
                {
                    "tool": "code.workspace",
                    "arguments": {"action": "read", **file},
                }
                for file in files
            ]
            if value.get("status") in {"failed", "timed_out"}:
                view["failure"] = workspace_failure(value, snapshot, code_writes)
        if not value.get("project") and (not snapshot or name == "code.read"):
            view.update(workspace_import(run_id, code_writes))
    # A solver can emit a long diagnostic stream even after a successful retry.
    # Keep the initial diagnostic and the final state visible across all entry paths.
    stderr = value.get("stderr") or ""
    if len(stderr) > _INLINE_STDERR_CHARACTERS and "stderr" not in logs:
        head = _INLINE_STDERR_CHARACTERS // 4
        tail = _INLINE_STDERR_CHARACTERS - head
        details["stderr"] = {
            **evidence_read(result["result_ref"] + "#/data/value/stderr"),
            "characters": len(stderr),
            "inline_head_characters": head,
            "inline_tail_characters": tail,
        }
        if run_id:
            details["stderr"]["first_page"] = log_reader(run_id, "stderr")
        view["stderr"] = (
            stderr[:head] + "\n[... middle omitted. See detail_reads.stderr ...]\n" + stderr[-tail:]
        )
    if (preview := _diagnostic_preview(view.get("stderr"))) != view.get("stderr"):
        view["stderr"] = preview
        details.setdefault("stderr", evidence_read(result["result_ref"] + "#/data/value/stderr"))
    for field in ("stdout", "stderr"):
        if field in logs and value.get("id"):
            details[field] = {
                **log_reader(value["id"], field),
                "bytes": logs[field]["bytes"],
                "overview": "tail_only",
                "inline": False,
            }
    if value.get("id") and value.get("status") in {"failed", "stopped", "timed_out"}:
        view["execution_evidence"] = {
            "scope": "Cite these for execution and diagnostics only. A failure gives no estimate.",
            "refs": {
                field: base + "/" + field for field in ("status", "error", "exit_code", "stderr")
                if value.get(field) not in (None, "")
            },
        }
    if value.get("id") and name == "code.read":
        if (value.get("environment") or {}).get("runtime_sha256"):
            view["environment_read"] = {
                "tool": "code.read", "arguments": {"run_id": value["id"], "environment": True},
            }
            if previous := value.get("inherit_inputs_from_run_id"):
                view["compare_read"] = {
                    "tool": "code.read",
                    "arguments": {"run_id": value["id"], "compare_run_id": previous},
                }
        view["other_saved_runs"] = {"tool": "code.list", "arguments": {"view": "runs"}}
        view["text_reads"] = {
            field: {
                "tool": "code.read",
                "arguments": {"run_id": value["id"], "text": {"field": field}},
            }
            for field in ("code", "stdout", "stderr")
        }
    if value.get("files"):
        if name == "code.read":
            view["files_ref"] = base + "/files"
        view["files"] = [
            _input_file(item, f"{base}/files/{i}", include_source=name == "code.read")
            for i, item in enumerate(value["files"])
        ]
    if value.get("status") == "succeeded" and value.get("artifacts"):
        view["artifacts"] = [
            _artifact_feedback(item, f"{base}/artifacts/{i}")
            for i, item in enumerate(value["artifacts"])
        ]
    if value.get("saved_tables"):
        view["saved_tables"] = [
            _saved_table(table, f"{base}/saved_tables/{index}")
            for index, table in enumerate(value["saved_tables"])
        ]
    if "resolved_files" in view:
        view["resolved_files"] = [
            {
                **{
                    k: v
                    for k, v in item.items()
                    if k not in _FILE_DETAILS and (k != "preview" or v is not None)
                },
                **(
                    {"source_table": source_table_summary(item["provenance"])}
                    if item.get("kind") == "source_table"
                    else {}
                ),
                **(
                    {
                        "preview_read": {
                            "tool": "code.read",
                            "arguments": {"run_id": value["id"], "input_file": item["name"]},
                        },
                        **({"preview": run_file_preview(item["preview"])}
                           if item.get("preview") is not None else {}),
                        "mount_again": frozen_mount(value["id"], item["name"]),
                    }
                    if value.get("id") and item.get("name") and item.get("sha256")
                    else {}
                ),
                **({key: item["provenance"][key]
                    for key in ("sample_ref", "weighting", "sample_reading")
                    if key in item["provenance"]}
                   if item.get("kind") == "common_sample" else {}),
                **({"scenario_read": {"tool": "exploration.pairing", "arguments": {
                    "scenario_ref": item["provenance"]["scenario_ref"], "view": "overview"
                }}} if item.get("kind") == "pairing_scenario" else {}),
                **({"assignment_read": matching_input_read(
                    value["id"], item["name"], item.get("provenance") or {}
                )} if value.get("id") and item.get("kind") == "matching" else {}),
                **({"original": upload_location(item["provenance"]["upload"])}
                   if (item.get("provenance") or {}).get("upload") else {}),
                **({"project_read": project_reader(
                    source["project_id"], source["revision"], path=source["path"],
                )} if (source := (item.get("provenance") or {}).get("project_file")) else {}),
                "file_read": evidence_read(base + f"/resolved_files/{i}"),
                "detail_refs": {
                    field: f"{base}/resolved_files/{i}/{field}"
                    for field in _FILE_DETAILS if field in item
                },
            }
            for i, item in enumerate(value["resolved_files"])
        ]
    if name == "code.execute" and value.get("status") == "succeeded":
        if result.get("status") == "ok":
            _share_source_shapes(view.get("resolved_files", ()))
        # The receipt is used to interpret a calculation. The run reader retains
        # dispatch metadata and the full manifest even after a branch resumes.
        for key in (
            "operation_id", "research_id", "created_at", "queued_at", "started_at",
            "finished_at", "interrupted_at", "timeout_seconds", "execution_origin",
        ):
            view.pop(key, None)
        for key in (
            "operation_basis", "workspace_snapshot", "inherit_inputs_from_run_id",
            "repeat_run_id", "dependency_ids", "input_manifest", "error",
        ):
            if not view.get(key):
                view.pop(key, None)
        if not view.get("auto_background"):
            view.pop("auto_background", None)
    return {
        **{key: item for key, item in result.items() if key != "input"},
        "data": {**data, "value": view},
        "projection": "code_execution_receipt",
        **(
            {"run_read": {"tool": "code.read", "arguments": {"run_id": value["id"]}}}
            if value.get("id") and "status" in value
            else {}
        ),
        **(
            {
                "artifact_reads": [
                    {
                        "tool": "code.artifact",
                        "arguments": {"run_id": value["id"], "name": item["name"]},
                    }
                    for item in value["artifacts"]
                ]
            }
            if value.get("id") and value.get("artifacts")
            else {}
        ),
        **(
            {
                "table_mounts": [artifact_mount(value["id"], filename) for filename in tables],
            }
            if value.get("id") and view.get("status") == "succeeded" and tables
            else {}
        ),
        **(
            {"chart_source": _chart_source(value, csv_files)}
            if value.get("id") and view.get("status") == "succeeded" and csv_files
            else {}
        ),
        **(
            {"input_read": evidence_read(result["result_ref"] + "#/input")}
            if "input" in result
            else {}
        ),
        "detail_reads": details,
        "reading_note": (
            "detail_reads open originals. input_refs reuse saved data. "
            + ("For tail_only logs follow next_read for further pages. " if logs else "")
            + "Science choices are declarations."
            + (" Project files are available inputs. Actual use is unverified."
               if value.get("project_members") else "")
            + (" " + _FILE_READ_NOTE if view.get("resolved_files") else "")
        ),
    }


def selected_output(receipt):
    """Only at the model boundary. The stored request remains the exact ordered selection."""
    if (receipt.get("tool") != "workspace.reference" or receipt.get("status") != "ok"
            or not receipt.get("result_ref")):
        return receipt
    data = receipt.get("data") or {}
    value = data.get("value") if isinstance(data, dict) else None
    if (
        not isinstance(value, dict) or value.get("kind") not in {"code", "upload"}
        or not value.get("request")
    ):
        return receipt
    request = value["request"]
    base = receipt["result_ref"] + "#/data/value"
    ref = base + "/request"
    changes = {}
    if (table := value.get("selection")) and not compact_table(table["rows"]):
        changes["selection"] = selection_directory(table, base + "/selection")

    view = selection_bindings({**value, **changes}, request, ref)
    if view == value:
        return receipt
    view.pop("request")
    view["request_read"] = evidence_read(ref)
    return {**{k: v for k, v in receipt.items() if k != "input"}, "data": {**data, "value": view}}


def selection_bindings(value, request, ref):
    """Project the same saved selection for either a screen reading or an attachment."""
    def linked(controls, mount, key, selector, column=None):
        if column and member.get("upload"):
            controls.update(_upload_access(member["upload"], member[column], selector))
            return
        # The same selector works as a reader argument and a CSV mount. Preserve
        # the computed local name, which already distinguishes the two sets.
        location = {"selection_ref": selector}
        read = controls["read"]
        controls["read"] = {**read, "arguments": {**read["arguments"], "row_indices": location}}
        mount[key] = {**mount[key], "row_indices": location}

    if request.get("kind") == "upload" and large_table_position(request):
        return {
            **value,
            "records": len(request["row_indices"]),
            "read": {
                "tool": "workspace.read",
                "arguments": {"part": "evidence", "target": {"selection_ref": ref}},
            },
            **_upload_positions(ref + "/row_indices"),
        }
    member = request.get("member_focus")
    view = dict(value)
    chart_key = "selected_marks" if "selected_marks" in value else "visual_selection"
    if (
        request.get("row_indices")
        and not compact_table(request["row_indices"])
        and "selected_file" in view
    ):
        linked(view, view, "selected_file", ref + "/row_indices")
    elif member and (view.get(chart_key) or {}).get(
        "focus"
    ):
        chart = dict(view[chart_key])
        focus = dict(chart["focus"])
        if member.get("row_indices") and not compact_table(member["row_indices"]):
            linked(focus, chart, "member_input", ref + "/member_focus/row_indices", "row_indices")
        if member.get("reference_rows") and not compact_table(member["reference_rows"]):
            denominator = dict(focus["denominator"])
            linked(denominator, denominator, "member_input",
                   ref + "/member_focus/reference_rows", "reference_rows")
            focus["denominator"] = denominator
        view[chart_key] = {**chart, "focus": focus}
    return view


def _upload_positions(pointer):
    name = "denominator_positions" if pointer.endswith("/reference_rows") else "positions"
    return {
        "positions_read": evidence_read(pointer),
        "positions_for_code": {"name": name, "reference": pointer},
    }


def _upload_access(upload, rows, pointer=None):
    """An upload mount always contains the whole original, never just these positions."""
    if not rows:
        return {}
    source = ChartUpload.model_validate(upload)
    access = {"complete_file": upload_mount({"id": source.file_id, "filename": source.filename})}
    if compact_table(rows):
        access["read"] = original_reader(source.target(rows).model_dump(exclude_none=True))
    elif pointer:
        access.update(_upload_positions(pointer))
    return access


def _member_controls(member_focus, marks):
    """The same two inputs for a screen selection, a saved citation or its later trace."""
    reading = {}
    indices = member_focus["row_indices"]
    if upload := member_focus.get("upload"):
        focus = {
            "role": member_focus["role"], "records": len(indices), "upload": upload,
            "mark_order": marks, **_upload_access(upload, indices),
        }
        if comparison := member_focus.get("reference_rows"):
            focus["denominator"] = {
                "records": len(comparison), **_upload_access(upload, comparison),
            }
        return {"focus": focus}
    table = member_focus["artifact_name"]
    run = member_focus["run_id"]
    reading["focus"] = {
        "role": member_focus["role"],
        "records": len(indices),
        "run_id": run,
        "artifact_name": table,
        "mark_order": marks,
    }
    if comparison := member_focus.get("reference_rows"):
        reading["focus"]["denominator"] = {
            "records": len(comparison),
            "member_input": artifact_mount(run, table, comparison),
            "read": {
                "tool": "code.artifact",
                "arguments": {
                    "name": table,
                    "run_id": run,
                    "row_indices": comparison,
                },
            },
        }
    if indices:
        reading["focus"]["read"] = {
            "tool": "code.artifact",
            "arguments": {
                "name": table,
                "run_id": run,
                "row_indices": indices,
            },
        }
        reading["member_input"] = artifact_mount(run, table, indices)
    return reading


def trace_selection(receipt, *, code_writes=CODE_WRITES):
    """Keep large row lists in the original trace. Readers and scripts share its positions."""
    trace = receipt["data"]["evidence"]
    target = trace["target"]
    if target["kind"] not in {"code", "upload"} or not (
        target.get("row_indices") or target.get("selection_ids")
    ):
        return receipt
    base = receipt["result_ref"] + "#/data/evidence"
    original = dict(trace["original"])
    focus = target.get("member_focus")
    if target["kind"] == "upload":
        table = original.get("table")
        if not table or compact_table(table["rows"]):
            return receipt
        original["table"] = selected_records(table, base + "/original/table", upload=True)
        original.update(_upload_positions(base + "/target/row_indices"))
    elif focus:
        original["selected_marks"] = _member_controls(focus, target["selection_ids"])
    elif target.get("row_indices"):
        original.update(
            artifact_access(
                target["id"], target["artifact_name"], target["row_indices"],
                code_writes=code_writes, project=original.get("project"),
            )
        )
        if (table := original.get("table")) and not compact_table(table["rows"]):
            original["table"] = selection_directory(table, base + "/original/table")

    def project(item, path, *, source=False):
        location = item.get("target") or {}
        if (
            source
            and target.get("selection_ids")
            and not focus
            and location.get("kind") == "code"
            and location.get("row_indices")
        ):
            # An unfiltered mark can have separate numerator and denominator
            # bindings. Neither is a substitute for the other or the whole CSV.
            access = artifact_access(
                location["id"], location["artifact_name"], location["row_indices"]
            )
            controls = selection_bindings(access, location, path + "/target")
            item = {**item, "read": controls["read"], "selected_file": controls["selected_file"]}
        if not (position := large_table_position(location)):
            return item
        return {
            **{k: v for k, v in item.items() if k != "target"},
            "position": position,
            "target_read": evidence_read(path + "/target"),
        }

    view = project(
        {
            **trace,
            "original": original if target["kind"] == "upload" else
                selection_bindings(original, target, base + "/target"),
            **{
                key: [
                    project(link, f"{base}/{key}/{i}", source=key == "inputs")
                    for i, link in enumerate(trace[key])
                ]
                for key in ("inputs", "uses")
                if key in trace
            },
        },
        base,
    )
    return {
        **{k: v for k, v in receipt.items() if k != "input"},
        "data": {**receipt["data"], "evidence": view},
    }


def _record_input(link, pointer):
    """Calculation inputs are independent of declarations about sample membership."""
    rows = link["row_indices"]
    if upload := link.get("upload"):
        return {
            "upload": upload, "source_rows_column": link["source_rows_column"],
            "records": len(rows), **_upload_access(upload, rows, pointer),
        }
    summary = {
        "run_id": link["run_id"], "artifact_name": link["artifact_name"],
        "source_rows_column": link["source_rows_column"], "records": len(rows),
    }
    if rows and pointer:
        access = artifact_access(link["run_id"], link["artifact_name"], rows)
        selector = {"selection_ref": pointer}
        read = access["read"]
        summary["read"] = {
            **read, "arguments": {**read["arguments"], "row_indices": selector},
        }
        summary["selected_file"] = {**access["selected_file"], "row_indices": selector}
    return summary


def chart_selection_reading(
    selection, root=None, *, run_id=None, artifact_name=None, member_focus=None, record_root=None
):
    """The same plotted values for a selected screen object and its saved citation."""
    def fields(value, *keys):
        return {key: value[key] for key in keys if key in value}

    if not selection:
        return selection
    items = []
    for i, item in enumerate(selection["items"]):
        sources = []
        encoding = selection.get("encoding") or {}
        # Multiple outcome groups can cite overlapping rows of the same member table.
        member_records = {}
        for j, source in enumerate(item["sources"]):
            pointer = f"{root}/items/{i}/sources/{j}"
            table = source["selection"]
            ref = source["reference"]
            columns = table["columns"]
            out = {
                **fields(ref, "run_id", "artifact_name", "upload"),
                "records": len(table["rows"]),
                "columns": columns,
                **({"records_read": evidence_read(pointer + "/selection")} if root else {}),
            }
            on_chart = not ref.get("upload") and all(
                ref.get(k) == (encoding.get("source") or {}).get(k)
                for k in ("run_id", "artifact_name")
            )
            if on_chart:
                axes = list(dict.fromkeys(
                    field for field in (
                        *(encoding.get(k) for k in ("x", "y", "group", "lower", "upper")),
                        *((encoding.get("measure") or {}).get(k) for k in
                          ("fit_count_column", "average_count_column")),
                        *encoding.get("numerator_columns", []),
                        *encoding.get("denominator_columns", []),
                    ) if field in columns
                ))
                if axes:
                    positions = [columns.index(k) for k in axes]
                    out.update(columns=axes, plotted_values=[
                        [row[k] for k in positions] for row in table["rows"]
                    ])
            out.update(
                fields(
                    source,
                    "sha256",
                    "member_unit",
                    "glottocode_column",
                    "language_key_column",
                    "society_key_column",
                )
            )
            if source.get("sample_members"):
                # Count only declared, nonblank identifiers. A Glottocode may be
                # shared by multiple originals, or be absent on a valid record.
                identifiers = {}
                for field, count in (
                    ("glottocode_column", "distinct_glottocodes"),
                    ("language_key_column", "distinct_language_keys"),
                    ("society_key_column", "distinct_society_keys"),
                ):
                    if column := source.get(field):
                        index = columns.index(column)
                        values = {
                            row[index].strip() if field == "glottocode_column" else row[index]
                            for row in table["rows"] if index < len(row) and row[index].strip()
                        }
                        identifiers[count] = values
                        out[count] = len(values)
                out.update(
                    sample_members=True,
                    **fields(source, "member_group", "member_role"),
                    **({"exact_reference": evidence_read(pointer + "/reference")} if root else {}),
                )
                if source.get("member_role") == "excluded":
                    sources.append(out)
                    continue
                key = (
                    ChartUpload.model_validate(ref["upload"]) if ref.get("upload")
                    else (ref["run_id"], ref["artifact_name"]),
                    source.get("member_unit"),
                    source.get("glottocode_column"),
                    source.get("language_key_column"),
                    source.get("society_key_column"),
                )
                indices, table_ids = member_records.setdefault(key, (set(), {}))
                indices.update(table["row_indices"])
                for count, values in identifiers.items():
                    table_ids.setdefault(count, set()).update(values)
            sources.append(out)
        member_tables = [
            {
                **table_fields(original, serialized=True),
                "records": len(indices),
                **{count: len(values) for count, values in table_ids.items()},
                **({"glottocode_column": column} if column else {}),
                **({"member_unit": unit} if unit else {}),
                **({"language_key_column": key_column} if key_column else {}),
                **({"society_key_column": society} if society else {}),
            }
            for (original, unit, column, key_column, society), (
                indices,
                table_ids,
            ) in member_records.items()
        ]
        members = [
            {
                "visualization_id": group["visualization_id"],
                "objects": len(group["keys"]),
                **(
                    {"members_read": evidence_read(f"{root}/items/{i}/members/{j}")} if root else {}
                ),
            }
            for j, group in enumerate(item.get("members", []))
        ]
        projected = {k: v for k, v in item.items() if k != "linked_rows"}
        if item.get("linked_rows") is not None:
            base = record_root or root
            projected["record_inputs"] = [
                _record_input(link, base and f"{base}/items/{i}/linked_rows/{j}/row_indices")
                for j, link in enumerate(item["linked_rows"])
            ]
        items.append(
            {
                **projected,
                "members": members,
                "sources": sources,
                **(
                    {"member_tables": member_tables}
                    if member_tables
                    else {
                        "member_evidence": (
                            "No included sample rows declared. Plot or source rows alone "
                            "do not identify participants."
                        )
                    }
                ),
            }
        )
    reading = {**selection, "items": items}
    if any(item.get("record_inputs") for item in items):
        reading["record_inputs_note"] = (
            "These rows supplied the calculation for each mark. "
            "Check sample_members and member_role separately for participation. "
            "Zero records means empty."
        )
    bound = [item["id"] for item in items if item.get("member_tables")]
    if member_focus is not None:
        reading.update(_member_controls(member_focus, [item["id"] for item in items]))
    elif run_id and artifact_name and bound:
        reading["member_input"] = {
            "kind": "chart_members", "name": "members.json", "run_id": run_id,
            "artifact_name": artifact_name, "selection_ids": bound,
        }
        if len(bound) != len(items):
            reading["marks_without_declared_members"] = [
                item["id"] for item in items if not item.get("member_tables")
            ]
    return reading
