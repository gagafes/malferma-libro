"""Read Poppler link mappings in Malferma Libro's bounded native helper."""

import json
import math
from pathlib import Path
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
    json.dump(results, sys.stdout, ensure_ascii=True)


if __name__ == "__main__":
    main()
