"""Stable whole-book reference pages, including short and image-only sections.

Reflowable text has no physical pages. Reference pages count Unicode code
points in the immutable progress index, so font size, window size and scrolling
do not renumber the book. The visible range uses an exclusive end offset, as
GTK text iterators do. Fixed-layout documents retain their real page numbers.
"""

from bisect import bisect_right
from dataclasses import dataclass

from .reading_state import REFERENCE_PAGE_CHARS, ReadingProgressIndex


@dataclass(frozen=True)
class PageSpan:
    first: int
    last: int
    pages: int


def reference_page_position(index: ReadingProgressIndex, page: int) -> tuple[int, int]:
    """Translate a whole-book page to a chapter and a canonical text offset."""
    starts = index.reference_pages
    if len(starts) < 2:
        return 0, 0
    position = min(max(0, page - 1), starts[-1] - 1)
    chapter = bisect_right(starts, position) - 1
    length = index.cumulative[chapter + 1] - index.cumulative[chapter]
    offset = (position - starts[chapter]) * REFERENCE_PAGE_CHARS
    if page > starts[-1]:
        offset = max(0, length - 1)
    return chapter, offset


def reference_page_range(
    index: ReadingProgressIndex,
    chapter: int,
    start: int,
    end: int | None = None,
) -> PageSpan:
    """Return one-based whole-book pages covering a chapter-local text range.

    Out-of-range positions are clamped by the index. An absent, reversed or
    empty range selects the page at ``start``; EOF selects the final page even
    when the text length is an exact page multiple. This function reads only
    prefix-index entries, with constant time and memory per scroll callback.
    """
    if index.paged:
        pages = max(1, len(index.cumulative) - 1)
        page = max(1, min(chapter + 1, pages))
        return PageSpan(page, page, pages)

    starts = index.reference_pages
    if len(starts) < 2:
        return PageSpan(1, 1, 1)
    chapter = max(0, min(chapter, len(starts) - 2))
    length = index.cumulative[chapter + 1] - index.cumulative[chapter]
    base = starts[chapter]
    first = min(starts[chapter + 1], base + max(0, min(start, length)) // REFERENCE_PAGE_CHARS + 1)
    last = first
    if end is not None and min(end, length) > max(0, start):
        last = max(first, base + (min(end, length) - 1) // REFERENCE_PAGE_CHARS + 1)
    return PageSpan(first, last, starts[-1])
