"""Read saved report prose without feeding rendering markup back to the model."""

import csv
import re
from html.parser import HTMLParser
from io import StringIO


class _Literal(str):
    """Language data and formatted rows whose whitespace carries information."""


class _Text(list):
    """Collect the same tabular reading in the body and in a figure's own details."""

    def __init__(self):
        super().__init__()
        self.cells = []
        self.cell_start = None

    def start_cell(self):
        self.cell_start = len(self)

    def end_cell(self):
        if self.cell_start is not None:
            self.cells.append("".join(self[self.cell_start:]))
            del self[self.cell_start:]
            self.cell_start = None

    def end_row(self):
        if self.cells:
            # Quote tabs and line breaks inside a cell. Even a wholly empty row
            # has a known width and must remain in its original position.
            stream = StringIO(newline="")
            csv.writer(stream, delimiter="\t").writerow(self.cells)
            self.append(_Literal(stream.getvalue().removesuffix("\r\n")))
            self.cells.clear()

    def data(self, text, *, literal=False):
        # Layout whitespace between inline elements is not a paragraph break.
        if self.cell_start is not None:
            self.append(text)
        elif literal:
            self.append(_Literal(text))
        else:
            self.append(" " if text.isspace() else text)

    def reading(self):
        lines = []
        line = []
        separator = ""
        for part in self:
            if isinstance(part, _Literal):
                text = part
            elif part == "\n":
                if line:
                    lines.append("".join(line))
                    line.clear()
                separator = ""
                continue
            elif part == "\t":
                separator = "\t"
                continue
            else:
                if part[:1].isspace() and not separator:
                    separator = " "
                text = " ".join(part.split())
                if not text:
                    continue
            if line:
                line.append(separator)
            line.append(text)
            separator = " " if not isinstance(part, _Literal) and part[-1].isspace() else ""
        if line:
            lines.append("".join(line))
        return "\n".join(lines)


class _ReportText(HTMLParser):
    def __init__(self, *, include_details=False):
        super().__init__(convert_charrefs=True)
        self.parts = _Text()
        self.literal = None
        self.hidden = []
        self.include_details = include_details
        self.details = []
        self.summary_depths = []
        self.last_image = None
        self.figure_caption = None

    def handle_starttag(self, tag, attrs):
        if tag == "details":
            # Check the exact published quantities even when the workbench
            # folds their typography. Optional source tables remain opt-in.
            fields = dict(attrs)
            self.details.append(
                "open" in fields or "reading-check" in (fields.get("class") or "").split()
            )
        if tag == "summary":
            self.summary_depths.append(len(self.details))
        if self._folded():
            return
        values = dict(attrs)
        if (
            tag in {"head", "script", "style", "svg"}
            or (tag == "span" and "hidden" in values)
            or (tag == "a" and "citation-return" in values.get("class", "").split())
        ):
            if tag == "svg" and not self.hidden:
                label = dict(attrs).get("aria-label")
                if label:
                    self.parts.extend(["\n", label, "\n"])
            self.hidden.append(tag)
        if self.hidden:
            return
        classes = values.get("class", "").split()
        if tag in {"p", "span", "strong", "caption"} and (
            "verbatim" in classes or "form" in classes or "gloss" in classes
        ):
            self.literal = tag
        if tag == "figcaption" and self.last_image is not None:
            self.figure_caption = len(self.parts)
        if tag in {
            "p",
            "div",
            "section",
            "article",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "li",
            "tr",
            "summary",
            "figcaption",
            "br",
        }:
            self.parts.append("\n")
        if tag == "span" and "gloss-pair" in classes:
            self.parts.append("\t")
        if tag == "span" and "gloss" in classes:
            self.parts.append(" / ")
        if tag in {"td", "th"}:
            self.parts.start_cell()
        if tag in {"dd", "small"}:
            self.parts.append("\t")
        if tag == "img" and dict(attrs).get("alt"):
            self.last_image = len(self.parts) + 1
            self.parts.extend(["\n", dict(attrs)["alt"], "\n"])

    def _folded(self):
        return not self.include_details and any(
            not opened and depth not in self.summary_depths
            for depth, opened in enumerate(self.details, start=1)
        )

    def handle_endtag(self, tag):
        if tag == "details":
            if self.details:
                self.details.pop()
            return
        if tag == "summary":
            if self.summary_depths:
                self.summary_depths.pop()
            self.parts.append("\n")
            return
        if self._folded():
            return
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag == self.literal:
            self.literal = None
        if tag in {"td", "th"}:
            self.parts.end_cell()
        if tag == "tr":
            self.parts.end_row()
        if tag == "figcaption" and self.figure_caption is not None:
            # A chart uses its visible caption as the image fallback too.
            if (
                self.last_image is not None
                and self.last_image + 2 == self.figure_caption
                and "".join(self.parts[self.figure_caption:]).strip() == self.parts[self.last_image]
            ):
                self.parts[self.last_image] = ""
            self.figure_caption = None
        if tag == "figure":
            self.last_image = None
        if tag in {
            "p",
            "div",
            "section",
            "article",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "li",
            "tr",
            "summary",
            "figcaption",
        }:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden and not self._folded():
            self.parts.data(data, literal=self.literal is not None)


def report_body(html, *, include_details=False):
    """Read rendered prose/table cells; folded details require include_details=True.

    Figure labels and numerical support are available through report_figures;
    geometry and styling require the original rendered HTML.
    This is a textual reading of the saved document, not a generated summary.
    """
    parser = _ReportText(include_details=include_details)
    parser.feed(html)
    parser.close()
    return parser.parts.reading()


class _ReportLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_sources = False
        self.in_return_link = False
        self.entry = None
        self.sources = []
        self.downloads = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("download") and (attrs.get("href") or "").startswith("data:"):
            # Keep repeated names in document order. A plot extract and the
            # original member list can have the same name and different rows.
            self.downloads.append(attrs["download"])
        if tag == "section" and attrs.get("id") == "research-sources":
            self.in_sources = True
        if not self.in_sources:
            return
        if tag == "li" and attrs.get("id", "").startswith("report-source-"):
            self.entry = {"anchor": attrs["id"], "text": [], "urls": []}
        if tag == "a" and self.entry is not None:
            self.in_return_link = "citation-return" in attrs.get("class", "").split()
            href = attrs.get("href", "")
            if href.startswith(("https://", "http://")) and href not in self.entry["urls"]:
                self.entry["urls"].append(href)

    def handle_data(self, data):
        if self.entry is not None and not self.in_return_link:
            self.entry["text"].append(data)

    def handle_endtag(self, tag):
        if tag == "a":
            self.in_return_link = False
        if tag == "li" and self.entry is not None:
            self.entry["text"] = " ".join("".join(self.entry["text"]).split())
            self.sources.append(self.entry)
            self.entry = None
        if tag == "section":
            self.in_sources = False


def report_links(html):
    """Distinguish rendered sources and the actual downloads in this original edition."""
    parser = _ReportLinks()
    parser.feed(html)
    parser.close()
    return {"source_links": parser.sources, "embedded_downloads": parser.downloads}


class _FigureText(HTMLParser):
    """Extract saved figure language, never SVG geometry or embedded file bytes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.figures = []
        self.current = None
        self.stack = []
        self.hidden = 0
        self.outer_details = []
        self.descriptions = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.current is None and tag == "details":
            self.outer_details.append("open" in attrs)
        if tag == "figure" and self.current is None and all(self.outer_details):
            anchor = attrs.get("aria-describedby")
            position = attrs.get("id")
            if anchor and anchor.startswith("figure-reading-"):
                self.descriptions[len(self.figures)] = anchor
                position = anchor.removeprefix("figure-reading-")
            self.current = {
                "figure_id": position or f"figure-{len(self.figures) + 1}",
                "position": len(self.figures) + 1,
                "captions": [],
                "accessible_descriptions": [],
                "svg_text": [],
                "text": _Text(),
                "saved_data_references": [],
            }
        if self.current is None:
            return
        if tag in {"script", "style"}:
            self.hidden += 1
        self.stack.append(tag)
        label = attrs.get("aria-label") or (attrs.get("alt") if tag == "img" else None)
        if label and not self.hidden:
            self.current["accessible_descriptions"].append(label)
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.current["saved_data_references"].append(attrs["href"])
        if tag in {"p", "tr", "summary", "figcaption", "h5", "text", "title", "desc"}:
            self.current["text"].append("\n")
        if tag in {"td", "th"}:
            self.current["text"].start_cell()
        if tag in {"img", "br", "hr", "input", "meta", "link", "source", "wbr"}:
            self.stack.pop()

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in {"img", "br", "hr", "input", "meta", "link", "source", "wbr"}:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.current is None or self.hidden:
            return
        # Only the linguistic content of SVG is reading evidence.
        if "svg" in self.stack and not any(t in self.stack for t in ("text", "title", "desc")):
            return
        self.current["text"].data(data)
        if "figcaption" in self.stack:
            self.current["captions"].append(data)
        if "svg" in self.stack:
            key = (
                "accessible_descriptions"
                if any(t in self.stack for t in ("title", "desc"))
                else "svg_text"
            )
            self.current[key].append(data)

    def handle_endtag(self, tag):
        if self.current is None:
            if tag == "details" and self.outer_details:
                self.outer_details.pop()
            return
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1
        if tag in self.stack:
            del self.stack[len(self.stack) - 1 - self.stack[::-1].index(tag) :]
        if tag in {"td", "th"}:
            self.current["text"].end_cell()
        if tag == "tr":
            self.current["text"].end_row()
        if tag in {"p", "tr", "summary", "figcaption", "h5", "text", "title", "desc"}:
            self.current["text"].append("\n")
        if tag == "figure":
            for key in ("captions", "accessible_descriptions", "svg_text"):
                self.current[key] = list(
                    dict.fromkeys(part.strip() for part in self.current[key] if part.strip())
                )
            self.current["text"] = self.current["text"].reading()
            self.figures.append(self.current)
            self.current = None
            self.stack = []


def report_figures(html):
    """Read figure text and figure-local numerical support from the saved HTML.

    This includes the figure's own folded numerical tables, but not unrelated
    report appendices or figures inside closed report-level details.
    Text does not establish geometry, overlap or legibility;
    those require inspecting the original rendered HTML.
    """
    parser = _FigureText()
    parser.feed(html)
    parser.close()
    if parser.descriptions:
        _attach_figure_readings(html, parser)
    return parser.figures


def _attach_figure_readings(html, parser):
    """Follow only figure-local comparisons and shared report conditions.

    Do not follow arbitrary links (e.g. a bibliography or a raw attachment).
    Underlying chart data remain available through the figure itself.
    """
    from bs4 import BeautifulSoup

    document = BeautifulSoup(html, "html.parser")
    blocks = {
        block["id"]: block
        for block in document.select(
            "div.figure-reading[id], div.judgment-basis[id], div[id^=report-comparison-]"
        )
        if not block.find_parent(["details", "template", "script", "style"])
        and not block.has_attr("hidden")
        and not block.find_parent(hidden=True)
    }
    for position, anchor in parser.descriptions.items():
        if (reading := blocks.get(anchor)) is None or position >= len(parser.figures):
            continue
        targets = dict.fromkeys(
            link["data-report-target"]
            for link in reading.select(".basis-links [data-report-target]")
        )
        parts = [report_body(str(reading))]
        for target in targets:
            if target.startswith(("report-basis-", "report-comparison-")) and target in blocks:
                parts.append(report_body(str(blocks[target])))
        figure = parser.figures[position]
        history = reading.find_previous_sibling("p", class_="past-judgment")
        preface = report_body(str(history)) if history else ""
        figure["text"] = "\n".join(filter(None, [preface, figure["text"], *parts]))


def revision_reading(value):
    """Return authored paths once, without figures, repeated records or markup."""
    from grammosaic.research.report_content import located_blocks

    doc = value.get("narrative") or {}
    output = {k: v for k, v in value.items() if k not in {
        "records", "closure_record_id", "html", "narrative",
    } and v is not None}
    if not doc:
        return output
    authored = {"title": {"text": doc["title"]}}
    affected = set(output.get("evidence_updates") or {})
    affected.update(item["claim_path"] for item in (output.get("judgment_updates") or {}).values())
    shared = {}
    for block_id, block in located_blocks(doc):
        grouped = block["kind"] == "paragraph"
        for part in block["claims"] if grouped else (block,):
            path = part["id"]
            authored[path] = {
                k: v for k, v in part.items()
                if v and k not in {"id", "citation_issues", "citation_status"}
            }
            if grouped:
                authored[path]["paragraph"] = block_id
            for field in ("result_refs", "source_refs", "evidence_refs"):
                for ref in part.get(field, ()):
                    shared.setdefault(ref, set()).add(path)
    for citation in output.get("judgment_citations", ()):
        key = citation["record_id"], citation.get("question_id")
        shared.setdefault(key, set()).add(citation["claim_path"])
    related = set()
    for paths in shared.values():
        if paths & affected:
            related.update(paths - affected)
    output["passages"] = authored
    if affected:
        output["review_paths"] = sorted(affected)
    if related:
        output["shared_evidence_paths"] = sorted(related)
    output["reading_note"] = (
        "Paths identify editable prose and captions. Shared evidence suggests places to check, "
        "not a change of judgment. Check headings, conclusions and other restatements too. "
        "Omitted citations survive local edits. For rendered checks read body."
    )
    return output


# Limit substitution to the quoted download and image attributes emitted by
# code_reports. A printed data URL or an example in the prose is still evidence.
_EMBED = re.compile(
    r"""(\s(?:href|src)=["']data:[^"'<>\s,]*;base64,)([A-Za-z0-9+/]+=*)(?=["'])"""
)


def _markup_feedback(result, value):
    html = value.get("html")
    if not html or not result.get("result_ref"):
        return result
    markup, count = _EMBED.subn(
        lambda m: f"{m[1]}[embedded: {len(m[2])} base64 characters]", html
    )
    if not count:
        return result
    view = {k: v for k, v in value.items() if k != "html"}
    view.update(
        markup=markup,
        reading_note=(
            "Base64 image and download payloads are shown by length. Inspect their source "
            "artifacts for content. Use original_html only if exact encoded markup is needed."
        ),
        original_html={
            "tool": "evidence.result",
            "arguments": {"result_ref": result["result_ref"] + "#/data/value/html"},
        },
    )
    return {
        **result, "projection": "report_markup", "data": {**result["data"], "value": view}
    }


def report_feedback(result, value, *, value_ref=None):
    """Project the requested report reading and expose its available detail reads."""
    reading = result.get("input", {}).get("reading", "body")
    if reading == "html":
        return _markup_feedback(result, value)
    if reading in {"figures", "draft", "revision", "details", "audit", "trace"}:
        return result

    summary = {
        key: part
        for key, part in value.items()
        if key
        not in {"html", "narrative", "records", "results", "materials", "closure_record_id"}
    }
    if "html" in value:
        summary["body"] = report_body(value["html"])
        summary.update(report_links(value["html"]))
    summary["original_html"] = (
        {
            "tool": "evidence.result",
            "arguments": {
                "result_ref": (value_ref or result["result_ref"] + "#/data/value") + "/html"
            },
        }
        if "html" in value
        else {
            "tool": "workspace.report.read",
            "arguments": {"report_id": value["id"], "reading": "html"},
        }
    )
    for field, mode in (
        ("figures_read", "figures"),
        ("draft_read", "draft"),
        ("details_read", "details"),
    ):
        summary[field] = {
            "tool": "workspace.report.read",
            "arguments": {"report_id": value["id"], "reading": mode},
        }
    if "body" not in summary:
        summary["body_read"] = {
            "tool": "workspace.report.read",
            "arguments": {"report_id": value["id"], "reading": "body"},
        }
    if result.get("tool") == "workspace.reference":
        summary["reading_note"] = (
            "Read and cite this selected edition unless the researcher specifies another. "
            "The previous_id points to an earlier edition. Label editions separately if comparing."
        )
    else:
        summary["reading_note"] = (
            "Body includes visible prose, tables, captions and folded summaries. "
            "Details_read expands text and permitted records. Figures_read supplies labels "
            "and supporting values, not visual geometry. Draft_read is for editing."
        )
    if "body_read" in summary:
        summary["reading_note"] += " Use body_read for the unread rendered text."
    return {**result, "data": {"value": summary}, "projection": "saved_report_overview"}
