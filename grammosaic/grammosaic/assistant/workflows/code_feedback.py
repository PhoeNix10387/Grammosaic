"""Open-code inputs, artifacts and execution outcomes."""

from .analysis_evidence import evidence_read


_FILE_DETAILS = ("provenance", "layout", "read_examples")
_FILE_READ_NOTE = (
    "file_read opens a frozen descriptor; append /FIELD from detail_fields for one property."
)


def code_run_feedback(result, name, data, value):
    # Execution is a receipt, not another copy of the files supplied to code.
    # Preserve errors immediately; stdout can contain entire printed datasets.
    view = dict(value)
    details = {}
    deferred_fields = (
        ("inputs", "input_manifest", "stdout", "code", "resolved_operation_basis")
        if name == "code.execute" or value.get("status") == "succeeded"
        else ("inputs", "input_manifest", "stdout", "resolved_operation_basis")
    )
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
            details[field].update(characters=len(original), lines=len(original.splitlines()))
        elif field == "inputs":
            view["input_names"] = list(original)
        elif field == "input_manifest" and "input_names" not in view:
            view["input_names"] = [item["name"] for item in original]
    if name == "code.execute" and (result.get("input") or {}).get("code"):
        details["code"] = evidence_read(result["result_ref"] + "#/input/code")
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
                "figure_from_table": "For a requested visualization from this run and CSV, use "
                "chart.save. Open its contract with tools(names=['chart.save']) if needed."
            }
            if name == "code.execute"
            and view.get("status") == "succeeded"
            and any(
                str(item.get("name", "")).lower().endswith(".csv")
                for item in view.get("artifacts", [])
            )
            and not any(item.get("view") for item in view.get("artifacts", []))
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
