"""Typeset an authored argument, keeping literal language data out of Markdown."""

from html import escape
from unicodedata import east_asian_width

from markdown_it import MarkdownIt

# Blocks and illustrations come only from explicit, validated selections. Never
# load images mentioned in prose, including when opening an exported edition.
_PROSE = MarkdownIt("commonmark", {"html": False}).disable("image")


def article_header(draft, created, *, limits, calculations, bibliography):
    links = [
        f'<a href="#{escape(path)}" class="level-{block.level}">{escape(block.title)}</a>'
        for path, block in draft.located_blocks()
        if block.kind == "heading"
    ]
    if draft.blocks[0].kind != "heading":
        links.insert(0, f'<a href="#{escape(draft.blocks[0].id)}">正文</a>')
    if limits:
        links.append('<a href="#research-limitations">研究限制</a>')
    if calculations:
        links.append('<a href="#calculation-sources">计算清单</a>')
    if bibliography:
        links.append('<a href="#research-sources">文献与来源</a>')
    return (
        '<header><p class="report-eyebrow">Grammosaic 研究报告</p>'
        f'<h1 id="title">{escape(draft.title)}</h1>'
        f'<p class="report-meta">{escape(created)}</p></header>'
        '<nav aria-label="报告目录">' + "".join(links) + "</nav>"
    )


def _translation(item):
    if not item.translation:
        return ""
    return (
        '<p class="translation"><small>译文</small>　'
        f'<span class="verbatim" dir="auto">{escape(item.translation)}</span></p>'
    )


def _example(item, number):
    pairs = " ".join(
        '<span class="gloss-pair">'
        f'<span class="form" dir="auto">{escape(pair.form)}</span>\n'
        f'<span class="gloss" dir="auto">{escape(pair.gloss)}</span></span>'
        for pair in item.glosses
    )
    note = ""
    if item.transcription_note:
        note = (
            '<p class="transcription-note"><small>转写说明</small>　'
            f'<span class="verbatim">{escape(item.transcription_note)}</span></p>'
        )
    alignment = (
        f'<div class="glosses verbatim" aria-label="分词与逐词译注">{pairs}</div>' if pairs else ""
    )
    return (
        '<div class="report-example">'
        f'<p><strong class="verbatim">例 {number}　{escape(item.language)}</strong></p>'
        f'<p class="verbatim original" dir="auto">{escape(item.text)}</p>'
        + alignment
        + _translation(item)
        + note
        + "</div>"
    )


def _table(item, number):
    heads = "".join(f'<th scope="col">{escape(col)}</th>' for col in item.columns)
    rows = "".join(
        "<tr>" + "".join(f'<td dir="auto">{escape(cell)}</td>' for cell in row) + "</tr>"
        for row in item.rows
    )
    return (
        '<div class="table-scroll"><table class="report-table verbatim">'
        f'<caption class="verbatim">表 {number}　{escape(item.text)}</caption>'
        f"<thead><tr>{heads}</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def claim_body(claim, number):
    kind = getattr(claim, "kind", None)
    if kind == "table":
        return _table(claim, number)
    if kind == "quotation":
        body = (
            '<blockquote class="report-quotation">'
            f'<p class="verbatim original" dir="auto">{escape(claim.text)}</p>'
            "</blockquote>" + _translation(claim)
        )
    elif kind == "example":
        body = _example(claim, number)
    else:
        return _PROSE.renderInline(claim.text)
    return body + (
        '<span class="locator"><small>出处</small>　'
        f'<span class="verbatim">{escape(claim.locator)}</span></span>'
    )


def _separator(left, right):
    if left.isspace() or right.isspace() or east_asian_width(left) in {"W", "F"}:
        return ""
    return " "


def paragraph_html(block, render_claim):
    """Keep each citation with its sentence, never put a reading table in a p."""
    sentences, readings = [], []
    for index, claim in enumerate(block.claims):
        if index:
            sentences.append(_separator(block.claims[index - 1].text[-1], claim.text[0]))
        body, reading = render_claim(claim)
        path = escape(claim.id)
        details = ""
        if reading:
            anchor = f"report-reading-{path}"
            details = f' aria-details="{anchor}"'
            label = ""
            if len(block.claims) > 1:
                label = f"依据 {len(readings) + 1}"
                body += f' <a href="#{anchor}" class="reading-call">〔{label}〕</a>'
                label = f'<span class="reading-label">{label}</span>'
            readings.append(f'<div class="claim-reading" id="{anchor}">{label}{reading}</div>')
        sentences.append(f'<span class="report-claim" id="{path}"{details}>{body}</span>')
    return (
        f'<p class="report-paragraph" id="{escape(block.id)}">'
        + "".join(sentences)
        + "</p>"
        + "".join(readings)
    )
