"""Use the same Markdown dialect for reading citations and rendering reports."""

from functools import cache
from urllib.parse import unquote


@cache
def _parser():
    from markdown_it import MarkdownIt

    return MarkdownIt("commonmark", {"html": False}).enable("table")


def render_prose(text: str) -> str:
    return _parser().render(text)


def reply_citations(text):
    """Read each rendered Markdown link and its caption, excluding code examples."""
    for block in _parser().parse(text):
        caption = []
        href = None
        for token in block.children or ():
            if token.type == "link_open":
                href = unquote(token.attrGet("href") or "")
                caption = []
            elif token.type == "link_close" and href is not None:
                yield href, "".join(caption).strip()
                href = None
            elif href is not None:
                caption.append(" " if token.type in {"softbreak", "hardbreak"} else token.content)
