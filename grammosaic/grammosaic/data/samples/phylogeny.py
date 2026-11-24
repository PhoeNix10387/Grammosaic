"""Fixed EDGE/Nexus parsing and topology, independent of model readiness."""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_GLOTTOCODE = re.compile(r"^[a-z0-9]{4}[0-9]{4}", re.IGNORECASE)


class TreeError(RuntimeError):
    pass


@dataclass(slots=True)
class _TreeNode:
    label: str | None
    length: float
    children: list[_TreeNode]


@dataclass(frozen=True, slots=True)
class _Tree:
    paths: dict[str, tuple[tuple[int, float], ...]]
    depths: dict[str, float]


def _extract_glottocode(value: object) -> str | None:
    match = _GLOTTOCODE.match(str(value or "").strip().lower())
    return match.group(0) if match else None


def _strip_comments(text: str) -> str:
    output: list[str] = []
    depth = 0
    for char in text:
        if depth:
            if char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
        elif char == "[":
            depth = 1
        else:
            output.append(char)
    return "".join(output)


def _skip_space(text: str, position: int) -> int:
    while position < len(text) and text[position].isspace():
        position += 1
    return position


def _parse_label(text: str, position: int) -> tuple[str | None, int]:
    position = _skip_space(text, position)
    start = position
    while position < len(text) and text[position] not in ":,);":
        position += 1
    label = text[start:position].strip()
    return label or None, position


def _parse_length(text: str, position: int) -> tuple[float, int]:
    position = _skip_space(text, position)
    if position >= len(text) or text[position] != ":":
        return 0.0, position
    position += 1
    start = position
    while position < len(text) and text[position] not in ",);":
        position += 1
    raw = text[start:position].strip()
    return (float(raw) if raw else 0.0), position


def _parse_subtree(text: str, position: int) -> tuple[_TreeNode, int]:
    position = _skip_space(text, position)
    if position >= len(text):
        raise TreeError("Unexpected end of EDGE tree")
    if text[position] == "(":
        position += 1
        children = []
        while True:
            child, position = _parse_subtree(text, position)
            children.append(child)
            position = _skip_space(text, position)
            if text[position] == ",":
                position += 1
                continue
            if text[position] == ")":
                position += 1
                break
            raise TreeError("Invalid EDGE tree")
        label, position = _parse_label(text, position)
        length, position = _parse_length(text, position)
        return _TreeNode(label, length, children), position
    label, position = _parse_label(text, position)
    if label is None:
        raise TreeError("EDGE leaf has no label")
    length, position = _parse_length(text, position)
    return _TreeNode(label, length, []), position


@lru_cache(maxsize=2)
def _load_tree(path: str, content_identity: str | None = None) -> _Tree:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    translate_start = text.lower().find("translate")
    tree_match = re.search(r";\s*tree\s+[^=]+=", text[translate_start:], re.IGNORECASE)
    if translate_start < 0 or tree_match is None:
        raise TreeError("EDGE tree is missing its Translate block")
    tree_start = translate_start + tree_match.start()
    labels = {}
    for line in text[translate_start:tree_start].splitlines():
        value = line.strip().rstrip(",;")
        match = re.match(r"(\S+)\s+(.+)$", value)
        if match and value.lower() != "translate":
            labels[match.group(1)] = match.group(2).strip().strip("'\"")
    newick = _strip_comments(text[translate_start + tree_match.end() :])
    newick = newick[: newick.find(";")].strip()
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))
    root, _position = _parse_subtree(newick, 0)
    paths: dict[str, tuple[tuple[int, float], ...]] = {}
    depths: dict[str, float] = {}

    def visit(node: _TreeNode, depth: float, ancestors: tuple[tuple[int, float], ...]) -> None:
        current = (*ancestors, (id(node), depth))
        if not node.children:
            code = _extract_glottocode(labels.get(str(node.label), node.label))
            if code and code not in paths:
                paths[code] = current
                depths[code] = depth
            return
        for child in node.children:
            visit(child, depth + child.length, current)

    visit(root, 0.0, ())
    return _Tree(paths, depths)


def tree_identity(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
