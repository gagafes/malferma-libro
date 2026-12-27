"""Read Poppler text geometry and link mappings in Malferma Libro's bounded native helper."""

import json
import math
from pathlib import Path
import socket
import struct
import sys


def _clamp(value):
    return min(1.0, max(0.0, value))


def _position(value, declared, size, *, invert=False):
    # Some GI versions don't expose PopplerDest's flags faithfully. Preserve
    # a real nonzero coordinate, but never invent a point for a page-only link.
    if not math.isfinite(value) or not 0 <= value <= size or not (value or declared):
        return None
    return 1 - value / size if invert else value / size


def main():
    import gi
    gi.require_version("Poppler", "0.18")
    from gi.repository import Poppler

    index, password = json.loads(sys.stdin.buffer.read(2048))
    document = Poppler.Document.new_from_file(Path(sys.argv[1]).as_uri(), password)
    result = text_layout(document, index, Poppler) if sys.argv[2:] == ["--text-layout"] else links(document, index, Poppler)
    json.dump(result, sys.stdout, ensure_ascii=True)


def links(document, index, Poppler):
    page = document.get_page(index)
    width, height = page.get_size()
    if not all(math.isfinite(x) and x > 0 for x in (width, height)):
        return
    results = []
    for mapping in page.get_link_mapping()[:256]:
        a, action = mapping.area, mapping.action
        if not all(math.isfinite(v) for v in (a.x1, a.x2, a.y1, a.y2)):
            continue
        x1, x2 = sorted((_clamp(a.x1 / width), _clamp(a.x2 / width)))
        y1, y2 = sorted((_clamp(1 - a.y1 / height), _clamp(1 - a.y2 / height)))
        if x1 >= x2 or y1 >= y2:
            continue
        if action.type == Poppler.ActionType.URI:
            url = action.uri.uri
            if url and len(url) <= 8192:
                results.append([x1, y1, x2, y2, None, url, None, None])
        elif action.type == Poppler.ActionType.NAMED:
            # Only standard, local page-navigation actions are executable.
            target = {"FirstPage": 0, "PrevPage": index - 1,
                      "NextPage": index + 1, "LastPage": document.get_n_pages() - 1}.get(action.named.named_dest)
            if target is not None and 0 <= target < document.get_n_pages():
                results.append([x1, y1, x2, y2, target, "", None, None])
        elif action.type == Poppler.ActionType.GOTO_DEST:
            dest = action.goto_dest.dest
            if dest is not None and dest.type == Poppler.DestType.NAMED:
                dest = document.find_dest(dest.named_dest) if dest.named_dest else None
            if dest is None or not 1 <= dest.page_num <= document.get_n_pages():
                continue
            target = dest.page_num - 1
            top = left = None
            if dest.type in (Poppler.DestType.XYZ, Poppler.DestType.FITH, Poppler.DestType.FITBH,
                             Poppler.DestType.FITV, Poppler.DestType.FITBV, Poppler.DestType.FITR):
                crop = document.get_page(target).get_crop_box()
                cw, ch = abs(crop.x2 - crop.x1), abs(crop.y2 - crop.y1)
                # Older GI releases expose the first C bit field as a word.
                # Also read the named flag for correctly introspected builds.
                packed = int(dest.change_left)
                has_top = bool(dest.change_top or packed & 2 or dest.type == Poppler.DestType.FITR)
                has_left = bool(packed & 1 or dest.type == Poppler.DestType.FITR)
                if math.isfinite(ch) and ch > 0 and dest.type not in (Poppler.DestType.FITV, Poppler.DestType.FITBV):
                    top = _position(dest.top, has_top, ch, invert=True)
                if math.isfinite(cw) and cw > 0 and dest.type not in (Poppler.DestType.FITH, Poppler.DestType.FITBH):
                    left = _position(dest.left, has_left, cw)
            results.append([x1, y1, x2, y2, target, "", top, left])
    return results


def text_layout(document, index, Poppler):
    # Poppler associates every Unicode character with a rectangle in the
    # already-oriented crop-box coordinate system used by page.render.
    if not document.get_permissions() & Poppler.Permissions.OK_TO_COPY:
        return None
    page = document.get_page(index)
    width, height = page.get_size()
    if not all(math.isfinite(x) and x > 0 for x in (width, height)):
        return None
    text = page.get_text()
    if not text or not text.strip() or len(text) > 16000:
        return None
    found, rectangles = page.get_text_layout()
    if not found:
        return None
    if len(rectangles) != len(text):
        # Poppler can insert directional formatting controls into extracted
        # bidirectional text without emitting corresponding glyph rectangles.
        # Only reconcile this known case; never misalign arbitrary offsets.
        controls = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
        if sum(c not in controls for c in text) != len(rectangles):
            return None
        glyphs = iter(rectangles)
        rectangles = [None if c in controls else next(glyphs) for c in text]
    boxes = []
    for rect in rectangles:
        if rect is None:
            boxes.append(None)
            continue
        values = (rect.x1, rect.y1, rect.x2, rect.y2)
        if not all(math.isfinite(v) for v in values):
            boxes.append(None)
            continue
        x, u = sorted((_clamp(rect.x1 / width), _clamp(rect.x2 / width)))
        y, v = sorted((_clamp(rect.y1 / height), _clamp(rect.y2 / height)))
        boxes.append([x, y, u, v] if x < u and y < v else None)
    return [text, boxes]


def render(page, width, height, cairo):
    if not (0 < width <= 4096 and 0 < height <= 4096 and width * height <= 12 * 1024 * 1024):
        raise ValueError
    w, h = page.get_size()
    if not all(math.isfinite(x) and x > 0 for x in (w, h)):
        raise ValueError
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    cr.scale(width / w, height / h)
    page.render(cr)
    surface.flush()
    # Cairo RGB24 is a native-endian 32-bit word, not packed RGB.
    raw = bytes(surface.get_data())
    rgb = bytearray(width * height * 3)
    for channel, offset in enumerate((2, 1, 0) if sys.byteorder == "little" else (1, 2, 3)):
        rgb[channel::3] = raw[offset::4]
    return rgb


def screen():
    with socket.socket(fileno=0) as channel:
        try:
            import cairo
            import gi
            gi.require_version("Poppler", "0.18")
            gi.require_foreign("cairo")
            from gi.repository import Poppler
        except (ImportError, ValueError):
            channel.sendall(b"-")
            return
        channel.sendall(b"+")
        length, = struct.unpack("!I", channel.recv(4, socket.MSG_WAITALL))
        if length > 65536:
            return
        path, password = json.loads(channel.recv(length, socket.MSG_WAITALL))
        document = Poppler.Document.new_from_file(Path(path).as_uri(), password)
        channel.sendall(struct.pack("!I", document.get_n_pages()))
        while command := channel.recv(13, socket.MSG_WAITALL):
            op, index, width, height = struct.unpack("!cIII", command)
            if index >= document.get_n_pages():
                return
            if op == b"R":
                data = render(document.get_page(index), width, height, cairo)
            elif op == b"A":
                data = json.dumps(links(document, index, Poppler)).encode()
            elif op == b"T":
                data = json.dumps(text_layout(document, index, Poppler)).encode()
            else:
                return
            channel.sendall(struct.pack("!I", len(data)))
            channel.sendall(data)
            del data


if __name__ == "__main__":
    if sys.argv[1:] == ["--screen"]:
        screen()
    else:
        main()
