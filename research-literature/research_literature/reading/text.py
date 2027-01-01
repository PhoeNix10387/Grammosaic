"""Source text and reading budgets shared by readers and offline preparation."""

import hashlib
import html
import json
import math
import re
from html.parser import HTMLParser


def numbered_prefix(unit):
    """A literal opening label, which might mark an example or a list item."""
    if unit.get("kind") in {"table", "code", "text"}:
        match = re.match(r"^(\(\d+[a-z]?\)|Example \d+)\s+", unit.get("text", "").strip(), re.I)
        if match:
            return match[1]
    return None


def digest(value):
    data = (
        value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    )
    return hashlib.sha256(data.encode()).hexdigest()


def budget(text):
    # Latin strings are roughly four characters/unit; other scripts and punctuation count singly.
    return sum(
        max(1, math.ceil(len(t) / 4)) if t.isascii() and t.isalnum() else len(t)
        for t in re.findall(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]", text)
    )


class PlainTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"}:
            self.parts.append(" | ")
        elif tag == "tr":
            self.parts.append("\n")


def search_view(text):
    if "<table" not in text.lower():
        return text
    parser = PlainTable()
    parser.feed(text)
    return html.unescape("".join(parser.parts))


def content_segments(value, path="content"):
    if isinstance(value, str):
        if value:
            yield path, value
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from content_segments(child, f"{path}/{i}")
    elif isinstance(value, dict) and "content" in value:
        yield from content_segments(value["content"], f"{path}/content")
