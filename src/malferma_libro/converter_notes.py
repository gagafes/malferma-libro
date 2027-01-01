"""Join printed notes across neighbouring PDF pages before chapter reflow.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from dataclasses import dataclass, replace
import re
from statistics import median

from .converter_hyphens import word_break
from .converter_reflow import Line, _FOLIO, _NOTE_DEFINITION, _marker
from .tasks import check_cancel


_CONTINUED = re.compile(
    r"\((?:continued|продолжение|продовження|fortsetzung)\)\s+(?=\S)", re.I
)


@dataclass(frozen=True)
class _Row:
    line: Line
    start: int
    end: int


def _footer(layout, blocks):
    """Only take the contiguous small-print band below ordinary body text."""
    if not layout or not blocks:
        return []
    boundary = layout.height * 0.68
    heights = [line.height for line in layout.lines() if line.bottom < boundary]
    if not heights:
        return []
    typical = median(heights)
    rows = []
    pos = 0
    for block in blocks:
        for line, local in zip(block.lines, block.line_offsets):
            if line.y > layout.height * 0.90 and _FOLIO.fullmatch(line.text):
                continue
            if line.y < boundary or line.height > typical * 0.88 or block.heading or block.sidebar:
                rows.clear()
            elif line.height > 0:
                start = pos + local
                rows.append(
                    _Row(
                        line, start, min(start + len(line.text), pos + len(block.text))
                    )
                )
        pos += len(block.text) + 2
    return rows


def _matches(first, line):
    return (
        abs(first.height - line.height) <= first.height * 0.14
        and abs(first.x - line.x) <= first.height * 3
    )


def _continuation(rows, previous, key):
    if not rows:
        return [], 0
    first = rows[0].line.text
    definition = _NOTE_DEFINITION.match(first)
    skip = 0
    if definition:
        marker = _marker(next(v for v in definition.groups()[:3] if v))
        label = _CONTINUED.match(definition[4])
        if marker != key or not label:
            return [], 0
        skip = definition.start(4) + label.end()
    elif (
        not (first[0].islower() or (
            first[0].isupper() and len(first) > 2 and first[1].islower()
            and previous.text.rstrip().endswith((",", ":", "—", "–", ";", "«", "“"))
        ))
        or re.match(
            r"^(?:рис\.|табл\.|fig\.|figure\b|source:|источник:|https?://|www\.)", first, re.I
        )
        or previous.text.rstrip("»”’'\")]").endswith((".", "!", "?", "…"))
    ):
        return [], 0
    result = []
    for row in rows:
        line = row.line
        if result and (
            _NOTE_DEFINITION.match(line.text)
            or re.match(r"^(?:\[?\d+\]?|[*∗†‡§¶])$", line.text)
        ):
            break
        if not _matches(previous, line):
            break
        if (
            result
            and not -0.5 * line.height
            <= line.y - result[-1].line.bottom
            <= 1.5 * line.height
        ):
            break
        result.append(row)
    return result, skip


def _assemble(chapters, fragments, words):
    """Use original character offsets to carry PDF emphasis into the pop-up."""
    parts, styles = [], []
    length = 0
    last_end = None
    for index, rows, skip in fragments:
        chapter = chapters[index]
        for row in rows:
            start = row.start + skip
            skip = 0
            text = chapter.text[start : row.end]
            if parts and last_end != (index, start):
                cut = word_break(parts[-1], text, words)
                if cut:
                    parts[-1] = parts[-1][:-1]
                    length -= 1
                    styles = [(a, min(b, length), tag) for a, b, tag in styles if a < length]
                elif cut is None:
                    parts.append(" ")
                    length += 1
            last_end = index, row.end
            for a, b, tag in chapter.conversion_styles:
                left, right = max(start, a), min(row.end, b)
                if left < right:
                    styles.append((length + left - start, length + right - start, tag))
            parts.append(text)
            length += len(text)
    return "".join(parts), tuple(styles)


def _detach(chapter, spans):
    """Remove only complete, unambiguous paragraphs already copied to notes."""
    for start, end in sorted(spans, reverse=True):
        text = chapter.text
        if start < 2 or text[start - 2 : start] != "\n\n":
            continue
        if end != len(text) and text[end : end + 2] != "\n\n":
            continue
        # Avoid moving any anchors or other content with geometry of its own.
        if (
            chapter.links
            or chapter.images
            or chapter.literary_blocks
            or any(b > start for _, b, _ in chapter.headings)
            or any(n.end > start for n in chapter.footnotes)
        ):
            continue
        distance = end - start + 2
        chapter.text = text[: start - 2] + text[end:]
        chapter.conversion_styles = [
            (a, b, tag) if b <= start else (a - distance, b - distance, tag)
            for a, b, tag in chapter.conversion_styles
            if b <= start or a >= end
        ]


def join_printed_notes(chapters, layouts, blocks, cancel, words=()):
    """Require a resolved callout, unfinished definition and matching next band."""
    protected = {
        link.chapter for ch in chapters for link in ch.links if link.chapter is not None
    }
    cuts = {}
    for i, chapter in enumerate(chapters[:-1]):
        check_cancel(cancel)
        if not chapter.footnotes:
            continue
        rows = _footer(layouts[i], blocks[i])
        if not rows:
            continue
        for j in reversed(range(len(rows))):
            match = _NOTE_DEFINITION.match(rows[j].line.text)
            if match:
                break
        else:
            continue
        rows = rows[j:]
        key = _marker(next(v for v in match.groups()[:3] if v))
        body = match[4]
        for before, after in zip(rows, rows[1:]):
            body += ("" if before.end == after.start else " ") + after.line.text
        refs = [
            n
            for n in chapter.footnotes
            if n.text == body
            and _marker(chapter.text[n.start : n.end].strip("[]")) == key
        ]
        if not refs or _CONTINUED.match(match[4]):
            continue
        fragments = [(i, rows, match.start(4))]
        previous = rows[-1].line
        for k in range(i + 1, len(chapters)):
            check_cancel(cancel)
            band = _footer(layouts[k], blocks[k])
            tail, skip = _continuation(band, previous, key)
            if not tail:
                break
            fragments.append((k, tail, skip))
            previous = tail[-1].line
            if len(tail) < len(band):
                break
        if len(fragments) == 1:
            continue
        text, styles = _assemble(chapters, fragments, words)
        targets = {n.start for n in refs}
        chapter.footnotes = [
            replace(n, text=text, styles=styles) if n.start in targets else n
            for n in chapter.footnotes
        ]
        for k, fragment, _ in fragments:
            # A skipped folio or other source text must never be cut with a note.
            if k not in protected and all(
                not chapters[k].text[left.end : right.start].strip()
                for left, right in zip(fragment, fragment[1:])
            ):
                cuts.setdefault(k, []).append((fragment[0].start, fragment[-1].end))
    for k, spans in cuts.items():
        _detach(chapters[k], spans)


def link_deferred_notes(chapters, footers, cancel):
    """Resolve a callout whose entire definition was printed one page later."""
    from itertools import islice

    from .books import Footnote
    from .converter_ocr import callouts

    for i, target in enumerate(chapters[1:]):
        check_cancel(cancel)
        footer = footers[i + 1]
        # Do not interpret citations inside another printed note as callouts.
        key, body = footer.key, footer.body
        pending = footers[i].unresolved
        if pending is not None and key not in pending:
            continue
        source = chapters[i]
        if (not body or _CONTINUED.match(body) or not target.text
                or any(n.text == body for n in target.footnotes)):
            continue
        refs = (m for m, number in callouts(source.text) if number == key)
        matches = list(islice(refs, 2))
        if len(matches) != 1:
            continue
        ref = Footnote(*matches[0].span(), body)
        if (any(item.start < ref.end and item.end > ref.start
                for item in (*source.links, *source.footnotes))
                or any(a < ref.end and b > ref.start
                       for a, b, _ in (*source.headings, *source.literary_blocks))):
            continue
        source.footnotes.append(ref)
        source.footnotes.sort(key=lambda note: note.start)
