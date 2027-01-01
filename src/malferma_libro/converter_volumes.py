"""Split a verified EPUB at structural boundaries without editing the source."""

import re
from bisect import bisect_left, bisect_right
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from .books import Book, Footnote, NavigationEntry, load_book
from .converter_text_check import flow_signature
from .epub_converter import ConversionError, _Phase, write_epub
from .i18n import _
from .tasks import check_cancel, report_progress

MAX_VOLUMES = 20


def _label(number):
    return _("Volume {number}").format(number=number)


def _protected(chapter):
    spans = [(s.start, s.end) for s in (*chapter.links, *chapter.footnotes)]
    spans.extend(chapter.code_ranges)
    spans.extend((a, b) for a, b, _ in (*chapter.literary_blocks, *chapter.headings))
    for image in chapter.images:
        if image.caption:
            start, end = image.caption
            # A caption can precede its image; keep both on the same side.
            spans.append((min(start, image.offset), max(end, image.offset + 1)))
    return sorted(spans)


def _safe_offsets(chapter, offsets):
    """Only paragraph starts outside notes, links, verse, code and captions."""
    text = chapter.text
    spans = iter(_protected(chapter))
    current = next(spans, None)
    for offset in offsets:
        if not 0 < offset < len(text) or text[offset - 1] != "\n" or text[offset] == "\n":
            continue
        while current and current[1] <= offset:
            current = next(spans, None)
        if current is None or current[0] >= offset:
            yield offset


def _boundaries(book, count, cancel):
    if type(count) is not int or not 2 <= count <= MAX_VOLUMES:
        raise ConversionError(_("Invalid conversion options."))
    ends = [0]
    for ch in book.chapters:
        ends.append(ends[-1] + max(1, len(ch.text)))
    # Prefer the highest TOC level with enough independent starts. Front
    # matter before the first entry belongs to the first volume.
    ranks = {}
    for entry in book.outline:
        if 0 <= entry.chapter < len(book.chapters):
            entries = ranks.setdefault(entry.chapter, {})
            entries[entry.offset] = min(entry.level, entries.get(entry.offset, entry.level))
    points = {}
    for i, entries in ranks.items():
        check_cancel(cancel)
        for offset in _safe_offsets(book.chapters[i], sorted(entries)):
            points[ends[i] + offset] = entries[offset]
        if 0 in entries:
            points[ends[i]] = entries[0]
    candidates = []
    for rank in sorted(set(points.values())):
        candidates = sorted(p for p, level in points.items() if level <= rank)[1:]
        if len(candidates) >= count - 1:
            break
    if len(candidates) < count - 1:
        candidates = sorted(set(ends[1:-1]).union(p for p in points if p))
    if len(candidates) < count - 1:
        # Keep only a bounded sample of paragraph breaks in very large books.
        stride = max(1, ends[-1] // 10000)
        last = -stride
        for i, chapter in enumerate(book.chapters):
            check_cancel(cancel)
            offsets = (m.end() for m in re.finditer(r"\n{2,}", chapter.text))
            for offset in _safe_offsets(chapter, offsets):
                position = ends[i] + offset
                if position - last >= stride:
                    candidates.append(position)
                    last = position
        candidates = sorted(set(candidates))
    if len(candidates) < count - 1:
        raise ConversionError(_("Not enough sections or paragraphs for this many volumes."))
    cuts = [(0, 0)]
    lo = 0
    for number in range(1, count):
        target = ends[-1] * number / count
        hi = len(candidates) - (count - number)
        index = bisect_left(candidates, target, lo, hi)
        if index > lo and target - candidates[index - 1] <= candidates[index] - target:
            index -= 1
        chapter = bisect_right(ends, candidates[index]) - 1
        cuts.append((chapter, candidates[index] - ends[chapter]))
        lo = index + 1
    return [*cuts, (len(book.chapters), 0)]


def _slice(chapter, start, stop):
    """Retain the original coordinate system until each range has been clipped."""
    end = len(chapter.text) if stop is None else stop

    def inside(pos):
        return start <= pos and (stop is None or pos < stop)

    def spans(ranges):
        return [(max(a, start) - start, min(b, end) - start, *rest)
                for a, b, *rest in ranges if a < end and b > start]

    def shifted(item):
        return replace(item, start=item.start - start, end=item.end - start)

    images = []
    for image in chapter.images:
        if inside(image.offset):
            caption = tuple(n - start for n in image.caption) if image.caption else None
            images.append(replace(image, offset=image.offset - start, caption=caption))
    return replace(
        chapter, text=chapter.text[start:end], images=images,
        anchors={k: v - start for k, v in chapter.anchors.items() if inside(v)},
        links=[shifted(link) for link in chapter.links if inside(link.start)],
        footnotes=[shifted(note) for note in chapter.footnotes if inside(note.start)],
        headings=spans(chapter.headings), literary_blocks=spans(chapter.literary_blocks),
        conversion_styles=spans(chapter.conversion_styles), code_ranges=spans(chapter.code_ranges),
        source_pages=[(p - start, n) for p, n in chapter.source_pages if inside(p)],
        display_inserts=[(p - start, s) for p, s in chapter.display_inserts if inside(p)],
        display_title=chapter.display_title if not start else "",
    )


def volumes(book, count, cancel=None):
    cuts = _boundaries(book, count, cancel)
    entries = book.outline or [
        NavigationEntry(ch.title, i, level=ch.level) for i, ch in enumerate(book.chapters)
    ]
    titles = {(e.chapter, e.offset): e.title for e in entries}
    positions = sorted(titles)
    for number, (begin, end) in enumerate(pairwise(cuts), 1):
        first, offset = begin
        chapters = []
        for i in range(first, end[0] + bool(end[1])):
            check_cancel(cancel)
            start = offset if i == first else 0
            chapter = _slice(book.chapters[i], start, end[1] if i == end[0] else None)
            if start:
                chapter.title = titles.get(begin) or _label(number)
            links = []
            for link in chapter.links:
                if link.chapter is None:
                    links.append(link)
                    continue
                target = (link.chapter, link.offset)
                if begin <= target < end:
                    links.append(replace(link, chapter=link.chapter - first,
                                         offset=link.offset - (offset if link.chapter == first else 0)))
                elif 0 <= link.chapter < len(book.chapters):
                    other = bisect_right(cuts, target)
                    preceding = bisect_right(positions, target) - 1
                    title = book.chapters[link.chapter].title
                    if preceding >= 0 and positions[preceding] >= cuts[other - 1]:
                        title = titles[positions[preceding]] or title
                    chapter.footnotes.append(Footnote(link.start, link.end, f"{_label(other)} · {title}"))
            chapter.links = links
            chapters.append(chapter)
        outline = [
            replace(e, chapter=e.chapter - first, offset=e.offset - (offset if e.chapter == first else 0))
            for e in entries if begin <= (e.chapter, e.offset) < end
        ]
        if not outline or outline[0].chapter or outline[0].offset:
            outline.insert(0, NavigationEntry(chapters[0].title, 0))
        publication = dict(book.publication)
        publication.pop("isbn", None)
        publication.update(series=book.title[:512], volume=str(number))
        yield Book(f"{book.title} · {_label(number)}", book.author, chapters, "EPUB",
                   outline=outline, cover=book.cover, language=book.language, publication=publication)


def write_volumes(source, root, count, options, token, summarize):
    book = load_book(source, cancel=token, for_conversion=True)
    results = []
    for i, part in enumerate(volumes(book, count, token)):
        path = root / f"volume-{i + 1}.epub"
        fixed = all(not ch.text and len(ch.images) == 1 for ch in part.chapters)
        opened = write_epub(part, path, css_template=options.css_template, fixed_layout=fixed,
                            cancel=_Phase(token, i / count, 1 / count))
        if flow_signature(part.chapters, token) != flow_signature(opened.chapters, token):
            raise ConversionError(_("Text was lost during paragraph reconstruction."))
        results.append(summarize(path, opened))
        report_progress(token, i + 1, count)
    return {"volumes": results, "warnings": book.conversion_warnings[:10]}


def convert_volumes(library, source, options, count, *, cancel, folder=None):
    from .converter_batch import ConversionBatch, _save_unique, source_options
    from .converter_process import run_converter

    local = source_options(source, options, single=True)
    language = library.settings.get("interface_language", "en")
    result = ConversionBatch([], [])
    with TemporaryDirectory(prefix="libro-volumes-") as directory:
        root = Path(directory)
        phase = _Phase(cancel, 0, 0.5)
        callback = getattr(cancel, "on_cover", None)
        if callback:
            phase.on_cover = lambda *args: callback(0, *args)
        summary = run_converter(source.path, root, local, cancel=phase, source_name=source.source_name,
                                toc=source.toc, interface_language=language)
        parts = root / "parts"
        parts.mkdir()
        output = run_converter(root / "converted.epub", parts, local, cancel=_Phase(cancel, 0.5, 0.45),
                               volumes=count, interface_language=language)
        if len(output["volumes"]) != count:
            raise ConversionError(_("Invalid converted EPUB metadata."))
        for warning in [*summary["warnings"], *output["warnings"]]:
            result.warnings.append((summary["title"], warning))
        for number, item in enumerate(output["volumes"], 1):
            check_cancel(cancel)
            path = parts / f"volume-{number}.epub"
            if folder is not None:
                saved = _save_unique(path, f"{number:02d} - {item['title']}", Path(folder), cancel, {})
                result.exported.append(saved)
                key = str(saved)
            else:
                previous = library.find(item["sha256"])
                record = library.import_verified_epub(path, item, cancel=cancel)
                result.imported.append(record)
                result.duplicates += int(previous is record)
                key = record["id"]
            result.reports.append((key, item["title"], item["quality"]))
            result.warnings.extend((item["title"], warning) for warning in item["warnings"])
            report_progress(cancel, 0.95 + 0.05 * number / count, 1)
    return result
