"""Conservative recognition of standalone illustration captions during export.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from collections import Counter
import re


_NUMBERED = re.compile(
    r"^(?:рис(?:унок)?|мал(?:юнок)?|илл(?:юстрация)?|іл(?:юстрація)?|табл(?:ица)?|"
    r"fig(?:ure)?|ill(?:ustration)?|plate|abb(?:ildung)?|bild|planche|lámina)"
    r"\.?\s*(?:№\s*)?(?:[0-9]{1,5}(?:\.[0-9]{1,4}){0,3}[a-zа-я]?|[IVXLCDM]{1,12})"
    r"(?:$|[.:)](?:\s|$)|\s*[-–—]\s+)",
    re.I,
)


def numbered_caption(text):
    if len(text) > 600:
        return False
    text = text.strip()
    # Unpunctuated titles must begin with a capital after the number.
    plain = re.fullmatch(
        r"(?i:рис(?:унок)?|илл(?:юстрация)?|мал(?:юнок)?|fig(?:ure)?|abb(?:ildung)?)"
        r"\.?[ \t]+(?:№[ \t]*)?[0-9]{1,5}[ \t]+([^\n]{2,120})", text)
    return bool(_NUMBERED.match(text) or (plain and plain[1][0].isupper()))


def office_caption(style):
    return style.casefold().strip() in {
        "caption",
        "illustration",
        "figure caption",
        "подпись",
        "название",
        "підпис",
        "beschriftung",
        "légende",
    }


def pdf_captions(positions, illustrations):
    """Match only unambiguous numbered labels in the same column on this page."""
    candidates = [
        (block, start)
        for block, start in positions
        if block.lines and not block.heading and numbered_caption(block.text)
    ]
    proposals = {}
    counts = Counter()
    for i, (x, y, right, bottom, _) in enumerate(illustrations):
        matches = []
        for block, start in candidates:
            first, last = block.lines[0], block.lines[-1]
            height = first.height
            if min(right - x, bottom - y) < 2 * height:
                continue
            above = last.bottom <= y
            # Some Poppler builds report the shorter extent as horizontal
            # even for landscape rasters. Only try the other extent when
            # the numbered line would fall inside the reported rectangle.
            edge = right
            base = bottom
            if not above and first.y < bottom and bottom - y > right - x:
                edge, base = x + (bottom - y), y + (right - x)
            gap = y - last.bottom if above else first.y - base
            if not 0 <= gap <= min(42, height * 3):
                continue
            overlap = min(edge, first.right) - max(x, first.x)
            if overlap < 0.6 * min(first.right - first.x, edge - x):
                continue
            end = start + len(block.text)
            matches.append((end if above else start, (start, end)))
        for _, span in matches:
            counts[span] += 1
        if len(matches) == 1:
            proposals[i] = matches[0]
    return {
        i: (offset, span)
        for i, (offset, span) in proposals.items()
        if counts[span] == 1
    }
