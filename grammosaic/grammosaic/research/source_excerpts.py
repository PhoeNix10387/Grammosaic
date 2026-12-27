"""Compact readings of the *selected* sources behind a paragraph or a trace."""

import re
from typing import Literal

from pydantic import Field

from grammosaic.errors import GrammosaicError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import RecordTarget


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
    if not (
        file.get("id")
        and file["id"] == source.get("upload_id")
        and file.get("sha256")
        and file["sha256"] == source.get("sha256")
    ):
        return SourceExcerpt(label=label, unavailable=True)
    position = int(match[1])
    # A filtered page has explicit original numbers. Its offset alone would
    # locate a different record. Use offset only on a contiguous preview.
    citation = source.get("row_citation") or {}
    numbers = value.get("row_numbers", citation.get("rows"))
    if numbers is not None:
        if not isinstance(numbers, list) or position >= len(numbers):
            return SourceExcerpt(label=label, unavailable=True)
        number = numbers[position]
    else:
        if type(value.get("offset")) is not int or value["offset"] < 0:
            return SourceExcerpt(label=label, unavailable=True)
        number = value["offset"] + position + 2
        if citation.get("first_row", value["offset"] + 2) + position != number:
            return SourceExcerpt(label=label, unavailable=True)
    archive = file.get("archive") or {}
    if (
        type(number) is not int
        or number < 2
        or not isinstance(selected, list)
        or "columns" not in value
    ):
        return SourceExcerpt(label=label, unavailable=True)
    return SourceExcerpt(
        label=label,
        row=CitedRow(
            file_id=file["id"],
            sha256=file["sha256"],
            filename=label,
            path=archive.get("path"),
            number=number,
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


def selected_excerpt(saved, pointer, selected):
    """Exact rows or messages only. Never choose one by name or by matching a value."""
    tool = saved.get("tool")
    if tool == "variables.source" and isinstance(selected, dict):
        details = selected.get("source_details") or {}
        body = details.get("section") or details.get("document") or {}
        if body.get("text"):
            var = details.get("variable") or {}
            name = " ".join(
                filter(
                    None,
                    (
                        str((details.get("source") or {}).get("database") or "").upper(),
                        var.get("variable_id"),
                    ),
                )
            )
            place = " / ".join(body.get("heading_path") or []) or var.get("name")
            return SourceExcerpt(label="　".join(filter(None, [name, place])) or "来源原文")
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
