"""Collect data pages and statistics, and publish complete exports."""

import csv
import json
import os
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

from .selection import column_names
from .tool_response import ENCODING, continuation, json_safe, next_offset


def _export_paths(output_path, protected_paths):
    if not output_path:
        raise ValueError(
            "output_path is required for export; choose a consumer work directory"
        )
    destination = Path(output_path).expanduser().absolute()
    metadata = destination.with_name(destination.name + ".metadata.json")
    protected = {(Path(os.path.abspath(p)), p.resolve()) for p in protected_paths}
    for target in (destination, metadata):
        # A mounted source can link out of the project, and a consumer directory
        # can link back in. Respect both the named and the resolved boundary.
        named = Path(os.path.abspath(target))
        resolved = target.resolve()
        if any(
            named.is_relative_to(parent) or resolved.is_relative_to(real_parent)
            for parent, real_parent in protected
        ):
            raise ValueError(
                "Export outside source, prepared and research-data project directories"
            )
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Export target already exists: {target}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination, metadata


def _csv_cell(value):
    if value is None:
        return "\\N"
    if isinstance(value, (bool, list, dict)):
        return json.dumps(json_safe(value), ensure_ascii=False, allow_nan=False)
    text = str(value)
    return "\\" + text if text.startswith("\\") else text


def read_response(
    rows,
    definitions,
    details,
    query,
    source,
    source_summary,
    *,
    mode,
    offset,
    limit,
    output_path,
    output_format,
    protected_paths,
):
    result = {
        "ok": True,
        "columns": definitions,
        "query": query,
        "source": source,
        "encoding": ENCODING,
        "read_again": {
            "tool": "data_read",
            "arguments": {**query, "mode": "preview", "offset": 0, "limit": limit},
        },
    }
    retained = []
    null_counts = Counter()
    row_count = 0
    source_missing_count = number_error_count = 0
    names = column_names([col["field"] for col in definitions])
    if query.get("columns") is not None and names != list(query["columns"]):
        raise ValueError("Column definitions do not match the requested field order")
    temp_paths = []
    published = []
    try:
        with ExitStack() as data_file:
            if mode == "export":
                destination, sidecar = _export_paths(
                    output_path, protected_paths
                )
                stream = data_file.enter_context(
                    tempfile.NamedTemporaryFile(
                        mode="w",
                        newline="",
                        encoding="utf-8",
                        dir=destination.parent,
                        delete=False,
                    )
                )
                temp_paths.append(Path(stream.name))
                writer = csv.writer(stream) if output_format == "csv" else None
                if writer:
                    writer.writerow(names)
            for row in rows:
                # Discovery overviews intentionally avoid loading document bodies.
                if mode != "overview" and list(row) != names:
                    raise ValueError("Row fields do not match the declared columns in order")
                for name, value in row.items():
                    if value is None:
                        null_counts[name] += 1
                source_missing_count += int(bool(row.get("source_missing")))
                number_error_count += int(bool(row.get("number_error")))
                if mode == "full" or (
                    mode == "preview" and offset <= row_count < offset + limit
                ):
                    retained.append(row)
                elif mode == "export":
                    if writer:
                        writer.writerow([_csv_cell(row[name]) for name in names])
                    else:
                        stream.write(
                            json.dumps(
                                json_safe(row), ensure_ascii=False, allow_nan=False
                            )
                            + "\n"
                        )
                row_count += 1
            summary = {
                "count_unit": source_summary["count_unit"],
                "null_cells": {name: null_counts[name] for name in names},
                "raw_cells": source_summary["raw_cells"],
                "missingness": source_summary["missingness"],
                **details,
            }
            if "source_missing" in names:
                summary["source_missing_rows"] = source_missing_count
            if "number_error" in names:
                summary["number_error_rows"] = number_error_count
            result.update(row_count=row_count, summary=summary)
            if mode in {"preview", "full"}:
                result["rows"] = retained
            if mode == "preview":
                result["next_offset"] = next_offset(offset, limit, row_count)
                result["read_again"] = continuation(
                    "data_read",
                    result["read_again"]["arguments"],
                    result["next_offset"],
                )
            if mode in {"full", "export"}:
                result["read_again"] = None
            if mode == "export":
                data_file.close()
                result["artifact"] = {
                    "path": str(destination),
                    "format": output_format,
                    "metadata_path": str(sidecar),
                }
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=destination.parent, delete=False
                ) as metadata_file:
                    temp_paths.append(Path(metadata_file.name))
                    json.dump(
                        json_safe(result),
                        metadata_file,
                        ensure_ascii=False,
                        indent=2,
                        allow_nan=False,
                    )
                # Hard links publish without replacing an existing consumer file.
                for temporary, target in zip(
                    temp_paths, (destination, sidecar), strict=True
                ):
                    os.link(temporary, target)
                    published.append(target)
            return json_safe(result)
    except BaseException:
        for target in published:
            target.unlink()
        raise
    finally:
        for temporary in temp_paths:
            temporary.unlink(missing_ok=True)
