"""Conservatively recover isolated vector artwork from a PDF page.

A low-resolution inspection masks text and already extracted raster images.
Only sizeable two-dimensional connected ink regions are rendered as artwork.
The original PDF is never altered. SPDX-License-Identifier: GPL-3.0-or-later
"""

import math
from collections import deque
from itertools import pairwise


def dense_text_page(boxes, width, height):
    """Skip vector inspection only for strongly evidenced uninterrupted,
    wide rows of prose. A page with a substantial gap/column stays eligible.
    """
    rows = {}
    for box in boxes:
        x, y, r, b = (
            min(box.x1, box.x2),
            min(box.y1, box.y2),
            max(box.x1, box.x2),
            max(box.y1, box.y2),
        )
        if not all(math.isfinite(v) for v in (x, y, r, b)) or r <= x or b <= y:
            continue
        key = round(y / 4)
        l, u = rows.get(key, (x, r))
        rows[key] = (min(l, x), max(u, r))
    wide = sorted(key * 4 for key, (x, r) in rows.items() if r - x > width * 0.45)
    return (
        len(wide) >= 24
        and wide[-1] - wide[0] > height * 0.6
        and max((b - a for a, b in pairwise(wide)), default=0) < 40
    )


def vector_regions(page, masks, cairo, boxes=None):
    width, height = page.get_size()
    if not all(math.isfinite(x) and x > 0 for x in (width, height)):
        return []
    if boxes is None:
        ok, boxes = page.get_text_layout()
        if not ok:
            return []
    if not boxes or len(boxes) > 30000:
        return []
    if not masks and dense_text_page(boxes, width, height):
        return []
    scale = min(1.0, 640 / max(width, height))
    w, h = max(1, math.ceil(width * scale)), max(1, math.ceil(height * scale))
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.scale(scale, scale)
    page.render(cr)
    surface.flush()
    original = memoryview(bytes(surface.get_data())).cast("I")
    # Text glyphs are in displayed top-left coordinates in Poppler GI.
    # Mask with extra room for antialiasing so ordinary prose isn't artwork.
    pad = max(1.5, 2 / scale)
    cr.set_source_rgb(1, 1, 1)
    for rect in boxes:
        x, y, r, b = (
            min(rect.x1, rect.x2),
            min(rect.y1, rect.y2),
            max(rect.x1, rect.x2),
            max(rect.y1, rect.y2),
        )
        if all(math.isfinite(v) for v in (x, y, r, b)):
            cr.rectangle(x - pad, y - pad, r - x + 2 * pad, b - y + 2 * pad)
    for x, y, r, b in masks:
        cr.rectangle(x - pad, y - pad, r - x + 2 * pad, b - y + 2 * pad)
    cr.fill()
    surface.flush()
    raw = memoryview(surface.get_data()).cast("I")
    stride = surface.get_stride() // 4
    # Native RGB24 integer: ignore the unused alpha byte. Checking the high
    # two bits of all three channels in one operation is much cheaper than
    # slicing three bytes and computing a minimum for every pixel.
    light = 0xC0C0C0
    tile = 6
    cols, rows = math.ceil(w / tile), math.ceil(h / tile)
    ink = {}
    for by in range(rows):
        for bx in range(cols):
            count = 0
            for y in range(by * tile, min(h, (by + 1) * tile)):
                pos = y * stride + bx * tile
                for _ in range(bx * tile, min(w, (bx + 1) * tile)):
                    if raw[pos] & light != light:
                        count += 1
                    pos += 1
            if count >= 3:
                ink[bx, by] = count
    remaining = set(ink)
    result = []
    while remaining:
        start = remaining.pop()
        queue = deque([start])
        points = [start]
        count = ink[start]
        while queue:
            x, y = queue.popleft()
            # Small gaps within a chart are joined, but decorations or text
            # several rows away do not grow the candidate.
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    other = x + dx, y + dy
                    if other in remaining:
                        remaining.remove(other)
                        queue.append(other)
                        points.append(other)
                        count += ink[other]
        x0 = min(x for x, _ in points) * tile
        y0 = min(y for _, y in points) * tile
        x1 = min(w, (max(x for x, _ in points) + 1) * tile)
        y1 = min(h, (max(y for _, y in points) + 1) * tile)
        cw, ch = (x1 - x0) / scale, (y1 - y0) / scale
        density = count / max(1, (x1 - x0) * (y1 - y0))
        if (
            cw >= 45
            and ch >= 35
            and cw * ch >= width * height * 0.005
            and density >= 0.018
            and count >= 100
            and not (cw > width * 0.9 and ch > height * 0.9)
        ):
            margin = 5
            result.append(
                (
                    max(0, x0 / scale - margin),
                    max(0, y0 / scale - margin),
                    min(width, x1 / scale + margin),
                    min(height, y1 / scale + margin),
                )
            )
    if not result:
        return []
    # Restore full graphical bands, not isolated residual ink islands. A
    # table's columns or an attention map's weak lines may be disconnected
    # after glyph masking. Crop the original ink visible in the whole band.
    merged = []
    for rect in sorted(result, key=lambda r: (r[1], r[0])):
        x, y, r, b = rect
        overlaps = [
            k
            for k, (_, a, _, z) in enumerate(merged)
            if min(b, z) - max(y, a) >= min(b - y, z - a) * 0.30
        ]
        if overlaps:
            for index in reversed(overlaps):
                l, t, u, v = merged.pop(index)
                x, y, r, b = min(x, l), min(y, t), max(r, u), max(b, v)
        merged.append((x, y, r, b))
    # Row ink ranges from the original render. White gaps delimit graphics;
    # small antialias and label gaps may be bridged, large paragraph gaps not.
    row_bounds = []
    for y in range(h):
        start, end = w, -1
        for x in range(w):
            pos = y * stride + x
            if original[pos] & light != light:
                start = min(start, x)
                end = x
        row_bounds.append((start, end))
    expanded = []
    for x, y, r, b in merged:
        top = max(0, math.floor(y * scale))
        bottom = min(h - 1, math.ceil(b * scale))
        # Expand through closely adjacent labels, but bound the search.
        limit = max(4, round(34 * scale))
        for direction in (-1, 1):
            edge = top if direction < 0 else bottom
            last = edge
            blanks = 0
            for distance in range(1, limit + 1):
                row = edge + direction * distance
                if not 0 <= row < h:
                    break
                if row_bounds[row][1] >= row_bounds[row][0]:
                    blanks = 0
                    last = row
                else:
                    blanks += 1
                    if blanks >= 4:
                        break
            if direction < 0:
                top = last
            else:
                bottom = last
        active = [(a, z) for a, z in row_bounds[top : bottom + 1] if z >= a]
        if not active:
            continue
        left = min(a for a, _ in active) / scale
        right = (max(z for _, z in active) + 1) / scale
        # Do not let a neighboring long line of prose enlarge a narrow
        # candidate to the whole page. Multi-column text is preserved by the
        # reflow engine, not rasterized as an accidental figure.
        if right - left > (r - x) * 6:
            left, right = x, r
        rect = (
            max(0, min(left, x) - 4),
            max(0, top / scale - 4),
            min(width, max(right, r) + 4),
            min(height, (bottom + 1) / scale + 4),
        )
        x0, y0, x1, y1 = rect
        area = (x1 - x0) * (y1 - y0)
        if area <= 0 or (y1 - y0) > height * 0.7:
            continue
        if any(
            max(0, min(x1, u) - max(x0, l)) * max(0, min(y1, v) - max(y0, t))
            > area * 0.2
            for l, t, u, v in masks
        ):
            continue
        expanded.append(rect)
    # Geometry is deterministic, independent of set traversal order.
    return sorted(expanded, key=lambda r: (r[1], r[0]))[:12]


def render_region(page, rectangle, width, cairo):
    x, y, r, b = rectangle
    rw, rh = r - x, b - y
    scale = min(width / max(rw, rh), math.sqrt(6_000_000 / (rw * rh)), 3.0)
    target = cairo.ImageSurface(
        cairo.FORMAT_RGB24, max(1, math.ceil(rw * scale)), max(1, math.ceil(rh * scale))
    )
    ctx = cairo.Context(target)
    ctx.set_source_rgb(1, 1, 1)
    ctx.paint()
    ctx.scale(scale, scale)
    ctx.translate(-x, -y)
    page.render(ctx)
    return target
