"""Validate documentation links and anchors without inspecting research assets."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[2]


class HtmlReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            self.ids.append(values["id"])
        if tag == "a" and values.get("name"):
            self.ids.append(values["name"])
        for attribute in ("href", "src"):
            if values.get(attribute):
                self.links.append(values[attribute])


def references(path: Path) -> tuple[list[str], list[str]]:
    source = path.read_text()
    html_refs = HtmlReferences()
    if path.suffix == ".html":
        html_refs.feed(source)
        return html_refs.ids, html_refs.links
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(source)
    for token in tokens:
        if token.type == "html_block":
            html_refs.feed(token.content)
        for child in token.children or []:
            if child.type == "html_inline":
                html_refs.feed(child.content)
    ids, links, counts = [], [], dict.fromkeys(html_refs.ids, 1)
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            text = tokens[index + 1].content
            base = re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")
            count = counts.get(base, 0)
            ids.append(base if not count else f"{base}-{count}")
            counts[base] = count + 1
        for child in token.children or []:
            for attribute in ("href", "src"):
                if child.attrGet(attribute):
                    links.append(child.attrGet(attribute))
    return ids + html_refs.ids, links + html_refs.links


def check(root: Path = ROOT) -> list[str]:
    errors = []
    paths = [root / "README.md", root / "AGENTS.md"]
    for directory in ("docs", "scripts"):
        paths.extend((root / directory).rglob("*.md"))
    paths.extend((root / "docs").rglob("*.html"))
    for name in (
        "data/README.md",
        "data/models/README.md",
        "runtime/README.md",
    ):
        if (root / name).exists():
            paths.append(root / name)
    cache = {path.resolve(): references(path) for path in paths}
    for path in paths:
        ids, links = cache[path.resolve()]
        if len(ids) != len(set(ids)):
            errors.append(f"{path.relative_to(root)}: duplicate anchor")
        for link in links:
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc:
                continue
            target = (
                (path.parent / unquote(parsed.path)).resolve() if parsed.path else path.resolve()
            )
            if not target.exists():
                errors.append(f"{path.relative_to(root)}: missing link {link}")
            elif parsed.fragment and target.suffix in {".md", ".html"}:
                if target not in cache:
                    cache[target] = references(target)
                if unquote(parsed.fragment) not in cache[target][0]:
                    errors.append(f"{path.relative_to(root)}: missing anchor {link}")
    return errors


if __name__ == "__main__":
    problems = check()
    if problems:
        raise SystemExit("\n".join(problems))
    print("Documentation links and anchors passed")
