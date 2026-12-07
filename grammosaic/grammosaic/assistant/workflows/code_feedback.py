"""Open-code inputs, artifacts and execution outcomes."""

from grammosaic.research.code_inputs import matching_input_read

from .analysis_evidence import evidence_read


_FILE_DETAILS = ("provenance", "layout", "read_examples")
_FILE_READ_NOTE = (
    "file_read opens a frozen descriptor; append /FIELD from detail_fields for one property."
)


def code_run_feedback(result, name, data, value):
    # Execution is a receipt, not another copy of the files supplied to code.
    # Preserve errors immediately; stdout can contain entire printed datasets.
    view = dict(value)
    csv_files = [item["name"] for item in value.get("artifacts", [])
                 if str(item.get("name", "")).lower().endswith(".csv")]
    details = {}
    deferred_fields = (
        ("inputs", "input_manifest", "stdout", "code", "resolved_operation_basis")
        if name == "code.execute" or value.get("status") == "succeeded"
        else ("inputs", "input_manifest", "stdout", "resolved_operation_basis")
    )
    for field in deferred_fields:
        if field not in view:
            continue
        if field == "stdout" and (result.get("input") or {}).get("return_stdout"):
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
            details[field].update(characters=len(original), lines=len(original.splitlines()))
        elif field == "inputs":
            view["input_names"] = list(original)
        elif field == "input_manifest" and "input_names" not in view:
            view["input_names"] = [item["name"] for item in original]
    if name == "code.execute" and (result.get("input") or {}).get("code"):
        details["code"] = evidence_read(result["result_ref"] + "#/input/code")
    if value.get("id") and name == "code.read":
        view["other_saved_runs"] = {"tool": "code.list", "arguments": {"view": "runs"}}
        if value.get("files"):
            view["files"] = []
            for item in value["files"]:
                source = dict(item)
                origin = item.get("run_id")
                if origin and item.get("kind") == "artifact" and item.get("artifact_name"):
                    source["source_read"] = {
                        "tool": "code.artifact",
                        "arguments": {"run_id": origin, "name": item["artifact_name"]},
                    }
                elif origin and item.get("kind") == "run_input":
                    source["source_read"] = {"tool": "code.read", "arguments": {"run_id": origin}}
                view["files"].append(source)
    base = result["result_ref"] + "#/data/value"
    if "resolved_files" in view:
        view["resolved_files"] = [
            {
                **{
                    k: v
                    for k, v in item.items()
                    if k not in _FILE_DETAILS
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
                        "mount_again": {
                            "kind": "run_input",
                            "name": item["name"],
                            "run_id": value["id"],
                        }
                    }
                    if value.get("id") and item.get("name") and item.get("sha256")
                    else {}
                ),
                **({"sample_ref": item["provenance"]["sample_ref"],
                    "weighting": item["provenance"]["weighting"]}
                   if item.get("kind") == "common_sample" else {}),
                **({"assignment_read": matching_input_read(
                    value["id"], item["name"], item.get("provenance") or {}
                )} if value.get("id") and item.get("kind") == "matching" else {}),
                "file_read": evidence_read(base + f"/resolved_files/{i}"),
                "detail_fields": [field for field in _FILE_DETAILS if field in item],
            }
            for i, item in enumerate(value["resolved_files"])
        ]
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
                "chart_source": {"tool": "chart.save", "run_id": value["id"], "csv_files": csv_files}
            }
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
            "Use arguments.result_ref from a detail_reads entry to open the original script, "
            "logs or input manifest. "
            "Use input_refs to compute on saved data. Science choices are author declarations."
            + (" " + _FILE_READ_NOTE if view.get("resolved_files") else "")
        ),
    }


def chart_selection_reading(selection, root=None, *, run_id=None, artifact_name=None):
    """The same plotted values for a selected screen object and its saved citation."""
    from grammosaic.modeling.methods.result_semantics import fields

    if not selection:
        return selection
    items = []
    for i, item in enumerate(selection["items"]):
        sources = []
        for j, source in enumerate(item["sources"]):
            pointer = f"{root}/items/{i}/sources/{j}"
            if not source.get("sample_members"):
                encoding = selection.get("encoding") or {}
                table = source["selection"]
                ref = source["reference"]
                on_chart = all(
                    ref.get(k) == (encoding.get("source") or {}).get(k)
                    for k in ("run_id", "artifact_name")
                )
                axes = list(
                    dict.fromkeys(
                        column for column in (
                            *(encoding.get(k) for k in ("x", "y", "group", "lower", "upper")),
                            *encoding.get("denominator_columns", []),
                        ) if column in table["columns"]
                    )
                )
                positions = [table["columns"].index(k) for k in axes]
                sources.append(
                    {
                        **fields(ref, "run_id", "artifact_name"),
                        "records": len(table["rows"]),
                        **({"records_read": evidence_read(pointer + "/selection")} if root else {}),
                        **(
                            {
                                "columns": axes,
                                "plotted_values": [
                                    [row[k] for k in positions] for row in table["rows"]
                                ],
                            }
                            if on_chart and axes
                            else {"columns": table["columns"]}
                        ),
                    }
                )
                continue
            table = source["selection"]
            columns = table["columns"]
            language = columns.index(source.get("glottocode_column") or "glottocode")
            codes = {row[language].strip() for row in table["rows"]}
            sources.append(
                {
                    "sample_members": True,
                    **fields(source, "member_group", "glottocode_column"),
                    **fields(source["reference"], "run_id", "artifact_name"),
                    "records": len(table["rows"]),
                    "distinct_identified_languages": len(codes - {""}),
                    "columns": columns,
                    **({"exact_reference": evidence_read(pointer + "/reference")} if root else {}),
                    **({"records_read": evidence_read(pointer + "/selection")} if root else {}),
                }
            )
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
        items.append({**item, "members": members, "sources": sources})
    reading = {**selection, "items": items}
    if run_id and artifact_name and items and all(
        any(source.get("sample_members") for source in item["sources"]) for item in items
    ):
        reading["member_input"] = {
            "kind": "chart_members", "name": "members.json", "run_id": run_id,
            "artifact_name": artifact_name, "selection_ids": [item["id"] for item in items],
        }
    return reading
