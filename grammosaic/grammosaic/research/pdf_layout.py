"""Identify visible material in large gaps between extracted PDF text blocks."""

import math

_DARK = bytes(int(i < 200) for i in range(256))


def visible_text_gap(page, blocks):
    """Flag a reason to inspect the page, never classify the content or infer completeness.

    A scanned page may have a full-page image *and* an invisible text layer.
    Check for actual ink in broad horizontal bands left out of that layer.
    A margin, an image resource or a sparse word count alone is insufficient.
    Pages without any extracted text are already reported separately.
    """
    if not blocks:
        return False
    import pymupdf

    bounds = page.rect * page.derotation_matrix
    if bounds.is_empty or bounds.is_infinite:
        return False
    height = bounds.height
    gaps = []
    previous = 0
    for _, top, _, bottom, *_ in sorted(blocks, key=lambda block: block[1]):
        top = min(top - bounds.y0, height)
        if top - previous >= height / 5:
            gaps.append((previous, top))
        previous = max(previous, bottom - bounds.y0)
    if height - previous >= height / 5:
        gaps.append((previous, height))
    if not gaps:
        return False

    # Only render candidates. Bound the raster independently of the source DPI.
    scale = 480 / max(bounds.width, height)
    try:
        pix = page.get_pixmap(
            matrix=page.derotation_matrix * pymupdf.Matrix(scale, scale),
            colorspace=pymupdf.csGRAY, alpha=False, annots=False,
        )
    except (RuntimeError, ValueError, pymupdf.FileDataError):
        # A broken graphic must not discard usable text elsewhere in the file.
        return False
    width, rows = pix.width, pix.height
    if width < 16 or rows < 16:
        return False
    ink = pix.samples.translate(_DARK)
    inset = max(1, width // 40)
    # Ignore isolated rules, dust and the antialiased fringe of adjacent text.
    for top, bottom in gaps:
        start = math.ceil(top * rows / height) + 2
        stop = math.floor(bottom * rows / height) - 2
        marked = sum(
            ink.count(b"\x01", y * width + inset, (y + 1) * width - inset)
            >= max(3, width // 100)
            for y in range(start, stop)
        )
        if marked >= max(6, rows // 24):
            return True
    return False
