"""Private Poppler raster-illustration extractor for EPUB conversion.

The reader's original page renderer is not modified. SPDX-License-Identifier:
GPL-3.0-or-later
"""

import json
import math
import sys
from pathlib import Path


def semantic_styles(page):
    """Return bounded rectangles for actual bold/italic font runs."""
    import re

    text = page.get_text() or ""
    if not text or len(text) > 30000:
        return [], None
    ok, boxes = page.get_text_layout()
    if not ok or len(boxes) != len(text):
        return [], None
    result = []
    for attribute in page.get_text_attributes()[:4096]:
        name = (attribute.font_name or "").casefold()
        tags = []
        if re.search(r"bold|semibold|demi|black|cmbx", name):
            tags.append("strong")
        if re.search(r"italic|oblique|slanted|cmsl|cmti", name):
            tags.append("em")
        if not tags:
            continue
        start = max(0, attribute.start_index)
        end = min(len(text), attribute.end_index + 1)
        rects = []
        for i in range(start, end):
            if not text[i].strip():
                continue
            box = boxes[i]
            x, y, r, b = (
                min(box.x1, box.x2),
                min(box.y1, box.y2),
                max(box.x1, box.x2),
                max(box.y1, box.y2),
            )
            if not all(math.isfinite(v) for v in (x, y, r, b)) or r <= x or b <= y:
                continue
            if (
                rects
                and abs(rects[-1][1] - y) < (b - y) * 0.35
                and x - rects[-1][2] < (b - y) * 1.5
                and x >= rects[-1][0]
            ):
                l, t, u, v = rects.pop()
                rects.append((l, min(t, y), max(u, r), max(v, b)))
            else:
                rects.append((x, y, r, b))
        for tag in tags:
            result.extend([tag, *rect] for rect in rects)
            if len(result) > 8192:
                return [], boxes
    return result, boxes


def main():
    import cairo
    import gi

    gi.require_version("Poppler", "0.18")
    gi.require_foreign("cairo")
    from gi.repository import Poppler

    (
        source,
        folder,
        start,
        end,
        width,
        quality,
        skip_backdrops,
        selected,
        include_images,
    ) = sys.argv[1:]
    start, end, width, quality = map(int, (start, end, width, quality))
    skip_backdrops = set(json.loads(skip_backdrops))
    selected = set(json.loads(selected))
    doc = Poppler.Document.new_from_file(Path(source).as_uri(), None)
    root = Path(folder)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from malferma_libro.converter_images import optimize_png
    from malferma_libro.illustrations import MAX_IMAGE_BYTES, validate_illustration
    from converter_pdf_visuals import render_region, vector_regions
    from pdf_links_worker import links

    rows = []
    link_rows = {}
    style_rows = {}
    total = 0
    for index in range(start, end):
        if index not in selected:
            continue
        link_rows[index] = links(doc, index, Poppler) or []
        page = doc.get_page(index)
        style_rows[index], glyph_boxes = semantic_styles(page)
        if include_images != "yes":
            continue
        pw, ph = page.get_size()
        images = page.get_image_mapping()
        if len(images) > 512:
            raise ValueError("Too many PDF illustrations")
        masks = []
        for mapping in images:
            a = mapping.area
            x, y, r, b = (
                min(a.x1, a.x2),
                min(a.y1, a.y2),
                max(a.x1, a.x2),
                max(a.y1, a.y2),
            )
            if (
                not all(math.isfinite(v) for v in (x, y, r, b))
                or r - x < 1
                or b - y < 1
            ):
                continue
            masks.append((x, y, r, b))
            # A full-page backing raster beneath a substantial OCR text layer
            # is not an independent illustration. Avoid duplicating the page.
            if index in skip_backdrops and (r - x) * (b - y) >= pw * ph * 0.75:
                continue
            surface = page.get_image(mapping.image_id)
            if surface is None:
                raise ValueError("PDF illustration extraction failed")
            iw, ih = surface.get_width(), surface.get_height()
            if iw <= 0 or ih <= 0:
                raise ValueError("Invalid PDF illustration")
            # Ignore only one-pixel drawing/pattern tiles, not small icons.
            if iw <= 1 or ih <= 1:
                continue
            factor = min(1.0, width / max(iw, ih), math.sqrt(6_000_000 / (iw * ih)))
            if factor < 1:
                target = cairo.ImageSurface(
                    cairo.FORMAT_ARGB32,
                    max(1, round(iw * factor)),
                    max(1, round(ih * factor)),
                )
                ctx = cairo.Context(target)
                ctx.scale(target.get_width() / iw, target.get_height() / ih)
                ctx.set_source_surface(surface)
                ctx.paint()
                surface = target
            name = f"image-{index}-{len(rows)}.png"
            file = root / name
            surface.write_to_png(str(file))
            if file.stat().st_size <= MAX_IMAGE_BYTES:
                original = validate_illustration(file.read_bytes())
                if original is None:
                    raise ValueError("Invalid PDF illustration")
                image = optimize_png(original, quality)
                if image.kind == "jpeg":
                    file.unlink()
                    file = file.with_suffix(".jpg")
                    file.write_bytes(image.data)
            elif surface.get_format() == cairo.FORMAT_RGB24:
                # The original exceeds the reader limit. Retain the existing
                # bounded JPEG fallback for these opaque surfaces.
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf

                pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(file))
                jpeg = file.with_suffix(".jpg")
                pixbuf.savev(str(jpeg), "jpeg", ["quality"], [str(quality)])
                if jpeg.stat().st_size < file.stat().st_size:
                    file.unlink()
                    file = jpeg
                else:
                    jpeg.unlink()
            size = file.stat().st_size
            total += size
            if size > 8 * 1024 * 1024 or total > 32 * 1024 * 1024 or len(rows) >= 512:
                raise ValueError("PDF illustrations exceed the EPUB resource limit")
            rows.append([index, x, y, r, b, file.name])
        # Poppler image mappings omit vector charts entirely. Inspect the
        # actual rendered page with glyphs and mapped rasters hidden.
        for rectangle in vector_regions(page, masks, cairo, glyph_boxes):
            file = root / f"vector-{index}-{len(rows)}.png"
            render_region(page, rectangle, width, cairo).write_to_png(str(file))
            size = file.stat().st_size
            total += size
            if size > 8 * 1024 * 1024 or total > 32 * 1024 * 1024 or len(rows) >= 512:
                raise ValueError("PDF illustrations exceed the EPUB resource limit")
            rows.append([index, *rectangle, file.name])
    json.dump({"images": rows, "links": link_rows, "styles": style_rows}, sys.stdout)


if __name__ == "__main__":
    main()
