"""Page selection and imposition, in physical points (72 per inch)."""
from dataclasses import dataclass
import re

from .i18n import _

MM = 72 / 25.4
PAPERS = {"A4": (210*MM, 297*MM), "A5": (148*MM, 210*MM),
          "A3": (297*MM, 420*MM), "Letter": (612, 792)}


@dataclass(frozen=True)
class Options:
    paper: str = "A4"
    landscape: bool = False
    margin: float = 15
    binding: float = 0
    mirror: bool = False
    booklet: bool = False
    duplex: bool = False
    numbers: bool = False
    header: bool = False
    chapter_break: bool = True
    economy: bool = False
    notes: bool = False
    dpi: int = 300
    chapters: tuple | None = None
    region: tuple | None = None

    @property
    def size(self):
        w, h = PAPERS[self.paper]
        return (h, w) if self.landscape or self.booklet else (w, h)


def page_range(spec, count):
    """1-based inclusive user input. Preserve book order and omit duplicates."""
    pages = set()
    for part in spec.replace("–", "-").split(","):
        match = re.fullmatch(r"\s*([0-9]{1,7})(?:\s*-\s*([0-9]{1,7}))?\s*", part)
        if not match:
            raise ValueError(_("Invalid page range"))
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise ValueError(_("Invalid page range"))
        pages.update(range(first-1, last))
    return sorted(pages)


def impose(pages, booklet):
    if not booklet:
        return [(p,) for p in pages]
    # One folded signature. Pair outermost pages first, including blank backs.
    padded = list(pages) + [None] * (-len(pages) % 4)
    sides = []
    for i in range(0, len(padded)//2, 2):
        sides.extend(((padded[-1-i], padded[i]), (padded[i+1], padded[-2-i])))
    return sides
