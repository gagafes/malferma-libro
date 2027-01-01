"""Unicode paragraph directions independent of the application's UI language.

Offsets use Unicode character indices, matching GtkTextBuffer and the saved
reading position. Direction tags never insert marks or reorder source text;
Pango remains responsible for shaping and the Unicode bidirectional layout.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain
import re
import unicodedata


_PARAGRAPH_END = re.compile(r"\r\n|[\n\r\x1c-\x1e\x85\u2029]")


def compact_separators(chapter) -> Iterator[int]:
    """Extra display breaks in Libro prose, in original character offsets."""
    protected = sorted([
        *((a, b) for a, b, _ in chapter.headings),
        *((a, b) for a, b, _ in chapter.literary_blocks),
        *chapter.code_ranges,
        *((image.offset, image.offset) for image in chapter.images),
    ])
    i = previous = 0
    for gap in re.finditer(r"(?<!\n)\n\n(?!\n)", chapter.text):
        # A run of explicit line breaks followed by a blank line (stanza,
        # list, address) already carries its own vertical rhythm.
        multiline = chapter.text.count("\n", previous, gap.start()) >= 2
        previous = gap.end()
        if multiline:
            continue
        while i < len(protected) and protected[i][1] < gap.start():
            i += 1
        if i < len(protected) and protected[i][0] <= gap.end():
            continue
        yield gap.start() + 1


def first_strong_direction(text: str, fallback: str = "ltr") -> str:
    """Return the first strong Unicode direction, ignoring isolated content.

    The P2/P3 base-direction rule ignores text inside explicit bidi isolates.
    Numbers, combining marks and punctuation alone inherit the fallback.
    """
    direction = "rtl" if fallback == "rtl" else "ltr"
    isolate_depth = 0
    for char in text:
        kind = unicodedata.bidirectional(char)
        if kind in {"LRI", "RLI", "FSI"}:
            isolate_depth += 1
        elif kind == "PDI":
            isolate_depth = max(0, isolate_depth - 1)
        elif not isolate_depth:
            if kind == "L":
                return "ltr"
            if kind in {"R", "AL"}:
                return "rtl"
    return direction


def paragraph_runs(text: str) -> Iterator[tuple[int, int, str]]:
    """Yield merged direction ranges covering text without changing offsets."""
    offset = 0
    run_start = 0
    previous = "ltr"
    # U+2028, form feed and vertical tab are line/segment breaks, not bidi
    # paragraph breaks. In particular, isolates can continue across them.
    ends = chain((match.end() for match in _PARAGRAPH_END.finditer(text)), (len(text),))
    for end in ends:
        if end == offset:
            continue
        direction = first_strong_direction(text[offset:end], previous)
        if offset and direction != previous:
            yield run_start, offset, previous
            run_start = offset
        previous = direction
        offset = end
    if offset:
        yield run_start, offset, previous


def heading_keep_ranges(text: str, headings: list[tuple[int, int]]) -> Iterator[tuple[int, int]]:
    """Mark consecutive headings and the first character of their body text."""
    if not headings:
        return
    nonspace = re.compile(r"\S")
    first, end = headings[0]
    for start, stop in headings[1:]:
        if start > end:
            body = nonspace.search(text, end, start)
            if body is not None:
                yield first, body.end()
                first = start
        end = max(end, stop)
    body = nonspace.search(text, end)
    if body is not None:
        yield first, body.end()


def document_is_rtl(book):
    """Sample several chapters so a Latin cover does not decide the layout."""
    language = (book.language or "").lower().replace("_", "-").split("-")[0]
    if language in {"ar", "fa", "he", "iw", "ur", "yi", "ps", "dv", "syr", "ug", "sd"}:
        return True
    rtl = ltr = 0
    for chapter in book.chapters[:16]:
        for char in chapter.text[:2048]:
            direction = unicodedata.bidirectional(char)
            rtl += direction in {"R", "AL"}
            ltr += direction == "L"
        if rtl + ltr >= 8192:
            break
    return rtl > ltr


_RUSSIAN_WORD = re.compile(r"(?<![\w@./\-])[А-ЯЁа-яё][а-яё]{8,63}(?![\w@/\-])")
_VOWEL = re.compile("[аеёиоуыэюя]")


def discretionary_breaks(chapter, language):
    """Conservative syllable hints for Russian prose, in original text coordinates."""
    if language.lower().split("-")[0] not in ("ru", "", "und"):
        return ()
    # Bound auxiliary layout memory for huge single-chapter imports. Pango
    # retains its native line breaking when the extra hints would be costly.
    if len(chapter.text) > 2_000_000:
        return ()
    excluded = sorted([*chapter.code_ranges, *((a, b) for a, b, _ in chapter.headings),
                       *((a, b) for a, b, kind in chapter.literary_blocks if kind in ("verse", "stanza")),
                       *((n.start, n.end) for n in (*chapter.links, *chapter.footnotes)),
                       *((img.offset, img.offset) for img in chapter.images)])
    index = 0
    points = []
    for match in _RUSSIAN_WORD.finditer(chapter.text):
        while index < len(excluded) and excluded[index][1] <= match.start():
            index += 1
        if index < len(excluded) and excluded[index][0] < match.end():
            continue
        word = match.group().lower()
        vowels = [m.start() for m in _VOWEL.finditer(word)]
        for left, right in zip(vowels, vowels[1:]):
            # Keep й, ь and ъ with the preceding letter, and leave at least
            # three characters on either side. Avoid ambiguous long clusters.
            if not 2 <= right - left <= 4:
                continue
            cut = right - 1
            if right - left == 4 and word[cut-1:right] in ("кр", "пр", "тр", "бр", "гр", "др", "пл", "кл"):
                cut -= 1
            if word[cut] in "йьъ":
                cut += 1
            if 3 <= cut <= len(word) - 3:
                points.append(match.start() + cut)
        if len(points) > 65000:
            return ()
    return tuple(points)


def with_discretionary_breaks(text, points):
    if not points:
        return text
    return "\u00ad".join(text[a:b] for a, b in zip(chain((0,), points), chain(points, (len(text),))))
