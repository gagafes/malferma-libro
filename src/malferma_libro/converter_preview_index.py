"""One private EPUB per full preview. Only selected ranges cross the GTK boundary."""

import re
from bisect import bisect_right
from pathlib import Path
from tempfile import TemporaryDirectory

from .converter_process import run_converter
from .epub_converter import ConversionError
from .i18n import _
from .tasks import check_cancel


class PreviewSession:
    """Keep immutable inputs until the last outstanding worker releases them."""

    def __init__(self):
        self.directory = TemporaryDirectory(prefix="libro-review-")
        self.snapshot = None
        self.summary = None

    def close(self):
        self.directory.cleanup()

    def prepare(self, source, options, token, language):
        if self.summary is None:
            root = Path(self.directory.name)
            folder = root / "input"
            folder.mkdir()
            path = Path(source.path).resolve(strict=True)
            self.snapshot = folder / path.name
            self.summary = run_converter(
                path, root, options, cancel=token, source_name=source.source_name, retain_input=True,
                interface_language=language, toc=source.toc,
            )
        return self.snapshot, str(Path(self.directory.name) / "converted.epub")


def indexed_pages(book, fixed, start, count, target, token, *, include_index):
    """Map chapter offsets and original page anchors into the reopened EPUB."""
    from .converter_preview import _text_boundaries

    spans = []
    locations = []
    issues = []
    for i, chapter in enumerate(book.chapters):
        check_cancel(token)
        if fixed:
            marks = sorted((offset, int(key[5:])) for key, offset in chapter.anchors.items()
                           if re.fullmatch(r"page-[1-9][0-9]{0,6}", key))
        else:
            marks = [(a, len(spans) + j + 1)
                     for j, a in enumerate(_text_boundaries(chapter.text, chapter.footnotes)[:-1])]
        for j, (a, page) in enumerate(marks):
            b = marks[j + 1][0] if j + 1 < len(marks) else len(chapter.text)
            spans.append((chapter, a, b, page))
            locations.append((i, a))
            if include_index and chapter.text.find("\ufffd", a, b) >= 0:
                issues.append(page)

    def locate(i, offset):
        index = bisect_right(locations, (i, offset)) - 1
        if index >= 0 and locations[index][0] == i:
            return spans[index][3]
        return None

    entries = []
    if include_index:
        for entry in book.outline:
            page = locate(entry.chapter, entry.offset)
            if page is not None:
                entries.append((entry.title[:120], page, entry.chapter, entry.offset))
        if not entries:
            for i, chapter in enumerate(book.chapters):
                page = locate(i, 0)
                if page is not None:
                    entries.append((chapter.title[:120], page, i, 0))
    if not spans or not spans[0][3] <= start <= spans[-1][3]:
        raise ConversionError(_("Invalid page range."))
    selected = []
    for chapter, a, b, page in spans:
        if start <= page < start + count:
            if target and page == start:
                i, offset = target
                if book.chapters[i] is chapter and a <= offset < b:
                    # A chapter jump must not clip a clickable callout.
                    a = next((note.start for note in chapter.footnotes
                              if a <= note.start < offset < note.end <= b), offset)
            selected.append((chapter, a, b))
    return selected, spans[-1][3], entries, issues


def original_start(pages, selected, start, limit):
    """Prefer a unique passage over a ratio when reflow moved a chapter."""
    estimate = (start - 1) * len(pages) // limit
    if not selected or not pages:
        return estimate
    chapter, a, b = selected[0]
    for line in chapter.text[a:min(b, a + 500)].splitlines():
        needle = " ".join(line.split())[:72]
        if len(needle) < 12:
            continue
        hits = [i for i, (ch, lo, hi) in enumerate(pages)
                if needle in " ".join(ch.text[lo:hi].split())]
        if hits:
            return min(hits, key=lambda i: abs(i - estimate))
        break
    return estimate
