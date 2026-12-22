"""Carry the workbench's CJK fallback into the isolated image of a saved plot."""

import base64
from functools import lru_cache
from io import BytesIO

from grammosaic.config import PROJECT_ROOT

FAMILY = "noto-serif-sc"
FONT_FILE = f"files/{FAMILY}-chinese-simplified-600-normal.woff"
FRONTEND_FONT = f"node_modules/@fontsource/{FAMILY}"
RELEASE_FONT = f"public/{FAMILY}"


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


def with_plot_font(svg: bytes) -> bytes:
    """Style a display copy of a generated SVG. No external requests or inline DOM."""
    opening, _, content = svg.partition(b">")
    if not opening.startswith(b"<svg "):
        return svg
    characters = tuple(sorted({
        ord(c) for c in svg.decode("utf-8")
        if "\u2e80" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff" or "\uff01" <= c <= "\uff60"
    }))
    if not characters:
        return svg
    frontend = PROJECT_ROOT / "frontend"
    for location in (RELEASE_FONT, FRONTEND_FONT):
        directory = frontend / location
        if (directory / FONT_FILE).is_file():
            break
    else:
        # Python-only deployments have no web fonts. Keep native font fallback.
        return svg
    font = _subset(directory, characters)
    if not font:
        return svg
    return (
        opening + b"><style>@font-face{font-family:ReportCJK;"
        b"src:url(data:font/woff;base64," + font + b") format('woff')}"
        b"text{font-family:Arial,'PingFang SC','Microsoft YaHei','Noto Sans CJK SC',"
        b"ReportCJK,sans-serif}</style>" + content
    )
