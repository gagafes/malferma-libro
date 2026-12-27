"""Display-only scan settings and bounded source-page geometry.

SPDX-License-Identifier: GPL-3.0-or-later
"""
from collections import OrderedDict
from dataclasses import dataclass
from itertools import islice
from math import isfinite
from statistics import median
from threading import Lock

from .document_layout import PageLayout, page_layout, MAX_LOGICAL_DIMENSION
from .document_links import rotate_point

DEFAULT_BOX = (0., 0., 1., 1.)
MAX_PAGE_OVERRIDES = 512
MAX_ANALYSIS_EDGE = 256


def _number(value, default, low, high):
    if type(value) not in (int, float):
        return default
    try:
        if not isfinite(value):
            return default
        return max(low, min(high, float(value)))
    except (ValueError, OverflowError):
        return default


def valid_crop_size(box):
    left, top, right, bottom = box
    # Subtracting two percentage boundaries can round 12% down by a few ulps.
    minimum = 0.12 - 1e-12
    return right - left >= minimum and bottom - top >= minimum


def checked_box(value):
    if isinstance(value, (tuple, list)) and len(value) == 4:
        if all(type(x) in (float,int) and 0 <= x <= 1 for x in value):
            a,b,c,d=map(float,value)
            if valid_crop_size((a, b, c, d)):
                return a,b,c,d
    return DEFAULT_BOX


def normalize_scan(value):
    """Pure bounded copy; older library records acquire safe defaults."""
    value = value if isinstance(value, dict) else {}
    mode = value.get("mode")
    result = {
        "mode": mode if mode in ("original", "auto", "manual") else "original",
        "all": checked_box(value.get("all")),
        "odd": checked_box(value["odd"]) if value.get("odd") is not None else None,
        "even": checked_box(value["even"]) if value.get("even") is not None else None,
        "pages": {},
        "split": value.get("split") is True,
        "fold": _number(value.get("fold"), .5, .15, .85),
        "rtl": value.get("rtl") is True,
        "contrast": _number(value.get("contrast"), 100, 80, 140),
        "brightness": _number(value.get("brightness"), 0, -20, 20),
        "zoom": _number(value.get("zoom"), 100, 25, 300),
    }
    pages = value.get("pages")
    if isinstance(pages, dict):
        for key, box in islice(pages.items(),MAX_PAGE_OVERRIDES*2):
            if len(result["pages"]) >= MAX_PAGE_OVERRIDES:
                break
            if (isinstance(key, str) and 0 < len(key) <= 7 and key.isascii() and key.isdigit()
                    and str(int(key)) == key):
                result["pages"][key] = checked_box(box)
    # A half must contain a usable width even if the manual frame is narrow.
    return result


def manual_box(settings, page):
    parity = "odd" if page % 2 == 0 else "even"
    return settings["pages"].get(str(page), settings[parity] or settings["all"])


def scoped_crop(settings, scope, page, box):
    settings = normalize_scan(settings)
    box = checked_box(box)
    if scope == "all":
        settings.update(all=box, odd=None, even=None, pages={})
    elif scope in ("odd", "even"):
        settings[scope] = box
        parity = 0 if scope == "odd" else 1
        settings["pages"] = {key: value for key, value in settings["pages"].items()
                             if int(key) % 2 != parity}
    elif scope == "page":
        key = str(page)
        inherited = settings["odd" if page % 2 == 0 else "even"] or settings["all"]
        if all(abs(a - b) <= 1e-12 for a, b in zip(box, inherited)):
            settings["pages"].pop(key, None)
        elif key not in settings["pages"] and len(settings["pages"]) >= MAX_PAGE_OVERRIDES:
            raise ValueError("Too many individual page settings")
        else:
            settings["pages"][key] = box
    else:
        raise ValueError("Invalid crop scope")
    settings["mode"] = "manual"
    return settings


def scan_box(settings, page, half=0, automatic=DEFAULT_BOX, *, split=True, original=False):
    if original:
        return DEFAULT_BOX
    box = (manual_box(settings, page) if settings["mode"] == "manual" else
           checked_box(automatic) if settings["mode"] == "auto" else DEFAULT_BOX)
    if not split or not settings["split"]:
        return box
    a, b, c, d = box
    fold = settings["fold"]
    # Cropping must never leave either half empty. Preserve that half's
    # original horizontal extent when an unusual frame lies on one side.
    if not a + .12 < fold < c - .12:
        a, c = 0., 1.
    right = (half == 1) != settings["rtl"]
    return (fold, b, c, d) if right else (a, b, fold, d)


def half_for_point(settings, x):
    return int((x >= settings["fold"]) != settings["rtl"])


def next_half(page, half, direction, count):
    position = page * 2 + half + direction
    return divmod(position, 2) if 0 <= position < count * 2 else None


def rotated_box(box, angle):
    x, y = rotate_point(box[0], box[1], angle)
    u, v = rotate_point(box[2], box[3], angle)
    return min(x, u), min(y, v), max(x, u), max(y, v)


@dataclass(frozen=True)
class ScanLayout(PageLayout):
    source_box: tuple = DEFAULT_BOX  # normalized after viewer rotation
    contrast: float = 100
    brightness: float = 0


def crop_layout(page_width, page_height, box, *, fit_width, fit_height, rotation, zoom, device_scale,
                contrast=100, brightness=0):
    a, b, c, d = box
    layout = page_layout(page_width * (c-a), page_height * (d-b),
                         fit_width=fit_width, fit_height=fit_height, rotation=rotation,
                         zoom=zoom, device_scale=device_scale)
    return ScanLayout(layout.logical_width, layout.logical_height,
                      min(MAX_LOGICAL_DIMENSION, max(1, round(layout.raster_fit_width/(c-a)))),
                      layout.raster_scale, rotated_box(box, rotation), contrast, brightness)


def full_bounds(bounds, box):
    """Virtual original-page geometry for links, selections, and overlays."""
    left, top, width, height = bounds
    a, b, c, d = box
    w, h = width / (c-a), height / (d-b)
    return left-a*w, top-b*h, w, h


def clamp_to_box(x, y, box):
    return max(box[0], min(box[2], x)), max(box[1], min(box[3], y))


def source_fraction(offset, box):
    """Store the source vertical fraction; old uncropped positions are unchanged."""
    return round(100000 * (box[1] + (box[3]-box[1]) * max(0, min(100000, offset)) / 100000))


def view_fraction(offset, box):
    return max(0, min(100000, round((offset/100000-box[1])/(box[3]-box[1])*100000)))


def auto_crop_rgb(width, height, rgb, *, stride=None, channels=3):
    """Conservative uniform-border recognition on a small RGB(A) thumbnail.

    Every contrasting pixel counts, including isolated page numbers and artwork.
    Noisy, multicolored borders, blank pages or uncertain results retain the full
    sheet. Never crop more than a quarter from any edge.
    """
    if not (16 <= width <= MAX_ANALYSIS_EDGE*2 and 16 <= height <= MAX_ANALYSIS_EDGE*2
            and channels in (3, 4)):
        return DEFAULT_BOX
    stride = stride or width*channels
    if stride < width*channels or len(rgb) < stride*(height-1)+width*channels:
        return DEFAULT_BOX
    def pixel(x, y):
        i = y*stride+x*channels
        r, g, b = rgb[i:i+3]
        if channels == 4:
            alpha = rgb[i+3]
            return tuple((v*alpha+255*(255-alpha))//255 for v in (r,g,b))
        return r,g,b
    border = [pixel(x,y) for y in range(height) for x in range(width)
              if x in (0,width-1) or y in (0,height-1)]
    bg = tuple(median([p[c] for p in border]) for c in range(3))
    def difference(p):
        return max(abs(v-k) for v,k in zip(p,bg))
    if sum(difference(p)>24 for p in border) > len(border)*.07:
        return DEFAULT_BOX
    left, top, right, bottom = width, height, -1, -1
    strong = 0
    r0,g0,b0=bg
    for y in range(height):
        row=y*stride
        for x in range(width):
            i=row+x*channels
            r,g,b=rgb[i],rgb[i+1],rgb[i+2]
            if channels == 4 and rgb[i+3] != 255:
                alpha=rgb[i+3]
                r=(r*alpha+255*(255-alpha))//255
                g=(g*alpha+255*(255-alpha))//255
                b=(b*alpha+255*(255-alpha))//255
            diff=max(abs(r-r0),abs(g-g0),abs(b-b0))
            if diff > 10:
                left, top, right, bottom = min(left,x), min(top,y), max(right,x), max(bottom,y)
                strong += diff > 25
    if strong < width*height*.001 or right-left < width*.12 or bottom-top < height*.12:
        return DEFAULT_BOX
    padx,pady=max(2,round(width*.025)),max(2,round(height*.025))
    box=(max(0.,min(.25,(left-padx)/width)),
         max(0.,min(.25,(top-pady)/height)),
         min(1.,max(.75,(right+1+padx)/width)),
         min(1.,max(.75,(bottom+1+pady)/height)))
    return checked_box(box)


class ScanAnalysis:
    """Only rectangles are cached; never keep thumbnail rasters alive."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def box(self, document, page):
        with self.lock:
            if page in self.items:
                self.items.move_to_end(page)
                return self.items[page]
        w, h = document.page_size(page)
        fit = max(1, round(MAX_ANALYSIS_EDGE*w/max(w,h)))
        try:
            if hasattr(document, "screen_pixbuf"):
                image=document.screen_pixbuf(page,fit_width=fit,scale=1)
                result=auto_crop_rgb(image.get_width(),image.get_height(),image.get_pixels(),
                                     stride=image.get_rowstride(),channels=image.get_n_channels())
            else:
                x,y,data=document.screen_rgb(page,fit_width=fit,scale=1)
                result=auto_crop_rgb(x,y,data)
        except Exception as error:
            from .tasks import TaskCancelled
            if isinstance(error,TaskCancelled):
                raise
            # A failed thumbnail must never make the real page unreadable.
            result=DEFAULT_BOX
        with self.lock:
            self.items[page]=result
            self.items.move_to_end(page)
            while len(self.items)>128:
                self.items.popitem(last=False)
        return result
