"""Shared fixed-page link geometry, independent of GTK and native engines."""

from dataclasses import dataclass
import math
from urllib.parse import urlsplit


@dataclass(frozen=True)
class DocumentLink:
    x1: float
    y1: float
    x2: float
    y2: float
    page: int | None = None
    url: str = ""
    top: float | None = None
    left: float | None = None
    shape: str = "rect"
    vertices: tuple[tuple[float, float], ...] = ()


def document_web_link(url: str) -> bool:
    if (not isinstance(url, str) or not 0 < len(url) <= 8192
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
            or "\\" in url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def rotate_point(x, y, angle):
    if angle == 90:
        return 1 - y, x
    if angle == 180:
        return 1 - x, 1 - y
    if angle == 270:
        return y, 1 - x
    return x, y


def picture_bounds(width, height, paper_width, paper_height):
    if min(width, height, paper_width, paper_height) <= 0:
        return 0, 0, 0, 0
    scale = min(width / paper_width, height / paper_height)
    w, h = paper_width * scale, paper_height * scale
    return (width - w) / 2, (height - h) / 2, w, h


def _contains(link, x, y):
    if not (link.x1 <= x <= link.x2 and link.y1 <= y <= link.y2):
        return False
    if link.shape == "line" and len(link.vertices) == 2:
        (a,b), (c,d) = link.vertices
        dx, dy = c-a, d-b
        length = dx*dx + dy*dy
        if not length:
            return False
        t = min(1., max(0., ((x-a)*dx+(y-b)*dy)/length))
        return (x-a-t*dx)**2 + (y-b-t*dy)**2 <= .008**2
    if link.shape == "oval":
        dx = (2 * x - link.x1 - link.x2) / (link.x2 - link.x1)
        dy = (2 * y - link.y1 - link.y2) / (link.y2 - link.y1)
        return dx * dx + dy * dy <= 1
    if link.shape != "poly" or not link.vertices:
        return True
    inside = False
    a, b = link.vertices[-1]
    for c, d in link.vertices:
        if (b > y) != (d > y) and x < a + (c - a) * (y - b) / (d - b):
            inside = not inside
        a, b = c, d
    return inside


def link_at_point(links, x, y, bounds, angle):
    left, top, width, height = bounds
    if width <= 0 or height <= 0:
        return None
    x, y = (x - left) / width, (y - top) / height
    if not (0 <= x <= 1 and 0 <= y <= 1):
        return None
    x, y = rotate_point(x, y, (-angle) % 360)
    # Where regions overlap, the tighter authored area wins.
    return min((link for link in links if _contains(link, x, y)),
               key=lambda link: (link.x2 - link.x1) * (link.y2 - link.y1), default=None)


def checked_link(fields, pages):
    """Validate the bounded link metadata before it reaches the GTK thread."""
    if not isinstance(fields, list) or len(fields) != 8:
        return None
    x1, y1, x2, y2, page, url, top, left = fields
    coords = (x1, y1, x2, y2)
    if not all(type(v) in (float, int) and 0 <= v <= 1 and math.isfinite(v) for v in coords):
        return None
    if not x1 < x2 or not y1 < y2:
        return None
    if not all(v is None or (type(v) in (float, int) and 0 <= v <= 1 and math.isfinite(v))
               for v in (top, left)):
        return None
    if page is None:
        if not document_web_link(url):
            return None
    elif type(page) is not int or not 0 <= page < pages or url != "":
        return None
    return DocumentLink(*fields)
