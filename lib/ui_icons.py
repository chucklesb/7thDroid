"""Small icons drawn in plain Python, for the window's buttons and entries.

DroidDeck's icon theme can't be relied on to have a funnel or a sort glyph, and Unicode symbols
depend on the fonts the window finds, so the shapes are polygons filled here (no GTK or cairo
needed): render() returns straight-alpha RGBA bytes for a GdkPixbuf. Shapes are drawn on a unit
square; each pixel takes the share of a 4x4 grid of samples that fall inside a shape.
"""

from functools import lru_cache
from math import hypot

SAMPLES = 4

KINDS = ("funnel", "sort-asc", "sort-desc", "clear")


def _bar(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _stroke(x0, y0, x1, y1, width):
    """A line from (x0, y0) to (x1, y1) as a rectangle WIDTH thick."""
    length = hypot(x1 - x0, y1 - y0)
    dx, dy = (y1 - y0) / length * width / 2, -(x1 - x0) / length * width / 2
    return [(x0 + dx, y0 + dy), (x1 + dx, y1 + dy), (x1 - dx, y1 - dy), (x0 - dx, y0 - dy)]


def _sort(descending):
    # Three bars that grow one way and an arrow beside them: the arrow points up for ascending.
    lengths = [0.20, 0.38, 0.56]
    if descending:
        lengths.reverse()
    shapes = [_bar(0.08, 0.20 + 0.28 * i, 0.08 + length, 0.30 + 0.28 * i)
              for i, length in enumerate(lengths)]
    shaft = _bar(0.775, 0.30, 0.875, 0.86) if not descending else _bar(0.775, 0.14, 0.875, 0.70)
    head = ([(0.825, 0.12), (0.97, 0.34), (0.68, 0.34)] if not descending
            else [(0.825, 0.88), (0.97, 0.66), (0.68, 0.66)])
    return shapes + [shaft, head]


SHAPES = {
    "funnel": [[(0.10, 0.16), (0.90, 0.16), (0.58, 0.54), (0.58, 0.86), (0.42, 0.74),
                (0.42, 0.54)]],
    "sort-asc": _sort(False),
    "sort-desc": _sort(True),
    # The cross takes the middle 60%: the rest is room to tap around it.
    "clear": [_stroke(0.22, 0.22, 0.78, 0.78, 0.09), _stroke(0.78, 0.22, 0.22, 0.78, 0.09)],
}


def _spans(polygon, y):
    """The x ranges of POLYGON that the horizontal line at height Y crosses."""
    crossings = []
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1]):
        if (ay <= y < by) or (by <= y < ay):
            crossings.append(ax + (y - ay) / (by - ay) * (bx - ax))
    crossings.sort()
    return list(zip(crossings[0::2], crossings[1::2]))


@lru_cache(maxsize=32)
def render(kind, size, rgba):
    """SIZE x SIZE pixels of the icon KIND in RGBA (four 0-255 numbers), as RGBA bytes."""
    shapes = SHAPES[kind]
    fine = size * SAMPLES
    red, green, blue, alpha = rgba
    rows = []
    for row in range(fine):
        y = (row + 0.5) / fine
        mask = bytearray(fine)
        for polygon in shapes:
            for left, right in _spans(polygon, y):
                start = max(0, int(left * fine + 0.5))
                end = min(fine, int(right * fine + 0.5))
                if end > start:
                    mask[start:end] = b"\x01" * (end - start)
        rows.append(mask)
    out = bytearray(size * size * 4)
    full = SAMPLES * SAMPLES
    for py in range(size):
        band = rows[py * SAMPLES:(py + 1) * SAMPLES]
        for px in range(size):
            lo = px * SAMPLES
            covered = sum(sum(mask[lo:lo + SAMPLES]) for mask in band)
            if covered:
                offset = (py * size + px) * 4
                out[offset:offset + 4] = bytes(
                    (red, green, blue, round(alpha * covered / full)))
    return bytes(out)
