"""Deterministic native-source units and linked reading/retrieval views for offline trials."""

from __future__ import annotations

import copy
import re

from research_literature.preparation.structure import build_structure
from research_literature.reading.text import budget, content_segments, digest

POLICY = "linked-evidence-v1"
COUNTER = "unicode-budget-v1"  # Explicit estimate, not any embedding model's tokenizer.
MARGINAL = {"header", "footer", "page_number"}
ATOMIC = {"table", "image", "chart", "equation", "code", "list", "page_footnote", "aside_text"}
EXAMPLE = re.compile(r"^\s*\(\d+[a-z]?\)\s|^\s*\d+\.\s*[a-z]\.\s")


def source_units(parsed, record, representation_sha, outline, heading_review=None):
    """Preserve native units while using validated review roles for section boundaries."""
    decisions = (heading_review or {}).get("decisions", {})
    structural = copy.deepcopy(parsed) if decisions else parsed
    for page in structural["pages"]:
        for block in page.get("blocks", []):
            decision = decisions.get(f"{page['page_idx']}:{block['index']}")
            if decision and block["type"] in {"doc_title", "paragraph_title"}:
                if decision["status"] in {"non_heading", "uncertain"}:
                    block["type"] = "review_excluded_title"
                else:
                    block["level"] = decision["level"]
    structure = build_structure(
        structural,
        outline,
        document_sha256=record["file_sha256"],
        representation_sha256=representation_sha,
    )
    nodes = {n["id"]: n for n in structure["nodes"]}
    owners = {r["ref"]: r for r in structure["block_ownership"]}
    units, stack = [], []
    local_section, path, evidence = "preamble", [], "unresolved"
    last_title = None
    for page in parsed["pages"]:
        for ordinal, block in enumerate(page.get("blocks", [])):
            pieces, segments, offset = [], [], 0
            for nested_path, value in content_segments(block.get("content")):
                if pieces:
                    offset += 1
                segments.append({"path": nested_path, "start": offset, "end": offset + len(value)})
                pieces.append(value)
                offset += len(value)
            text = "\n".join(pieces)
            anchor = f"p{page['page_idx'] + 1}:b{block['index']}"
            kind = block["type"]
            decision = decisions.get(f"{page['page_idx']}:{block['index']}")
            accepted_title = kind in {"doc_title", "paragraph_title"} and (
                decision is None or decision["status"] in {"heading", "document_title"}
            )
            if accepted_title and text and text != last_title:
                local_section = anchor
                last_title = text
                owner = owners[anchor]
                node = nodes.get(owner["section_id"])
                if node:
                    chain = []
                    current = node
                    while current:
                        chain.append(current["title"])
                        current = nodes.get(current["parent_id"])
                    path, evidence = chain[::-1], node["evidence"]
                elif record["preferred"] == "refined":
                    level = (
                        decision["level"]
                        if decision
                        else block.get("level", 1 if kind == "doc_title" else 2)
                    )
                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    stack.append((level, text))
                    path, evidence = [t for _, t in stack], "model_level_candidate"
                else:
                    path, evidence = [text], "local_heading_only"
            role = (
                "marginal"
                if kind in MARGINAL
                else "reference"
                if kind == "ref_text"
                else "navigation"
                if kind == "index"
                or (path and path[-1].strip().casefold() in {"contents", "table of contents"})
                else "note"
                if kind in {"page_footnote", "aside_text"}
                else "body"
            )
            identity = "unit:" + digest(
                [record["document_id"], representation_sha, anchor, ordinal]
            )
            units.append(
                {
                    "id": identity,
                    "document_id": record["document_id"],
                    "work_id": record["work_id"],
                    "file_sha256": record["file_sha256"],
                    "representation_sha256": representation_sha,
                    "anchor": anchor,
                    "page": page["page_idx"] + 1,
                    "block_index": block["index"],
                    "block_ordinal": ordinal,
                    "bbox": block.get("bbox"),
                    "kind": kind,
                    "role": role,
                    "section": local_section,
                    "section_path": list(path),
                    "section_evidence": evidence,
                    "text": text,
                    "text_sha256": digest(text),
                    "segments": segments,
                    "raw": block,
                    "limitations": record.get("limitations", []),
                }
            )
    return units, structure


def validate_document(units, chunks):
    by_id = {u["id"]: u for u in units}
    coverage = {key: [] for key in by_id}
    overlaps = []
    for c in chunks:
        for s in c["spans"]:
            u = by_id[s["unit_id"]]
            if not 0 <= s["start"] < s["end"] <= len(u["text"]):
                raise ValueError("Invalid source span")
            core_start = s.get("overlap_end", s["start"])
            if "overlap_end" in s:
                if (
                    c.get("policy") != "prose-only-v4"
                    or c["role"] != "body"
                    or u["kind"] != "text"
                    or EXAMPLE.match(u["text"])
                    or not s["start"] < core_start < s["end"]
                    or budget(u["text"][s["start"] : core_start]) > 80
                ):
                    raise ValueError("Invalid declared paragraph overlap")
                overlaps.append((u["id"], s["start"], core_start))
            coverage[u["id"]].append((core_start, s["end"]))
        actual = "\n\n".join(by_id[s["unit_id"]]["text"][s["start"] : s["end"]] for s in c["spans"])
        if actual != c["source_text"]:
            raise ValueError("Chunk text changed")
    for u in units:
        if u["role"] == "marginal" or not u["text"].strip():
            continue
        spans = sorted(coverage[u["id"]])
        end = 0
        for start, stop in spans:
            if start != end:
                raise ValueError("Lost or duplicated source text")
            end = stop
        if end != len(u["text"]):
            raise ValueError("Incomplete source coverage")
    for identity, start, end in overlaps:
        if not any(a <= start < end == b for a, b in coverage[identity]):
            raise ValueError("Overlap is not a suffix of the previous paragraph fragment")
    return True
