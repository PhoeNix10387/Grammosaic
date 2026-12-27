"""Validate documentation links and anchors without inspecting research assets."""

from __future__ import annotations

import argparse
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


def current_documents(root: Path) -> list[Path]:
    paths = [root / "README.md"]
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
    # A source checkout contains four sibling projects. Limit discovery to their
    # authored documentation; original data and installed libraries may be very large.
    outer = root.parent
    projects = ("research-data", "research-literature", "research-methods")
    four_projects = all((outer / name / "pyproject.toml").is_file() for name in projects)
    paths.append((outer if four_projects else root) / "AGENTS.md")
    if four_projects:
        paths.append(outer / "README.md")
        for name in projects:
            project = outer / name
            paths.append(project / "README.md")
            paths.extend((project / "docs").rglob("*.md"))
        for section in ("databases", "associations"):
            paths.extend((outer / "research-data" / section).glob("*/README.md"))
    return paths


def check(root: Path = ROOT, *, records: bool = False) -> list[str]:
    outer = root.parent
    if records:
        directory = root / "runtime/development/project-records"
        if not directory.is_dir():
            return ["Local verification records are not installed"]
        paths = sorted(directory.rglob("*.md"))
    else:
        paths = current_documents(root)
    errors = []
    missing = [path for path in paths if not path.is_file()]
    errors.extend(f"{path.relative_to(outer)}: missing entry" for path in missing)
    paths = [path for path in paths if path.is_file()]
    cache = {path.resolve(): references(path) for path in paths}
    for path in paths:
        ids, links = cache[path.resolve()]
        if len(ids) != len(set(ids)):
            errors.append(f"{path.relative_to(outer)}: duplicate anchor")
        for link in links:
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc:
                continue
            target = (
                (path.parent / unquote(parsed.path)).resolve() if parsed.path else path.resolve()
            )
            if not target.exists():
                errors.append(f"{path.relative_to(outer)}: missing link {link}")
            elif parsed.fragment and target.suffix in {".md", ".html"}:
                if target not in cache:
                    cache[target] = references(target)
                if unquote(parsed.fragment) not in cache[target][0]:
                    errors.append(f"{path.relative_to(outer)}: missing anchor {link}")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--records", action="store_true", help="Check local historical records only"
    )
    options = parser.parse_args()
    problems = check(records=options.records)
    if problems:
        raise SystemExit("\n".join(problems))
    print("Documentation links and anchors passed")
