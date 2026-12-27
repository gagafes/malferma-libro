"""Conservative document reflow using Poppler's reading-order blocks.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from statistics import median

from .books import NavigationEntry, _local, _xml
from .tasks import check_cancel, report_progress

_HEADING = re.compile(
    r"(?i)^(?:chapter|part|book|section|глава|часть|розділ|частина|kapitel|teil|chapitre|partie|cap[ií]tulo)\s+(?:\d{1,4}|[IVXLCDM]{1,12})(?:\s*[:.\-–—].{0,180})?$"
)
_LIST = re.compile(r"^(?:[•◦▪‣⁃–—]|\d{1,4}[.)]|[a-zA-Zа-яА-Я][.)])\s")
_FOLIO = re.compile(r"^(?:[-–—]\s*)?([0-9]{1,5})(?:\s*[-–—])?$")


@dataclass(frozen=True)
class Line:
    text: str
    x: float
    y: float
    right: float
    bottom: float
    words: tuple = ()

    @property
    def height(self):
        return self.bottom - self.y


@dataclass
class Page:
    width: float
    height: float
    blocks: list[list[Line]]

    def lines(self):
        return [line for block in self.blocks for line in block]


@dataclass(frozen=True)
class Paragraph:
    text: str
    heading: bool = False
    literal: bool = False
    y: float = 0.0
    bottom: float = 0.0
    x: float = 0.0
    lines: tuple = ()
    line_offsets: tuple = ()


def _bounds(node, keys):
    values = tuple(float(node.attrib[k]) for k in keys)
    if not all(math.isfinite(x) and abs(x) <= 100000 for x in values):
        raise ValueError("Invalid PDF text geometry")
    return values


def parse_bbox(raw):
    """No embedded XML entities; use the same bounded XML reader as EPUB."""
    root = _xml(raw, "PDF text layout", allow_doctype=True)
    result = []
    for node in root.iter():
        if _local(node.tag) != "page":
            continue
        width, height = _bounds(node, ("width", "height"))
        if width <= 0 or height <= 0:
            raise ValueError("Invalid PDF page geometry")
        blocks = []
        # Poppler's flows are in reading order, unlike -layout text, which
        # interleaves separate columns on the same baseline.
        for block in node.iter():
            if _local(block.tag) != "block":
                continue
            lines = []
            for item in block:
                if _local(item.tag) != "line":
                    continue
                coordinates = _bounds(item, ("xMin", "yMin", "xMax", "yMax"))
                words = []
                for word in item:
                    if _local(word.tag) != "word":
                        continue
                    value = " ".join("".join(word.itertext()).split())
                    if value:
                        box = _bounds(word, ("xMin", "yMin", "xMax", "yMax"))
                        words.append((value, *box))
                text = " ".join(w[0] for w in words)
                if (
                    text
                    and coordinates[2] >= coordinates[0]
                    and coordinates[3] > coordinates[1]
                ):
                    lines.append(Line(text, *coordinates, tuple(words)))
            if lines:
                blocks.append(lines)
        result.append(Page(width, height, blocks))
    return result


def read_pdf_layouts(document, first, last, cancel):
    """Batch Poppler extraction; bound each helper's output and memory."""
    from .pdf import _run

    pages = []
    total_lines = total_chars = 0
    for start in range(first, last, 8):
        check_cancel(cancel)
        end = min(last, start + 8)
        try:
            raw = _run(
                "pdftotext",
                [
                    "-f",
                    str(start + 1),
                    "-l",
                    str(end),
                    "-enc",
                    "UTF-8",
                    "-bbox-layout",
                    *document._password_arguments(),
                    str(document.path),
                    "-",
                ],
                limit=16 * 1024 * 1024,
            )
            chunk = parse_bbox(raw)
        except (KeyError, ValueError, OSError):
            chunk = []
        pages.extend(chunk if len(chunk) == end - start else [None] * (end - start))
        # Never retain giant layout objects for an arbitrarily large scan.
        for page in chunk:
            for block in page.blocks:
                total_lines += len(block)
                total_chars += sum(len(line.text) for line in block)
        report_progress(cancel, end - first, last - first)
        if total_lines > 250000 or total_chars > 24 * 1024 * 1024:
            return [None] * (last - first)
    return pages


def _margin(page, block):
    # Only isolated short blocks near the physical paper edges; actual body
    # paragraphs and headings remain untouched even if repeated verbatim.
    if len(block) != 1 or len(block[0].text) > 120:
        return None
    line = block[0]
    if line.y < page.height * 0.075:
        return "top"
    if line.bottom > page.height * 0.925:
        return "bottom"
    return None


def remove_running_margins(pages):
    """Remove only recurring margin labels and a consistent folio sequence."""
    present = sum(page is not None and bool(page.blocks) for page in pages)
    if present < 3:
        return
    repeated = Counter()
    folios = Counter()
    candidates = []
    for index, page in enumerate(pages):
        if page is None:
            continue
        seen = set()
        seen_folios = set()
        for block in page.blocks:
            region = _margin(page, block)
            if region is None:
                continue
            line = block[0]
            text = line.text.casefold()
            key = (region, text)
            # Do not delete numbered chapter labels or other changing text.
            if _HEADING.fullmatch(line.text):
                continue
            number = _FOLIO.fullmatch(text)
            if number:
                sequence = (region, int(number.group(1)) - index)
                seen_folios.add(sequence)
                candidates.append((index, block, sequence, True))
            else:
                seen.add(key)
                candidates.append((index, block, key, False))
        repeated.update(seen)
        folios.update(seen_folios)
    threshold = max(3, math.ceil(present * 0.66))
    for index, block, key, numeric in candidates:
        if (folios if numeric else repeated)[key] >= threshold:
            pages[index].blocks.remove(block)


def _make_paragraph(lines, *, heading=False, literal=False):
    """Join physical hyphenated lines while keeping exact offset mapping.

    A real hard hyphen remains, and a discretionary soft hyphen disappears.
    No dictionary guess is allowed to silently change a printed word.
    """
    parts, offsets = [], []
    length = 0
    for index, line in enumerate(lines):
        if index:
            previous = parts[-1]
            join = (
                not literal
                and line.text
                and line.text[0].islower()
                and previous
                and previous[-1] in {"-", "\u00ad", "\u2010"}
            )
            if join and previous.endswith("\u00ad"):
                parts[-1] = previous[:-1]
                length -= 1
            separator = "\n" if literal else "" if join else " "
            if separator:
                parts.append(separator)
                length += len(separator)
        offsets.append(length)
        parts.append(line.text)
        length += len(line.text)
    return Paragraph(
        "".join(parts),
        heading,
        literal,
        lines[0].y,
        lines[-1].bottom,
        lines[0].x,
        tuple(lines),
        tuple(offsets),
    )


def paragraphs(page):
    """Reconstruct paragraphs without silently rewriting words.

    Respect explicit blocks, indent, vertical gaps, list marks, short verse,
    and explicit chapter headings. Retain suspicious short lines literally.
    """
    lines = page.lines()
    if not lines:
        return []
    body_height = median(line.height for line in lines)
    result = []
    for block in page.blocks:
        left = min(line.x for line in block)
        right = max(line.right for line in block)
        width = max(right - left, 1)
        typical = median(line.height for line in block)
        if (
            len(block) >= 3
            and max(line.x for line in block) - left < typical
            and all(
                len(line.text) <= 42 and not _LIST.match(line.text) for line in block
            )
            and max(line.right - line.x for line in block) < page.width * 0.42
        ):
            result.append(_make_paragraph(block, literal=True))
            continue
        buffer = []
        previous = None
        for line in block:
            explicit = bool(_HEADING.fullmatch(line.text))
            large = line.height > body_height * 1.28 and len(line.text) <= 160
            if explicit or large:
                if buffer:
                    result.append(_make_paragraph(buffer))
                    buffer = []
                result.append(_make_paragraph([line], heading=True))
                previous = None
                continue
            # A paragraph may start indented but its continuation returns to
            # the column margin. A later indent marks a new paragraph.
            split = previous and (
                line.y - previous.bottom > typical * 0.72
                or (
                    line.x - left > typical * 0.65
                    and line.x - previous.x > typical * 0.55
                )
                or _LIST.match(line.text)
                or (
                    previous.right < left + width * 0.62
                    and previous.text.endswith((".", "!", "?", ":", "»", "”"))
                )
            )
            if split and buffer:
                result.append(_make_paragraph(buffer))
                buffer = []
            buffer.append(line)
            previous = line
        if buffer:
            result.append(_make_paragraph(buffer))
    return result


_NOTE_DEFINITION = re.compile(
    r"^(?:\[([1-9][0-9]{0,3})\]|([1-9][0-9]{0,3})[.)]?|([*∗†‡§¶]))\s+(.+)$"
)
_NOTE_REFERENCE = re.compile(r"\[([1-9][0-9]{0,3})\]")
_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def _marker(value):
    return value.replace("∗", "*").translate(_SUPER)


def _printed_footnotes(page, blocks, text):
    """Match unambiguous numbered/symbol references to small-font bottom notes.
    Original note bodies remain in the document. No inference from bare
    ordinary numbers, ambiguous duplicate definitions or bibliography alone.
    """
    from .books import Footnote

    lines = page.lines()
    if not lines:
        return []
    body_lines = [line for line in lines if line.bottom < page.height * 0.68]
    if not body_lines:
        return []
    typical = median(line.height for line in body_lines)
    definitions = {}
    ranges = []
    offsets = []
    offset = 0
    for block in blocks:
        for line, local in zip(block.lines, block.line_offsets):
            offsets.append((line, offset + local))
        offset += len(block.text) + 2
    current = None
    prev = None
    for line, offset in offsets:
        match = _NOTE_DEFINITION.match(line.text)
        small = line.y >= page.height * 0.68 and line.height <= typical * 0.88
        marker_only = re.fullmatch(
            r"[*∗†‡§¶]|\[([1-9][0-9]{0,3})\]|[1-9][0-9]{0,3}", line.text
        )
        if small and marker_only:
            number = _marker(marker_only[1] or marker_only[0])
            definitions[number] = None if number in definitions else ""
            current = number
            ranges.append((offset, offset + len(line.text)))
        elif small and match:
            number = _marker(next(group for group in match.groups()[:3] if group))
            definitions[number] = None if number in definitions else match[4].strip()
            current = number
            ranges.append((offset, offset + len(line.text)))
        elif (
            current is not None
            and prev is not None
            and line.y >= page.height * 0.68
            and (
                (small or line.height <= typical * 0.95)
                and (
                    -typical * 0.6
                    <= line.y - prev.bottom
                    <= max(typical, prev.height) * 1.3
                )
                and abs(line.x - prev.x) < typical * 3
            )
        ):
            if definitions.get(current) is not None:
                definitions[current] = (definitions[current] + " " + line.text).strip()
            ranges.append((offset, offset + len(line.text)))
        else:
            current = None
        prev = line
    notes = []

    def add(a, b, key):
        if any(start <= a < end for start, end in ranges):
            return
        note = definitions.get(key)
        if note:
            notes.append(Footnote(a, b, note))

    for match in _NOTE_REFERENCE.finditer(text):
        add(match.start(), match.end(), match[1])
    for line, offset in offsets:
        if not line.words or line.y >= page.height * 0.68:
            continue
        base = median(b - y for word, x, y, r, b in line.words)
        baseline = max(b for word, x, y, r, b in line.words)
        local = offset
        for word, x, y, r, b in line.words:
            key = _marker(word)
            explicit_symbol = bool(re.fullmatch(r"[*∗†‡§¶]|[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,4}", word))
            raised = b - y <= base * 0.86 and b < baseline - base * 0.08
            if (
                explicit_symbol or (raised and re.fullmatch(r"[1-9][0-9]{0,3}", key))
            ) and key in definitions:
                add(local, local + len(word), key)
            local += len(word) + 1
    return sorted(
        {(note.start, note.end, note.text): note for note in notes}.values(),
        key=lambda n: n.start,
    )


def _continuation(previous, current):
    return (
        previous
        and current
        and not previous.endswith((".", "!", "?", ":", ";", "»", "”", '"'))
        and current[0].islower()
        and not _LIST.match(current)
    )


def combine_pages(chapters, outline, cancel):
    """Group adjacent physical text pages into readable logical chapters.

    Bookmarks and detected headings start new chapter files; a bounded chunk
    size avoids huge XHTML files. Keep per-page anchors for original outline.
    """
    from .books import BookLink

    original_links = [list(ch.links) for ch in chapters]
    starts = {entry.chapter for entry in outline if entry.offset == 0}
    output, mapping, inferred = [], {}, []
    length_limit = 100000
    for index, page in enumerate(chapters):
        check_cancel(cancel)
        heading_at_start = bool(page.headings and page.headings[0][0] == 0)
        if (
            not output
            or index in starts
            or heading_at_start
            or page.images
            or output[-1].images
            or len(output[-1].text) + len(page.text) > length_limit
            or not page.text
            or not output[-1].text
        ):
            mapping[index] = (len(output), 0)
            output.append(page)
        else:
            current = output[-1]
            separator = (
                ("" if current.text.endswith(("-", "\u2010", "\u00ad")) else " ")
                if _continuation(current.text, page.text)
                else "\n\n"
            )
            offset = len(current.text) + len(separator)
            mapping[index] = (len(output) - 1, offset)
            current.text += separator + page.text
            current.source_pages.extend((pos + offset, number) for pos, number in page.source_pages)
            current.headings.extend(
                (a + offset, b + offset, c) for a, b, c in page.headings
            )
            current.conversion_styles.extend(
                (a + offset, b + offset, c) for a, b, c in page.conversion_styles
            )
            from .books import Footnote

            current.footnotes.extend(
                Footnote(n.start + offset, n.end + offset, n.text)
                for n in page.footnotes
            )
        chapter, offset = mapping[index]
        # On a newly appended page, its own headings are still local. On a
        # merged page, use original page-local ranges, then map to output.
        for start, end, level in page.headings:
            # Only explicit numbered chapters become inferred TOC entries.
            label = page.text[start:end]
            if _HEADING.fullmatch(label):
                inferred.append(
                    NavigationEntry(
                        label, chapter, offset + start, level=max(0, level - 1)
                    )
                )
    for chapter in output:
        chapter.links = []
    for index, links in enumerate(original_links):
        chapter, offset = mapping[index]
        for link in links:
            if link.chapter is None:
                output[chapter].links.append(
                    BookLink(link.start + offset, link.end + offset, url=link.url)
                )
            elif link.chapter in mapping:
                target, target_offset = mapping[link.chapter]
                output[chapter].links.append(
                    BookLink(
                        link.start + offset,
                        link.end + offset,
                        target,
                        target_offset + link.offset,
                    )
                )
    if outline:
        entries = [
            NavigationEntry(
                e.title,
                mapping[e.chapter][0],
                mapping[e.chapter][1] + e.offset,
                e.level,
                e.kind,
            )
            for e in outline
        ]
    else:
        entries = inferred or [
            NavigationEntry(ch.title, i) for i, ch in enumerate(output)
        ]
    return output, entries


def page_text(blocks, illustrations=(), page=None):
    from .illustrations import InlineImage

    pieces, headings, positions = [], [], []
    offset = 0
    for paragraph in blocks:
        if pieces:
            offset += 2
        positions.append((paragraph, offset))
        pieces.append(paragraph.text)
        if paragraph.heading:
            headings.append((offset, offset + len(paragraph.text), 1))
        offset += len(paragraph.text)
    text = "\n\n".join(pieces)
    images = []
    for x, y, right, bottom, image in illustrations:
        if positions:
            # Prefer the nearest block in the same column, then the vertical
            # reading position. Attach before a following block or after an
            # earlier one, never within a word.
            paragraph, start = min(
                positions,
                key=lambda p: (
                    min(abs(p[0].bottom - y), abs(p[0].y - bottom))
                    + min(abs(p[0].x - x), 150) * 0.35
                ),
            )
            offset = start + len(paragraph.text) if paragraph.y < y else start
        else:
            offset = 0
        images.append(InlineImage(offset, image, alt="Illustration"))
    return (
        text,
        headings,
        sorted(images, key=lambda i: i.offset),
        (_printed_footnotes(page, blocks, text) if page is not None else []),
    )


def mapped_pdf_links(page, blocks, links, first, last):
    """Match authored link rectangles to complete words in reflowed text."""
    from .books import BookLink

    if not links:
        return []
    words = []
    offset = 0
    for block in blocks:
        for line, line_offset in zip(block.lines, block.line_offsets):
            local = offset + line_offset
            for word, x, y, r, b in line.words:
                words.append(
                    (
                        local,
                        local + len(word),
                        (x + r) / 2 / page.width,
                        (y + b) / 2 / page.height,
                    )
                )
                local += len(word) + 1
        offset += len(block.text) + 2
    result = []
    for link in links:
        if link.page is not None and not first <= link.page < last:
            continue
        selected = [
            (a, b)
            for a, b, x, y in words
            if link.x1 <= x <= link.x2 and link.y1 <= y <= link.y2
        ]
        if not selected:
            continue
        # A link rectangle spanning text in two disjoint columns must not
        # accidentally attach to all intervening prose.
        spans = []
        for a, b in selected:
            if spans and a - spans[-1][1] <= 1:
                spans[-1] = (spans[-1][0], b)
            else:
                spans.append((a, b))
        for a, b in spans:
            result.append(
                (
                    BookLink(
                        a,
                        b,
                        None if link.page is None else link.page - first,
                        url=link.url,
                    ),
                    link.top,
                )
            )
    return result


def map_link_target(page, blocks, top):
    if top is None or page is None or not blocks:
        return 0
    choices = []
    offset = 0
    for block in blocks:
        choices.append((abs(block.y / page.height - top), offset))
        offset += len(block.text) + 2
    return min(choices)[1]


def linked_endnote(source, target, link):
    """Recognize semantically labelled note destinations, rather than turning
    ordinary PDF citations and page links into false footnotes.
    """
    from .books import Footnote, _title_kind

    marker = source.text[link.start : link.end].strip()
    match = re.fullmatch(r"\[([1-9][0-9]{0,3})\]|([1-9][0-9]{0,3})|([*∗†‡§¶])", marker)
    if not match:
        return None
    key = _marker(next(group for group in match.groups() if group))
    paragraphs = target.text.split("\n\n")
    is_notes = _title_kind(target.title) == "notes" or bool(
        paragraphs and _title_kind(paragraphs[0]) == "notes"
    )
    if not is_notes:
        # Citation targets (e.g. a bibliography at the end of a paper) are
        # navigational links. Never recategorize them merely because the same
        # bracketed number begins the target paragraph.
        return None
    definitions = []
    for i, paragraph in enumerate(paragraphs):
        definition = _NOTE_DEFINITION.match(paragraph)
        if (
            definition
            and _marker(next(group for group in definition.groups()[:3] if group))
            == key
        ):
            body = definition[4].strip()
            for continuation in paragraphs[i + 1 :]:
                if (
                    _NOTE_DEFINITION.match(continuation)
                    or _title_kind(continuation)
                    or len(body) + len(continuation) > 32768
                ):
                    break
                body += "\n\n" + continuation
            definitions.append(body)
    if len(definitions) == 1 and definitions[0]:
        return Footnote(link.start, link.end, definitions[0])
    return None


def mapped_pdf_styles(blocks, styled_rectangles):
    """Map real source font attributes onto reflowed word positions."""
    if not styled_rectangles:
        return []
    rows = []
    for tag, x, y, r, b in styled_rectangles:
        if (
            tag in {"strong", "em"}
            and all(
                isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y, r, b)
            )
            and r > x
            and b > y
        ):
            rows.append((tag, x, y, r, b))
    by_tag = {"strong": [], "em": []}
    offset = 0
    for block in blocks:
        for line, line_offset in zip(block.lines, block.line_offsets):
            local = offset + line_offset
            candidates = [
                rect for rect in rows if rect[2] <= line.bottom and rect[4] >= line.y
            ]
            for word, x, y, r, b in line.words:
                for tag, a, t, c, d in candidates:
                    if a <= (x + r) / 2 <= c and t <= (y + b) / 2 <= d:
                        spans = by_tag[tag]
                        end = local + len(word)
                        if spans and local - spans[-1][1] <= 1:
                            spans[-1] = (spans[-1][0], end)
                        else:
                            spans.append((local, end))
                local += len(word) + 1
        offset += len(block.text) + 2
    return [(a, b, tag) for tag, spans in by_tag.items() for a, b in spans]
