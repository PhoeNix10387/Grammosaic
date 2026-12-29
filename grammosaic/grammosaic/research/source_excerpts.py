"""Compact readings of the *selected* sources behind a paragraph or a trace."""

import re
from typing import Literal

from pydantic import Field

from grammosaic.errors import GrammosaicError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import RecordTarget
from grammosaic.research.table_locations import upload_table


class CitedRow(Model):
    file_id: str
    sha256: str
    filename: str
    path: str | None = None
    # Logical rows in delimited files, counting the header once.
    number: int = Field(ge=2)
    columns: list[str]
    cells: list[str]


class SourceExcerpt(Model):
    label: str
    row: CitedRow | None = None
    text: str | None = None
    at: str | None = None
    message_id: str | None = None
    message_role: Literal["user", "assistant"] | None = Field(
        default=None, exclude_if=lambda role: role is None
    )
    unavailable: bool = Field(default_factory=bool, exclude_if=lambda value: not value)


def _upload(value, pointer, selected):
    file = value.get("file") or {}
    source = value.get("source") or {}
    if not file.get("filename"):
        return None
    label = file["filename"]
    match = re.fullmatch(r"/data/value/rows/(0|[1-9][0-9]*)", pointer)
    if value.get("format") not in {"csv", "tsv"} or not match:
        return SourceExcerpt(label=label)
    table = upload_table(value)
    position = int(match[1])
    if (
        not source.get("upload_id")
        or not source.get("sha256")
        or not table
        or position >= len(table["rows"])
        or not isinstance(selected, list)
        or selected != table["rows"][position]
        or "columns" not in value
    ):
        return SourceExcerpt(label=label, unavailable=True)
    archive = file.get("archive") or {}
    return SourceExcerpt(
        label=label,
        row=CitedRow(
            file_id=file["id"],
            sha256=file["sha256"],
            filename=label,
            path=archive.get("path"),
            number=table["row_indices"][position] + 2,
            columns=value["columns"],
            cells=selected,
        ),
    )


def _message(item):
    kind = item.get("kind")
    if kind not in {"message", "reply", "result"} or not item.get("text"):
        return None
    if kind == "message" and item.get("source") != "user_request":
        return None
    return SourceExcerpt(
        label="研究者原话" if kind == "message" else "助手原回复",
        message_role="user" if kind == "message" else "assistant",
        message_id=str(item["event_id"]),
        text=item["text"],
        at=item.get("at"),
    )


def _source_label(details, part):
    database = str((details.get("source") or {}).get("database") or "").upper()
    variable = details.get("variable") or {}
    name = " ".join(filter(None, (database, variable.get("variable_id"))))
    place = " / ".join(part.get("heading_path") or []) or variable.get("name")
    return SourceExcerpt(label="　".join(filter(None, [name, place])) or "来源原文"), name


def source_text_span(saved, pointer, selected):
    """Describe only the saved parent of an already resolved character range."""
    from grammosaic.research.passages import split_span

    if saved.get("tool") != "variables.source" or not isinstance(selected, str):
        return None
    base, span = split_span(pointer)
    if not span:
        return None
    match = re.fullmatch(
        r"/data/items/(0|[1-9][0-9]*)/source_details/(section|document)/text", base
    )
    if not match:
        return None
    details = saved["data"]["items"][int(match[1])]["source_details"]
    excerpt, name = _source_label(details, details[match[2]])
    return excerpt, base, details, {
        "field": match[2], "start": span[0], "end": span[1],
        "variable": name, "version": (details.get("source") or {}).get("version"),
        "citation": (details.get("bibliography") or {}).get("citation"),
    }


def selected_source_object(saved, pointer, selected):
    """Name a selected feature or observation only from its own saved reading."""
    if saved.get("tool") != "data.connections":
        return None
    match = re.fullmatch(
        r"/data/value/items(?:/(0|[1-9][0-9]*)(?:/observations/(0|[1-9][0-9]*))?)?", pointer
    )
    if not match:
        return None
    value = saved["data"]["value"]
    if not isinstance(value, dict) or value.get("kind") != "object_features":
        return None
    summary = value.get("summary")
    obj = summary.get("object") if isinstance(summary, dict) else None
    if not isinstance(obj, dict):
        return None
    identity, name = obj.get("object_id"), obj.get("name")
    if not all(isinstance(s, str) and s.strip() for s in (identity, name)):
        return None
    if match[2] is not None:
        # resolve_owned has already resolved this exact position. Equal values can
        # occur in different periods, so never search the page for a matching row.
        i, j = int(match[1]), int(match[2])
        items = value.get("items")
        if not isinstance(items, list) or i >= len(items) or not isinstance(selected, dict):
            return None
        item = items[i]
        if not isinstance(item, dict) or item.get("object_id") != identity:
            return None
        observations = item.get("observations")
        if (
            not isinstance(observations, list) or j >= len(observations)
            or observations[j] is not selected
        ):
            return None
        measurement, label = item.get("measurement_id"), item.get("name")
        if not all(isinstance(s, str) and s.strip() for s in (measurement, label)):
            return None
        return {
            "object_id": identity, "name": name,
            "measurement_id": measurement, "measurement_name": label,
        }
    rows = selected if isinstance(selected, list) else [selected]
    if rows and all(isinstance(r, dict) and r.get("object_id") == identity for r in rows):
        return {"object_id": identity, "name": name}
    return None


def selected_excerpt(saved, pointer, selected):
    """Exact rows or messages only. Never choose one by name or by matching a value."""
    tool = saved.get("tool")
    if span := source_text_span(saved, pointer, selected):
        return span[0]
    if tool == "variables.source" and isinstance(selected, dict):
        details = selected.get("source_details") or {}
        body = details.get("section") or details.get("document") or {}
        if body.get("text"):
            return _source_label(details, body)[0]
    value = saved.get("data", {}).get("value")
    if not isinstance(value, dict):
        return None
    if (
        tool == "data.connections"
        and value.get("kind") == "coverage"
        and pointer
        in {
            "/data",
            "/data/value",
            "/data/value/summary",
            "/data/value/summary/matched_sample",
        }
    ):
        sample = (value.get("summary") or {}).get("matched_sample") or {}
        names = sample.get("column_names") or {}
        counts = []
        if sample.get("language_columns") and sample.get("languages") is not None:
            counts.append(f"{sample['languages']} 种语言")
        if sample.get("society_columns") and sample.get("societies") is not None:
            counts.append(f"{sample['societies']} 个社会")
        return SourceExcerpt(
            label="本次配对" + ("　" + "、".join(counts) if counts else "的覆盖范围"),
            text=" × ".join(names.get(c) or c for c in sample.get("column_ids") or []) or None,
        )
    if tool == "research.files":
        return _upload(value, pointer, selected)
    if tool == "research.history":
        if pointer in {"/data", "/data/value", "/data/value/items"}:
            items = value.get("items", [])
            if len(items) == 1:
                return _message(items[0])
            return SourceExcerpt(label="研究记录")
        match = re.fullmatch(r"/data/value/items/(0|[1-9][0-9]*)(?:/text)?", pointer)
        if match:
            return _message(value["items"][int(match[1])])
    source = value.get("source")
    if isinstance(source, dict) and isinstance(source.get("title"), str):
        return SourceExcerpt(label=source["title"])
    return None


def read_excerpts(service, owner, research_id, targets: list[RecordTarget]):
    """Read one paragraph in a single request. Failed addresses keep their positions."""
    from grammosaic.research.evidence_readings import (
        read_evidence_roots,
        resolve,
        restore_saved_selection,
    )
    from grammosaic.research.history_reading import read_message

    ctx = service, owner, research_id
    kinds = {"passage", "observation", "measurement"}
    roots = read_evidence_roots(*ctx, {t.id for t in targets if t.kind in kinds and t.pointer})
    loaded = {}

    def excerpt(t):
        if t.kind == "knowledge":
            from grammosaic.research.knowledge.store import read

            entry = read(*ctx, t.id)
            return SourceExcerpt(label=entry.title, text=entry.statement)
        if t.version and t.kind not in {"measurement", "inquiry"}:
            raise ValueError("This source cannot be identified by version")
        if t.kind == "message":
            event = read_message(*ctx, t.id)
            return _message({**event, **event["data"]})
        if t.kind not in kinds or (t.kind == "measurement" and t.version):
            return None
        pointer = t.pointer or ""
        if not (pointer == "/data" or pointer.startswith("/data/")):
            raise ValueError("Unresolved source location")
        if t.id not in loaded:
            saved = roots[t.id]
            if saved.get("research_id") != research_id or saved.get("result_ref") != t.id:
                raise ValueError("Mismatched receipt")
            loaded[t.id] = restore_saved_selection(*ctx, saved)
        selected = resolve(loaded, t.id + "#" + pointer)
        return selected_excerpt(loaded[t.id], pointer, selected)

    results = []
    for target in targets:
        try:
            results.append(excerpt(target))
        except (KeyError, IndexError, TypeError, ValueError, GrammosaicError):
            results.append(SourceExcerpt(label="暂时无法定位这处原件", unavailable=True))
    return results
