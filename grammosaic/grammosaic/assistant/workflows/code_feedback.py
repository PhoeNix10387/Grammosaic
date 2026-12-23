"""Open-code inputs, artifacts and execution outcomes."""

import re
import sys
from pathlib import Path

import research_methods

from grammosaic.assistant.tools.types import INLINE_CODE_CHARACTERS
from grammosaic.research.cited_objects import original_reader
from grammosaic.research.code_inputs import (
    artifact_mount,
    frozen_mount,
    matching_input_read,
    upload_location,
)
from grammosaic.research.delivery import TABLE_MEDIA_TYPES, visible_output_name

from .analysis_evidence import evidence_read
from .object_facts import compact_table, workspace_import
from .tabular_feedback import embedded_arrays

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
    r'^[ \t]*File "(?:/work/)?scripts/(?P<python>[^"/\n]+)", line (?P<py_line>[1-9][0-9]{0,8})\b'
    r'|^[ \t]*(?:Error[^\n]*?:[ \t]+)?(?:/work/)?scripts/(?P<r>[^:/\n]+):(?P<r_line>[1-9][0-9]{0,8}):',
    re.MULTILINE,
)


def _diagnostic_preview(text):
    """Make system traceback frames portable. Keep script paths and output data intact."""
    if not text:
        return text
    for root, label in _INSTALLED_ROOTS:
        if root in text:
            text = text.replace('File "' + root, 'File "' + label)
    return text


def workspace_failure(value, snapshot):
    stderr = value.get("stderr") or ""
    last_line = stderr.rstrip().rpartition("\n")[-1].strip()
    sites = {}
    entry_lines = (value.get("code") or "").splitlines()
    for match in _WORKSPACE_LOCATION.finditer(stderr):
        name = match["python"] or match["r"]
        name = next((key for key in snapshot["files"] if key.rsplit("/", 1)[-1] == name), name)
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
                    for i, source in enumerate(entry_lines[start_line - 1:start_line + 6], start_line)
                ]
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
        retry_note = " In the retry snapshot, replace each edited file's revision with its edit receipt."
    else:
        retry["workspace_entry"] = snapshot["entry"]
        retry_note = ""
    return {
        "message": value.get("error") or last_line[:1000]
        or f"Execution ended with status {value['status']} (exit code {value.get('exit_code')}).",
        "entry": snapshot["entry"],
        "locations": list(sites.values())[-8:],
        **({"retry": {
            "tool": "code.execute",
            "arguments": {**retry, "inherit_inputs_from_run_id": value["id"]},
        }} if can_inherit else {"input_block": (
            "This run did not freeze all its declared files. Resolve the missing bindings and "
            "supply the required inputs explicitly before retrying."
        )}),
        "instruction": (
            "Read the pinned source at the reported locations before editing. When the task permits "
            "editing, use code.edit(name, base_revision, edits=[{old_text, new_text}]) for targeted "
            "replacements. If the edit reports a revision conflict, read the current source without a revision argument "
            "and reassess the repair. If no line was reported, inspect stderr and the pinned entry. "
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
    if not isinstance(table.get("rows"), list):
        return table
    rows = [list(row) for row in table["rows"]]
    ref = location + "/rows"
    for i, j, count in embedded_arrays(rows):
        rows[i][j] = {
            "json_array_items": count,
            "original_read": evidence_read(f"{ref}/{i}/{j}"),
        }
    return {**table, "rows": rows, "rows_ref": ref, "attach_ref": location}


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


def code_run_feedback(result, name, data, value):
    # Execution is a receipt, not another copy of the files supplied to code.
    # Preserve errors immediately; stdout can contain entire printed datasets.
    view = dict(value)
    tables = [
        item["name"] for item in value.get("artifacts", [])
        if str(item.get("name", "")).lower().endswith((".csv", ".tsv", ".xlsx"))
    ]
    csv_files = [name for name in tables if name.lower().endswith(".csv")]
    details = {}
    if environment := view.get("environment"):
        identity = {"executable", "runtime_sha256", "invocation_sha256"}
        if identity.intersection(environment):
            view["environment"] = {k: v for k, v in environment.items() if k not in identity}
            details["environment"] = evidence_read(
                result["result_ref"] + "#/data/value/environment"
            )
    for field in ("timing", "cases"):
        if view.pop(field, None):
            details[field] = evidence_read(result["result_ref"] + "#/data/value/" + field)
    if not view.get("case_keys"):
        view.pop("case_keys", None)
    if files := view.pop("recovery_files", None):
        limit = (value.get("environment") or {}).get("file_limit_bytes")
        view["recovery"] = {
            "state": "unverified_failed_output",
            "use": (
                "Inspect saved files before repeating work. Mount explicitly in code.execute "
                "and validate completeness, dimensions, settings and diagnostics. "
                "These files are not research results."
            ),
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
        if remaining and value.get("environment", {}).get("runtime_sha256"):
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
        if name == "code.execute" or value.get("status") == "succeeded" or value.get("workspace_snapshot")
        else ("inputs", "input_manifest", "stdout", "resolved_operation_basis")
    )
    if assessment := view.pop("assessment", None):
        view["assessment_summary"] = {
            key: assessment[key] for key in ("target", "kind", "unit", "strategy", "origin", "designs")
        }
        view["assessment_summary"]["nominated"] = len(assessment["auxiliaries"])
        details["assessment"] = evidence_read(result["result_ref"] + "#/data/value/assessment")
    for field in deferred_fields:
        if field not in view:
            continue
        original = view.pop(field)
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
                view["failure"] = workspace_failure(value, snapshot)
                if len(stderr := value.get("stderr") or "") > _INLINE_STDERR_CHARACTERS:
                    details["stderr"] = {
                        **evidence_read(result["result_ref"] + "#/data/value/stderr"),
                        "characters": len(stderr),
                        "inline_tail_characters": _INLINE_STDERR_CHARACTERS,
                    }
                    view["stderr"] = stderr[-_INLINE_STDERR_CHARACTERS:]
        if not snapshot or name == "code.read":
            view["workspace_import"] = workspace_import(run_id)
    if (preview := _diagnostic_preview(view.get("stderr"))) != view.get("stderr"):
        view["stderr"] = preview
        details.setdefault("stderr", evidence_read(result["result_ref"] + "#/data/value/stderr"))
    base = result["result_ref"] + "#/data/value"
    if value.get("id") and name == "code.read":
        if (value.get("environment") or {}).get("runtime_sha256"):
            view["environment_read"] = {
                "tool": "code.read", "arguments": {"run_id": value["id"], "environment": True},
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
                    {
                        "source_table": {
                            key: item["provenance"][key]
                            for key in ("source", "table", "tables", "columns")
                            if key in item["provenance"]
                        }
                    }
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
                    for key in ("sample_ref", "weighting", "sample_reading") if key in item["provenance"]}
                   if item.get("kind") == "common_sample" else {}),
                **({"scenario_read": {"tool": "exploration.pairing", "arguments": {
                    "scenario_ref": item["provenance"]["scenario_ref"], "view": "overview"
                }}} if item.get("kind") == "pairing_scenario" else {}),
                **({"assignment_read": matching_input_read(
                    value["id"], item["name"], item.get("provenance") or {}
                )} if value.get("id") and item.get("kind") == "matching" else {}),
                **({"original": upload_location(item["provenance"]["upload"])}
                   if (item.get("provenance") or {}).get("upload") else {}),
                "file_read": evidence_read(base + f"/resolved_files/{i}"),
                "detail_refs": {
                    field: f"{base}/resolved_files/{i}/{field}" for field in _FILE_DETAILS if field in item
                },
            }
            for i, item in enumerate(value["resolved_files"])
        ]
    if name == "code.execute" and value.get("status") == "succeeded":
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
            {"chart_source": {"tool": "chart.save", "run_id": value["id"], "csv_files": csv_files}}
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
            "Science choices are declarations."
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
    if not isinstance(value, dict) or value.get("kind") != "code" or not value.get("request"):
        return receipt
    request = value["request"]
    base = receipt["result_ref"] + "#/data/value"
    ref = base + "/request"
    changes = {}
    if (table := value.get("selection")) and not compact_table(table["rows"]):
        changes["selection"] = {
            "records": len(table["rows"]), "columns": table["columns"],
            "original_read": evidence_read(base + "/selection"),
        }

    view = selection_bindings({**value, **changes}, request, ref)
    if view == value:
        return receipt
    view.pop("request")
    view["request_read"] = evidence_read(ref)
    return {**{k: v for k, v in receipt.items() if k != "input"}, "data": {**data, "value": view}}


def selection_bindings(value, request, ref):
    """Project the same saved selection for either a screen reading or an attachment."""
    def linked(controls, mount, key, selector):
        # The same selector works as a reader argument and a CSV mount. Preserve
        # the computed local name, which already distinguishes the two sets.
        location = {"selection_ref": selector}
        read = controls["read"]
        controls["read"] = {**read, "arguments": {**read["arguments"], "row_indices": location}}
        mount[key] = {**mount[key], "row_indices": location}

    view = dict(value)
    chart_key = "selected_marks" if "selected_marks" in value else "visual_selection"
    if (
        request.get("row_indices")
        and not compact_table(request["row_indices"])
        and "selected_file" in view
    ):
        linked(view, view, "selected_file", ref + "/row_indices")
    elif (member := request.get("member_focus")) and (view.get(chart_key) or {}).get(
        "focus"
    ):
        chart = dict(view[chart_key])
        focus = dict(chart["focus"])
        if member.get("row_indices") and not compact_table(member["row_indices"]):
            linked(focus, chart, "member_input", ref + "/member_focus/row_indices")
        if member.get("reference_rows") and not compact_table(member["reference_rows"]):
            denominator = dict(focus["denominator"])
            linked(denominator, denominator, "member_input", ref + "/member_focus/reference_rows")
            focus["denominator"] = denominator
        view[chart_key] = {**chart, "focus": focus}
    return view


def chart_selection_reading(
    selection, root=None, *, run_id=None, artifact_name=None, member_focus=None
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
                **fields(ref, "run_id", "artifact_name"),
                "records": len(table["rows"]),
                "columns": columns,
                **({"records_read": evidence_read(pointer + "/selection")} if root else {}),
            }
            on_chart = all(
                ref.get(k) == (encoding.get("source") or {}).get(k)
                for k in ("run_id", "artifact_name")
            )
            if on_chart:
                axes = list(dict.fromkeys(
                    field for field in (
                        *(encoding.get(k) for k in ("x", "y", "group", "lower", "upper")),
                        *((encoding.get("measure") or {}).get(k) for k in
                          ("fit_count_column", "average_count_column")),
                        *encoding.get("denominator_columns", []),
                    ) if field in columns
                ))
                if axes:
                    positions = [columns.index(k) for k in axes]
                    out.update(columns=axes, plotted_values=[
                        [row[k] for k in positions] for row in table["rows"]
                    ])
            out.update(fields(source, "member_unit", "glottocode_column", "language_key_column"))
            if source.get("sample_members"):
                language_column = source.get("glottocode_column")
                codes = set()
                if language_column:
                    language = columns.index(language_column)
                    codes = {row[language].strip() for row in table["rows"] if language < len(row)} - {""}
                    out["distinct_identified_languages"] = len(codes)
                out.update(
                    sample_members=True,
                    **fields(source, "member_group", "member_role"),
                    **({"exact_reference": evidence_read(pointer + "/reference")} if root else {}),
                )
                key = (ref["run_id"], ref["artifact_name"], source.get("member_unit"), language_column)
                indices, table_codes = member_records.setdefault(key, (set(), set()))
                indices.update(table["row_indices"])
                table_codes.update(codes)
            sources.append(out)
        member_tables = [
            {"run_id": run_id, "artifact_name": name, "records": len(indices),
             **({"distinct_identified_languages": len(codes), "glottocode_column": column} if column else {}),
             **({"member_unit": unit} if unit else {})}
            for (run_id, name, unit, column), (indices, codes) in member_records.items()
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
        items.append({**item, "members": members, "sources": sources,
                      **({"member_tables": member_tables} if member_tables else {})})
    reading = {**selection, "items": items}
    bound = [item["id"] for item in items if item.get("member_tables")]
    if member_focus is not None:
        indices = member_focus["row_indices"]
        table = member_focus["artifact_name"]
        run = member_focus["run_id"]
        reading["focus"] = {
            "role": member_focus["role"],
            "records": len(indices),
            "run_id": run,
            "artifact_name": table,
            "mark_order": [item["id"] for item in items],
        }
        if comparison := member_focus.get("reference_rows"):
            reading["focus"]["denominator"] = {
                "records": len(comparison),
                "member_input": artifact_mount(run, table, comparison),
                "read": {"tool":"code.artifact", "arguments":{
                    "name":table, "run_id":run, "row_indices":comparison,
                }},
            }
        if indices:
            reading["focus"]["read"] = {"tool":"code.artifact", "arguments":{
                "name":table, "run_id":run, "row_indices":indices,
            }}
            reading["member_input"] = artifact_mount(run, table, indices)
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
