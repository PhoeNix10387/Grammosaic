"""Materialize only the source selections explicitly given to an independent reader."""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from pydantic import ConfigDict, Field

from grammosaic.assistant.tools.types import Invocation, IssuedObservation, ToolFailure
from grammosaic.data.sources.record_files import text_encoding
from grammosaic.errors import GrammosaicError
from grammosaic.platform.contracts import Model
from grammosaic.research import code_images, files, projects
from grammosaic.research.evidence_readings import (
    citation_location,
    read_saved_evidence,
    resolve_owned,
    selected_source_observation,
    selected_upload_hit,
)
from grammosaic.research.knowledge.access import transient
from grammosaic.research.passages import SEARCHES, source_units, split_span
from grammosaic.research.source_locations import located_source

_ROOT = {"", "/data", "/data/value"}
_MAX_BYTES = 16 << 20


class ReviewSource(Model):
    model_config = ConfigDict(strict=True)

    result_ref: str = Field(
        min_length=1, max_length=2048,
        description="Use an actual read in this turn. Supply the research.files preview, a "
        "code.artifact rows, a code.read text page (field=code) or one exact passage. "
        "A pointer such as "
        "#/data/value/rows/0 selects a single returned row with its header. For earlier "
        "evidence first reopen the exact selection and use the new evidence.result receipt.",
    )
    whole_file: bool = Field(
        default=False,
        description="True explicitly supplies the entire original, including beyond preview. "
        "Use only a direct research.files root for an unfiltered CSV/TSV/text upload or one "
        "pinned project text file, or the root of a full textual code.artifact read. "
        "Never use a pointer, row lookup, passage, PDF, directory or indirect reader.",
    )


@dataclass(frozen=True)
class ReviewPacket:
    files: dict[str, bytes]
    readings: list[dict]
    origins: list[dict]


def _require(condition):
    if not condition:
        raise ValueError("Unavailable review selection")


def _locate(service, ctx, request):
    def owned(key):
        receipt = ctx.results.get(key)
        if receipt is None:
            receipt = read_saved_evidence(service, ctx.owner, ctx.research_id, key)
        _require(
            receipt["result_ref"] == key and receipt["research_id"] == ctx.research_id
            and receipt["status"] == "ok" and not transient(receipt, ctx.results)
        )
        return receipt

    # Restored parents and lazy lookups also appear in results and trace. Only the
    # dispatcher marks the actual read in this invocation, including a fresh reread.
    root, separator, _ = request.result_ref.partition("#")
    _require(
        root not in ctx.loaded_evidence_refs
        and isinstance(ctx.results.get(root), IssuedObservation)
    )
    receipt = owned(root)
    if request.whole_file:
        _require(not separator and receipt["tool"] in {"research.files", "code.artifact"})
    source, address = citation_location(receipt, owned, request.result_ref)
    _require(source and source["result_ref"] == address.partition("#")[0])
    if source["tool"] == "literature.read":
        # Never fall back to the rendering of a reread with an unresolvable parent.
        _require(not source["input"].get("source_ref"))
    return source, address


def _whole(data, filename):
    _require(not code_images.classify_upload(data, filename))
    suffix = PurePosixPath(filename).suffix.lower()
    return data, suffix if suffix in {".csv", ".tsv", ".json", ".py", ".r"} else ".txt", {
        "kind": "whole_file"
    }


def _rows(table, pointer, prefix):
    rows, indices = table["rows"], table.get("row_indices")
    if indices is None:
        if "row_numbers" in table:
            indices = [n - 2 for n in table["row_numbers"]]
        else:
            indices = list(range(table["offset"], table["offset"] + len(rows)))
    _require(rows and len(rows) == len(indices))
    if pointer not in _ROOT | {prefix, prefix + "/rows"}:
        match = re.fullmatch(prefix + r"/rows/(0|[1-9][0-9]*)", pointer)
        _require(match)
        index = int(match[1])
        rows, indices = [rows[index]], [indices[index]]
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(table["columns"])
    writer.writerows(rows)
    return output.getvalue().encode(), ".csv", {"kind": "selected_rows", "row_indices": indices}


def _check_runs(owner, pending):
    """Borrowed inputs may be referenced inline or through another product."""
    from grammosaic.research import code

    def saved(key):
        receipt = read_saved_evidence(*owner, key)
        _require(
            receipt["research_id"] == owner[2] and receipt["result_ref"] == key
            and receipt["status"] == "ok" and not transient(receipt, {})
        )
        return receipt

    checked = set()
    while pending:
        key = pending.pop()
        if key in checked:
            continue
        checked.add(key)
        row = code.read_run_fields(
            *owner, key, "status", "source_refs",
            array_fields={"resolved_files": {
                "borrowed": "provenance.borrowed", "run": "provenance.run_id",
                "via": "provenance.via_result.run_id", "kind": "kind",
            }},
        )
        _require(row["status"] == "succeeded" and not code_images.dependencies(*owner, {key}))
        for item in row["resolved_files"]:
            _require(not item["borrowed"] and item["kind"] != "chart_members")
            if item["kind"] in {"artifact", "recovery_file"}:
                _require(item["run"])
            pending.update(parent for parent in (item["run"], item["via"]) if parent)
        for ref in row["source_refs"]:
            _require(not ref.get("borrowed"))
            address = ref["reference"]
            parent, _ = citation_location(saved(address.partition("#")[0]), saved, address)
            _require(parent and not code_images.evidence_dependencies(*owner, parent))
            if parent["tool"].startswith("code."):
                value = parent["data"]["value"]
                pending.add(value.get("run_id") or value["id"])


def _script_page(owner, source, pointer, origin):
    """The reader sees exactly the requested lines, never the rest of the run or its logs."""
    from grammosaic.research import code

    value, args = source["data"]["value"], source["input"]
    selection = args.get("text") or {}
    _require(
        pointer in _ROOT | {"/data/value/text"}
        and selection.get("field") == value.get("text_field") == "code"
        and args["run_id"] == value["run_id"] and value["run_status"] == "succeeded"
        and not code_images.evidence_dependencies(*owner, source)
    )
    key = value["run_id"]
    _check_runs(owner, {key})
    saved = code.read_run_fields(*owner, key, "code", "language")
    raw = saved.get("code") or ""
    start = selection.get("start_line", 1)
    lines = raw.splitlines(keepends=True)[start - 1:start - 1 + selection.get("line_count", 80)]
    text = "".join(lines)
    _require(lines and text == value["text"] and start == value["start_line"])
    origin.update(run_id=key, sha256=hashlib.sha256(raw.encode()).hexdigest())
    return text.encode(), (".py" if saved["language"] == "python" else ".r"), {
        "kind": "script_lines", "line_start": start, "line_end": start + len(lines) - 1,
    }


def _artifact(owner, source, pointer, whole, origin):
    from grammosaic.research import code

    value = source["data"]["value"]
    run, name = value["run_id"], value["name"]
    _require(
        not code_images.evidence_dependencies(*owner, source)
        and (run, name) not in code.artifact_replacements(*owner, [run])
    )
    _check_runs(owner, {run, source["input"]["run_id"]})
    data, item = code.calculation_input(*owner, run, name)
    _require(item.sha256 == value["sha256"])
    origin.update(run_id=run, artifact_name=name, sha256=item.sha256)
    if whole:
        _require(
            "content" in value and "complete_file" in value
            and source["input"].get("source_pointer") is None
        )
        return _whole(data, name)
    if "selection" in value:
        return _rows(value["selection"], pointer, "/data/value/selection")
    if "part" in value and pointer in _ROOT | {"/data/value/part"} and value["pointer"]:
        body = json.dumps(value["part"], ensure_ascii=False, allow_nan=False).encode()
        origin["pointer"] = value["pointer"]
        return body, ".json", {"kind": "json_selection"}
    raise ToolFailure(
        "invalid_reference",
        "Read the required code.artifact rows or JSON pointer. To share the entire text "
        "artifact, read it directly and set whole_file=true on that result root.",
    )


def _research_file(owner, source, address, whole, origin):
    value = source["data"]["value"]
    pointer = address.partition("#")[2]
    if "member" in value:
        project, member = value["project"], value["member"]
        key, revision, path = project["id"], project["revision"], member["path"]
        _, verified, data = projects.read_member(*owner, key, revision, path)
        _require(verified.sha256 == member["sha256"] and isinstance(value["text"], str))
        _require(projects.textual_member(data, path) is not None)
        origin.update(project_id=key, revision=revision, project_path=path, sha256=verified.sha256)
        if whole:
            return _whole(data, path)
        _require(pointer in _ROOT | {"/data/value/text"})
        return value["text"].encode(), ".txt", {
            "kind": "project_text", "character_start": value["offset"],
        }

    item, data = files.verified_original(*owner, value["file"]["id"])
    _require(item["sha256"] == value["file"]["sha256"] == value["source"]["sha256"])
    origin.update(file_id=item["id"], sha256=item["sha256"])
    if whole:
        _require(
            value["format"] in {"csv", "tsv", "text"} and "lookup" not in value
            and "row_numbers" not in value and "view" not in value
        )
        return _whole(data, item["filename"])
    if value["format"] in {"csv", "tsv"}:
        return _rows(value, pointer, "/data/value")
    base, span = split_span(pointer)
    hit = selected_upload_hit(value, base)
    if hit:
        text = hit["text"]
        origin["passage_id"] = hit["passage_id"]
    else:
        _require(base in _ROOT | {"/data/value/text"})
        text = value["text"]
        if passage := value["source"].get("passage_id"):
            origin["passage_id"] = passage
    scope = {
        "kind": "uploaded_passage" if "passage_id" in origin else "uploaded_text",
        **{k: v for k, v in (hit or value).items() if k in {"page", "visual_gap"}},
        **{k: v for k, v in value["source"].items() if k in {"line_start", "line_end"}},
    }
    _require(isinstance(text, str))
    if span:
        if "line_start" in scope:
            start = scope["line_start"]
            scope.update(
                line_start=start + text.count("\n", 0, span[0]),
                line_end=start + text.count("\n", 0, span[1] - 1),
            )
        text = resolve_owned(*owner, source, address)
    return text.encode(), ".txt", scope


def _passage(owner, source, address, origin):
    service = owner[0]
    tool = source["tool"]
    if tool in SEARCHES | {"literature.read", "literature.contents", "literature.quote"}:
        current = json.loads((service.config.literature_root / "current.json").read_bytes())
        _require(source["resource_versions"]["literature"] == current["sha256"])
        origin["release"] = current["sha256"]
    elif tool == "variables.source":
        service.evidence.check()
        version = hashlib.sha256(service.evidence.manifest_bytes).hexdigest()
        _require(source["resource_versions"]["public_export"] == version)
        origin["release"] = version
    else:
        _require(tool == "web.fetch")
        page = source["data"]["value"]
        origin.update(url=page["url"], sha256=page["sha256"])
    pointer = address.partition("#")[2]
    base, span = split_span(pointer)
    units = [
        unit for unit in source_units(source, within=base) or ()
        if unit.path == base or unit.path.startswith(base + "/")
    ]
    _require(len(units) == 1)
    unit = units[0]
    if base != unit.path:
        _require(not span)
        pointer = unit.path
        address = source["result_ref"] + "#" + pointer
        origin["original_ref"] = address
    scope = selected_source_observation(source, pointer)
    _require(scope and scope["scope"] not in {"catalogue", "citation_only", "title_only"})
    text = resolve_owned(*owner, source, address)
    _require(isinstance(text, str))
    if location := located_source(source, address):
        origin.update(document_id=location.document_id, sha256=location.file_sha256)
    reading = {"kind": scope["scope"]}
    if type(unit.location.get("page")) is int:
        reading["page"] = unit.location["page"]
    return text.encode(), ".txt", reading


def load_sources(service, ctx: Invocation, sources: list[ReviewSource]) -> ReviewPacket:
    """Recheck each selection and separate return addresses from the new model context."""
    owner = service, ctx.owner, ctx.research_id
    packet = ReviewPacket({}, [], [])
    remaining = _MAX_BYTES
    originals = {}
    try:
        with service.database.session() as session:
            service.require_owner(session, ctx.owner, ctx.research_id)
        _require(sources)
        for index, request in enumerate(sources, 1):
            source, address = _locate(service, ctx, request)
            identity = f"S{index}"
            origin = {
                "id": identity, "result_ref": request.result_ref, "original_ref": address,
                "tool": source["tool"],
            }
            if source["tool"] == "research.files":
                data, suffix, scope = _research_file(
                    owner, source, address, request.whole_file, origin
                )
            elif source["tool"] == "code.read":
                data, suffix, scope = _script_page(owner, source, address.partition("#")[2], origin)
            elif source["tool"] == "code.artifact":
                data, suffix, scope = _artifact(
                    owner, source, address.partition("#")[2], request.whole_file, origin
                )
            else:
                data, suffix, scope = _passage(owner, source, address, origin)
            remaining -= len(data)
            if remaining < 0:
                raise ToolFailure("invalid_input", "Select at most 16 MiB in total for review.")
            encoding = text_encoding(data)
            text = data.decode(encoding)
            _require(text.strip() and "\0" not in text)
            shown = text[:min(8_000, 32_000 // len(sources))]
            path = identity + suffix
            packet.files[path] = data
            origin["selection_sha256"] = hashlib.sha256(data).hexdigest()
            visible = {
                "id": identity, "path": path, "bytes": len(data), "encoding": encoding,
                "total_characters": len(text), "shown_characters": len(shown),
                "truncated": len(shown) < len(text), "scope": scope,
            }
            # Equal original bytes can recur across different uploads, mounts or
            # slices. Expose equality without exposing the fingerprint itself.
            if digest := origin.get("sha256"):
                first = originals.setdefault(digest, identity)
                if first != identity:
                    visible["same_original_bytes_as"] = first
            packet.origins.append({**visible, **origin, "local_path": path})
            if len(scope.get("row_indices", ())) > 200:
                visible["scope"] = {"kind": "selected_rows", "row_count": len(scope["row_indices"])}
            packet.readings.append({**visible, "text": shown})
    except (GrammosaicError, KeyError, IndexError, ValueError, TypeError, OSError) as exc:
        raise ToolFailure(
            "invalid_reference",
            "Supply an exact current reading of available source text or rows. Reopen it "
            "if inherited or changed. Restricted and image-dependent readings cannot be shared.",
        ) from exc
    return packet
