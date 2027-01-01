"""Carry the workbench's CJK fallback into the isolated image of a saved plot."""

import base64
import re
from functools import lru_cache
from io import BytesIO
from xml.parsers import expat

from grammosaic.config import PROJECT_ROOT

FAMILY = "noto-serif-sc"
FONT_FILE = f"files/{FAMILY}-chinese-simplified-600-normal.woff"
FRONTEND_FONT = f"node_modules/@fontsource/{FAMILY}"
RELEASE_FONT = f"public/{FAMILY}"
_SVG_PREFIX = re.compile(
    rb"(?:\xef\xbb\xbf)?(?:<\?xml\s+[^?<>]*\?>)?\s*(?=<svg[\s>])"
)


@lru_cache(maxsize=24)
def _subset(directory, characters):
    # Cache only the sorted set of code points, never a title or source table.
    from fontTools.subset import Options, Subsetter
    from fontTools.ttLib import TTFont

    with TTFont(directory / FONT_FILE, recalcTimestamp=False) as font:
        options = Options()
        options.layout_features = []
        options.name_IDs += [13, 14]
        builder = Subsetter(options=options)
        builder.populate(unicodes=characters)
        builder.subset(font)
        if not font.getBestCmap():
            return b""
        license_text = (directory / "LICENSE").read_text(encoding="utf-8")
        font["name"].setName(license_text, 13, 3, 1, 0x409)
        result = BytesIO()
        font.save(result)
        return base64.b64encode(result.getvalue())


def _font_face(svg):
    characters = tuple(sorted({
        ord(c) for c in svg.decode("utf-8")
        if "\u2e80" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff" or "\uff01" <= c <= "\uff60"
    }))
    if not characters:
        return b""
    frontend = PROJECT_ROOT / "frontend"
    for location in (RELEASE_FONT, FRONTEND_FONT):
        directory = frontend / location
        if (directory / FONT_FILE).is_file():
            break
    else:
        # Python-only deployments have no web fonts. Keep native font fallback.
        return b""
    font = _subset(directory, characters)
    if not font:
        return b""
    return (
        b"@font-face{font-family:ReportCJK;"
        b"src:url(data:font/woff;base64," + font + b") format('woff')}"
    )


def with_plot_font(svg: bytes) -> bytes:
    """Style a display copy of a generated SVG. No external requests or inline DOM."""
    opening, _, content = svg.partition(b">")
    if not opening.startswith(b"<svg ") or not (face := _font_face(svg)):
        return svg
    return (
        opening + b"><style>" + face +
        b"text{font-family:Arial,'PingFang SC','Microsoft YaHei','Noto Sans CJK SC',"
        b"ReportCJK,sans-serif}</style>" + content
    )


def with_artifact_font(svg: bytes) -> bytes:
    """Style only an isolated image copy. Leave authored Latin faces and text positions intact."""
    # XML writers often precede the root with a declaration. Keep it outside the
    # styled document body, including its optional BOM and separating newline.
    prefix = _SVG_PREFIX.match(svg)
    if not prefix or svg.isascii() or b"<!DOCTYPE" in svg:
        return svg
    encoding = re.search(rb"""encoding\s*=\s*["']([^"']+)""", prefix[0])
    if encoding and encoding[1].lower() not in {b"utf-8", b"utf8"}:
        return svg
    try:
        # Decline nonstandard XML and never expand a document type or resolve external resources.
        expat.ParserCreate("UTF-8").Parse(svg, True)
        if not (face := _font_face(svg)):
            return svg

        def style(match):
            element = match[0]
            lower = element.lower()
            if b"font-family" not in lower or b"@font-face" in lower:
                return element
            # A generic family such as system-ui can terminate fallback. The subset
            # only has CJK glyphs, so Western text keeps the author's own font list.
            return re.sub(
                rb"""(?<![\w-])font-family\s*(?::\s*|=\s*["'])""",
                rb"\g<0>ReportCJK,", element, flags=re.I,
            )

        styled = re.sub(rb"<style\b[^>]*>[^<]*</style>|<[^>]+>", style, svg[prefix.end():])
        opening, _, rest = styled.partition(b">")
        display = (
            prefix[0] + opening + b"><style>" + face +
            b":where(svg:not([font-family])){font-family:ReportCJK,serif}</style>" + rest
        )
        # The simple insertion above cannot handle e.g. ">" inside a root attribute.
        expat.ParserCreate("UTF-8").Parse(display, True)
        return display
    except Exception:
        # An optional display enhancement must never prevent viewing a saved artifact.
        return svg
