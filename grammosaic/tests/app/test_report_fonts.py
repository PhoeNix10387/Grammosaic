import base64
import hashlib
import re
from io import BytesIO

import pytest
from fontTools.ttLib import TTFont

from grammosaic.app import report_fonts
from grammosaic.app.code_reports import render_saved_artifact
from tests.fixtures.knowledge import run
from tests.fixtures.knowledge import study as study

PLOT = '<svg xmlns="http://www.w3.org/2000/svg"><text>陶器</text></svg>'.encode()


def test_missing_web_assets_and_latin_only_charts_keep_original_bytes(tmp_path, monkeypatch):
    western = PLOT.replace("陶器".encode(), b"Croatian")
    assert report_fonts.with_plot_font(western) == western
    monkeypatch.setattr(report_fonts, "PROJECT_ROOT", tmp_path)
    assert report_fonts.with_plot_font(PLOT) == PLOT


def test_user_svg_stays_an_isolated_image_without_font_processing(monkeypatch):
    monkeypatch.setattr(report_fonts, "with_plot_font", lambda *_: pytest.fail("Unexpected SVG"))
    data = base64.b64encode(PLOT).decode()
    item = {"media_type": "image/svg+xml", "name": "chart.svg", "content_base64": data}
    html = render_saved_artifact(item)
    assert "<svg" not in html and "data:image/svg+xml;base64," + data in html


def test_display_copy_embeds_only_plot_glyphs_and_retains_license():
    assets = report_fonts.PROJECT_ROOT / "frontend" / report_fonts.FRONTEND_FONT
    if not (assets / report_fonts.FONT_FILE).exists():
        pytest.skip("Install the frontend packages to verify fonts")
    data = base64.b64encode(PLOT).decode()
    item = {
        "media_type": "image/svg+xml", "content_base64": data, "name": "map.svg",
        "visualization_key": "map",
    }
    html = render_saved_artifact(item)
    assert item["content_base64"] == data and "<svg" not in html
    display = base64.b64decode(re.search(r'data:image/svg\+xml;base64,([^"]+)', html)[1])
    assert display == report_fonts.with_plot_font(PLOT)
    woff = base64.b64decode(re.search(rb"data:font/woff;base64,([^)]+)", display)[1])
    with TTFont(BytesIO(woff)) as font:
        assert set(font.getBestCmap()) == set(map(ord, "陶器"))
        assert "SIL Open Font License" in font["name"].getDebugName(13)


def test_code_svg_fallback_never_breaks_the_original(monkeypatch):
    for svg in (
        PLOT.replace("陶器".encode(), b"English"),
        PLOT.replace(b"</text>", b""),
        PLOT.replace(b"</text>", b"\xff</text>"),
        PLOT.replace(b"<svg ", b'<svg data-compare="a > b" '),
        b"<?xml version='1.0' encoding='iso-8859-1'?>" + PLOT,
        b"<?xml version='1.0'?><!DOCTYPE svg>" + PLOT,
        b"<?xml version='1.0'?><?xml-stylesheet href='other.css'?>" + PLOT,
    ):
        assert report_fonts.with_artifact_font(svg) == svg

    def unavailable(*args):
        raise ValueError("unsupported font")

    monkeypatch.setattr(report_fonts, "_subset", unavailable)
    assert report_fonts.with_artifact_font(PLOT) == PLOT


@pytest.mark.parametrize("prefix", [
    b"",
    b"<?xml version='1.0'?>",
    b"\xef\xbb\xbf<?xml version='1.0' encoding='utf-8'?>\r\n",
])
def test_code_svg_preview_and_report_share_a_display_copy_only(study, prefix):
    assets = report_fonts.PROJECT_ROOT / "frontend" / report_fonts.FRONTEND_FONT
    if not (assets / report_fonts.FONT_FILE).exists():
        pytest.skip("Install the frontend packages to verify fonts")
    svg = prefix + (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<style>text{font-family:system-ui,sans-serif;fill:red}</style>'
        '<text x="20">语序 81A</text><text style="font-family:monospace">ABC</text>'
        '<text font-family="serif">陶器</text></svg>'
    ).encode()
    result = run(study, f"open('outputs/map.svg','wb').write({svg!r})", [])
    artifact, = result.artifacts
    preview_url = artifact.url + "?preview=true"
    assert study.b.get(preview_url).status_code == 404
    display = study.a.get(preview_url)
    assert display.status_code == 200
    assert display.content.startswith(prefix + b"<svg ")
    assert display.headers["etag"] == f'"{hashlib.sha256(display.content).hexdigest()}"'
    assert "sandbox; default-src 'none'" in display.headers["content-security-policy"]
    assert "font-src data:" in display.headers["content-security-policy"]
    assert b"data:font/woff;base64," in display.content
    assert b"font-family:ReportCJK,system-ui,sans-serif" in display.content
    assert b"font-family:ReportCJK,monospace" in display.content
    assert b'font-family="ReportCJK,serif"' in display.content
    assert '<text x="20">语序 81A</text>'.encode() in display.content
    for headers in ({}, {"Sec-Fetch-Dest": "image"}):
        original = study.a.get(artifact.url, headers=headers)
        assert original.content == svg
        assert original.headers["etag"] == f'"{artifact.sha256}"'
        assert "font-src" not in original.headers["content-security-policy"]
    encoded = base64.b64encode(svg).decode()
    item = dict(artifact.model_dump(), content_base64=encoded, run_id=result.id)
    html = render_saved_artifact(item)
    assert item["content_base64"] == encoded and "<svg" not in html
    assert base64.b64encode(display.content).decode() in html
    assert encoded in render_saved_artifact({**item, "sha256": "0" * 64})
