import base64
import re
from io import BytesIO

import pytest
from fontTools.ttLib import TTFont

from grammosaic.app import report_fonts
from grammosaic.app.code_reports import render_saved_artifact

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
