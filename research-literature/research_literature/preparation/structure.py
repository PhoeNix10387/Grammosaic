"""Evidence-based section candidates from MinerU blocks and publisher PDF outlines.

This sidecar does not rewrite parser output or assert a validated document tree. Only source
outline matches and explicit numbering can establish boundaries; unknown headings interrupt
confident ownership. It performs no network calls, parsing, chunking or catalogue writes.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

TITLE_TYPES = {"doc_title", "paragraph_title"}
MARGINAL_TYPES = {"header", "footer", "page_number"}
NUMBER = re.compile(r"^(\d+(?:\.\d+)*)(?:\.)?\s+(.+)$", re.DOTALL)
CHAPTER = re.compile(r"^chapter\s+(\d+)[.:]?\s*(.*)$", re.IGNORECASE | re.DOTALL)


def block_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(block_text(item) for item in value)
    if isinstance(value, dict):
        return block_text(value.get("content", ""))
    return ""


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def numbered_title(text):
    match = CHAPTER.match(text.strip())
    if match:
        return (int(match[1]),), match[2].strip()
    match = NUMBER.match(text.strip())
    if match:
        return tuple(int(x) for x in match[1].split(".")), match[2].strip()
    return None, text.strip()


def build_structure(parsed, outline, *, document_sha256, representation_sha256):
    """Return auditable candidate nodes and per-block ownership, retaining unresolved boundaries.

    Outline entries are (level, title, physical page), one-based, from the same PDF. Caller must
    verify document/representation binding. MinerU page_idx is zero-based; block references retain
    its page-local index. Publisher outlines are evidence, not independently verified ground truth.
    """
    for digest in [document_sha256, representation_sha256]:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Source and representation SHA-256 are required")
    blocks = []
    seen_pages = set()
    for page in parsed["pages"]:
        page_no = page["page_idx"] + 1
        if page_no in seen_pages:
            raise ValueError("Duplicate physical page")
        seen_pages.add(page_no)
        seen_indices = set()
        for block in page.get("blocks", []):
            index = block["index"]
            if index in seen_indices:
                raise ValueError("Duplicate block index within page")
            seen_indices.add(index)
            blocks.append(
                {
                    "ref": f"p{page_no}:b{index}",
                    "page": page_no,
                    "index": index,
                    "type": block["type"],
                    "text": block_text(block.get("content")),
                    "bbox": block.get("bbox"),
                    "parser_level": block.get("level"),
                }
            )
    if [p["page_idx"] for p in parsed["pages"]] != sorted(p["page_idx"] for p in parsed["pages"]):
        raise ValueError("Pages must be in source order")
    positions = {b["ref"]: i for i, b in enumerate(blocks)}
    headings = [b for b in blocks if b["type"] in TITLE_TYPES]
    nodes = []
    by_anchor = {}
    consumed = set()
    outline_stack = []
    identity = f"{document_sha256}:{representation_sha256}"

    def node_id(key):
        return "section:" + hashlib.sha256(f"{identity}:{key}".encode()).hexdigest()

    for ordinal, (level, title, page_no) in enumerate(outline):
        if level < 1 or page_no < 1:
            raise ValueError("Outline levels/pages must be positive")
        while outline_stack and outline_stack[-1]["level"] >= level:
            outline_stack.pop()
        parent = outline_stack[-1] if outline_stack else None
        _, core = numbered_title(title)
        parts = core.split(":", 1)
        repeated_subtitle = len(parts) == 2 and normalized(parts[0]) == normalized(parts[1])
        if repeated_subtitle:
            core = parts[0]
        target = normalized(core)
        matches = []
        candidates = [h for h in headings if h["page"] == page_no and h["ref"] not in consumed]
        for i, _heading in enumerate(candidates):
            # Only adjacent source blocks can form a split chapter number/title.
            joined = []
            for following in candidates[i : i + 3]:
                if joined and positions[following["ref"]] != positions[joined[-1]["ref"]] + 1:
                    break
                joined.append(following)
                _, actual_core = numbered_title(" ".join(h["text"] for h in joined))
                if len(target) >= 5 and normalized(actual_core) == target:
                    matches.append(list(joined))
                    break
        # Prefer the earlier split-number anchor when it shares the same title block.
        unique = {tuple(x["ref"] for x in m): m for m in matches}
        maximal = [
            m
            for m in unique.values()
            if not any(set(x["ref"] for x in m) < set(x["ref"] for x in n) for n in unique.values())
        ]
        match = maximal[0] if len(maximal) == 1 else None
        complete_parent = level == 1 or (
            parent is not None and parent["level"] == level - 1 and parent["status"] == "matched"
        )
        node = {
            "id": node_id(f"outline:{ordinal}"),
            "title": title,
            "level": level,
            "parent_id": parent["id"] if parent else None,
            "page": page_no,
            "anchor": match[0]["ref"] if match else None,
            "title_blocks": [h["ref"] for h in match] if match else [],
            "evidence": "pdf_outline_and_title" if match else "pdf_outline_only",
            "status": "matched" if match and complete_parent else "needs_review",
            "number": numbered_title(title)[0],
            "outline_repeated_subtitle": repeated_subtitle,
        }
        nodes.append(node)
        outline_stack.append(node)
        if match:
            by_anchor[node["anchor"]] = node
            consumed.update(node["title_blocks"])

    active = []
    owners = []
    unresolved = []
    uncertain = False
    last_node = None
    in_contents = False
    for block in blocks:
        ref = block["ref"]
        node = by_anchor.get(ref)
        if node:
            while active and active[-1]["level"] >= node["level"]:
                active.pop()
            active.append(node)
            last_node = node
            uncertain = node["status"] != "matched"
            in_contents = normalized(node["title"]) in {"contents", "tableofcontents"}
        elif ref in consumed:
            pass
        elif block["type"] in TITLE_TYPES and not in_contents:
            number, core = numbered_title(block["text"])
            if number:
                level = len(number)
                while active and active[-1]["level"] >= level:
                    active.pop()
                parent = active[-1] if active else None
                valid_parent = level == 1 or (
                    parent is not None
                    and tuple(parent.get("number") or ()) == number[:-1]
                    and parent["status"] in {"matched", "numbered_candidate"}
                )
                node = {
                    "id": node_id(ref),
                    "title": block["text"],
                    "level": level,
                    "parent_id": parent["id"] if valid_parent and parent else None,
                    "page": block["page"],
                    "anchor": ref,
                    "title_blocks": [ref],
                    "number": number,
                    "evidence": "explicit_numbering",
                    "status": "numbered_candidate" if valid_parent else "needs_review",
                }
                position = positions[ref]
                if not core and position + 1 < len(blocks):
                    following = blocks[position + 1]
                    if following["page"] == block["page"] and following["type"] in TITLE_TYPES:
                        node["title"] += " " + following["text"]
                        node["title_blocks"].append(following["ref"])
                        consumed.add(following["ref"])
                nodes.append(node)
                active.append(node)
                last_node = node
                uncertain = not valid_parent
            else:
                unresolved.append(
                    {
                        "ref": ref,
                        "text": block["text"],
                        "page": block["page"],
                        "parser_level": block["parser_level"],
                        "reason": "no_matching_outline_or_explicit_number",
                    }
                )
                uncertain = True
                active = []
        if block["type"] == "page_footnote":
            status = "unanchored_note"
            owner = None
        elif block["type"] in MARGINAL_TYPES:
            status = "marginal_content"
            owner = None
        else:
            owner = last_node["id"] if last_node and not uncertain else None
            status = "candidate" if owner else "unresolved"
        owners.append(
            {
                "ref": ref,
                "type": block["type"],
                "page": block["page"],
                "section_id": owner,
                "status": status,
                "context_hint_id": last_node["id"] if last_node else None,
            }
        )
    return {
        "schema": "section-candidates-v1",
        "document_sha256": document_sha256,
        "representation_sha256": representation_sha256,
        "scope": "Derived candidates, not a validated chapter tree or generated chunks",
        "nodes": nodes,
        "unresolved_headings": unresolved,
        "block_ownership": owners,
    }
