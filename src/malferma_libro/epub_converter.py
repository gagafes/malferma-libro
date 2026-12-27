"""Safe, local EPUB 3 conversion using the reader's bounded book model.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from .books import (
    MAX_ENTRY_BYTES,
    MAX_FILE_BYTES,
    MAX_TEXT_CHARS,
    MAX_ZIP_BYTES,
    MAX_ZIP_ENTRIES,
    Book,
    Chapter,
    NavigationEntry,
    file_size_limit,
    load_book,
    web_link,
)
from .converter_navigation import (
    legacy_ncx, navigation_html, page_marker, right_to_left, xml_text as _text,
)
from .i18n import _, resolve_language, translation_for
from .illustrations import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_REFERENCES,
    MAX_IMAGES,
    MAX_TOTAL_IMAGE_BYTES,
    InlineImage,
    decode_illustration,
    validate_illustration,
)
from .native_process import native_process_cancellation, run_native_command
from .tasks import OperationToken, check_cancel, report_progress


class ConversionError(ValueError):
    """The conversion could not produce a complete, readable EPUB."""


NATIVE_SUFFIXES = {
    ".fb2",
    ".fb2.zip",
    ".mobi",
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".xhtml",
    ".pdf",
    ".djvu",
    ".djv",
    ".cbz",
    ".docx",
    ".odt",
    ".azw",
    ".azw3",
}
FIXED_SUFFIXES = {".pdf", ".djvu", ".djv", ".cbz"}
MAX_PAGES = 4000
MAX_PARAGRAPHS = 100_000
# Leave room for the XHTML envelope on readers with a 260 KiB flow limit.
TXT_FLOW_BYTES = 240 * 1024


@dataclass(frozen=True)
class ConversionOptions:
    document_mode: str = "auto"  # auto, text, images
    image_width: int = 1200
    jpeg_quality: int = 85
    ocr_language: str = ""  # Tesseract language code(s), empty disables OCR
    reflow: bool = True
    remove_margins: bool = True
    include_images: bool = True
    first_page: int = 1
    last_page: int | None = None
    title: str = ""
    author: str = ""
    language: str = ""
    cover_path: str | Path = ""

    def __post_init__(self):
        # The isolated converter receives a JSON request, never a GTK file
        # object or an image decoded in the main process.
        if isinstance(self.cover_path, Path):
            object.__setattr__(self, "cover_path", str(self.cover_path))
        if not isinstance(self.cover_path, str) or "\0" in self.cover_path:
            raise ConversionError(_("Invalid conversion options."))
        if (
            type(self.reflow) is not bool
            or type(self.remove_margins) is not bool
            or type(self.include_images) is not bool
        ):
            raise ConversionError(_("Invalid conversion options."))
        if self.document_mode not in {"auto", "text", "images"}:
            raise ConversionError(_("Invalid conversion options."))
        if not (
            type(self.image_width) is int
            and 600 <= self.image_width <= 2400
            and type(self.jpeg_quality) is int
            and 50 <= self.jpeg_quality <= 95
            and type(self.first_page) is int
            and self.first_page > 0
            and (
                self.last_page is None
                or type(self.last_page) is int
                and self.last_page >= self.first_page
            )
        ):
            raise ConversionError(_("Invalid conversion options."))
        if self.ocr_language and not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_/-]{1,60}(?:\+[a-zA-Z][a-zA-Z0-9_/-]{1,60}){0,3}",
            self.ocr_language,
        ):
            raise ConversionError(_("Invalid OCR language."))
        if self.language and not re.fullmatch(
            r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", self.language
        ):
            raise ConversionError(_("Invalid book language."))


def source_suffix(path):
    name = Path(path).name.casefold()
    return ".fb2.zip" if name.endswith(".fb2.zip") else Path(name).suffix


def external_engine(name):
    """Optional system tools are never pulled into the required reader runtime."""
    # Do not resolve an executable out of the selected book's directory.
    expected = Path("/usr/bin") / name
    if expected.is_file() and os.access(expected, os.X_OK):
        return str(expected)
    found = shutil.which(name)
    return found if found and os.path.isabs(found) else None


class _Phase:
    def __init__(self, token, start, span):
        self.token, self.start, self.span = token, start, span

    def check(self):
        check_cancel(self.token)

    def progress(self, done, total=None):
        if total:
            report_progress(
                self.token, self.start + self.span * min(1.0, done / total), 1.0
            )


def _paragraph(value):
    return _text(value).replace("\n", "<br/>")


def _page_name(index):
    return f"chapter-{index + 1:05d}.xhtml"


def _document(title, body, language, *, style=True, viewport=None):
    direction = ' dir="rtl"' if right_to_left(language) else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
        f' xml:lang="{_text(language)}" lang="{_text(language)}"{direction}>'
        f"<head><title>{_text(title)}</title>"
        + ('<link rel="stylesheet" type="text/css" href="style.css"/>' if style else "")
        + (
            f'<meta name="viewport" content="width={viewport[0]},height={viewport[1]}"/>'
            if viewport
            else ""
        )
        + ('</head><body class="fixed-page">' if viewport else "</head><body>")
        + f"{body}</body></html>"
    )


_STYLE = """body{margin:0 5%;line-height:1.45;}p{margin:.65em 0;white-space:pre-wrap;}
h1,h2,h3,h4,h5,h6{margin:1em 0 .6em;break-after:avoid;}img{max-width:100%;height:auto;}
figure{margin:1em 0;text-align:center;break-inside:avoid;}figcaption,.caption{font-size:.9em;font-style:italic;}
blockquote{margin:1em 1.5em;}pre{white-space:pre-wrap;overflow-wrap:anywhere;}a{color:inherit;}
.page-image{text-align:center;}.fixed-page{margin:0;padding:0;}.fixed-page img{display:block;width:100%;height:auto;}"""


class _Writer:
    def __init__(self, path, book, cancel, modified=None, fixed_layout=False):
        self.path, self.book, self.cancel = path, book, cancel
        self.fixed_layout = fixed_layout
        self.language = (
            book.language
            if re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", book.language or "")
            else "und"
        )
        self.modified = modified or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.translate = translation_for(resolve_language(self.language)).gettext
        self.rtl = right_to_left(self.language)
        self.manifest = []
        self.spine = []
        self.links_to_nav = False
        self.assets = {}
        self.asset_bytes = self.references = self.archive_bytes = self.entries = 0
        self.notes = []
        self.note_ids = {}
        self.anchors = [{0} for _ in book.chapters]
        self.digest = hashlib.sha256()
        for value in (book.title, book.author, self.language):
            self.digest.update(str(value).encode("utf-8", "replace") + b"\0")
        for index, chapter in enumerate(book.chapters):
            self.digest.update(chapter.text.encode("utf-8", "replace") + b"\0")
            for link in chapter.links:
                if type(link.chapter) is int and 0 <= link.chapter < len(book.chapters):
                    self.anchors[link.chapter].add(
                        max(0, min(len(book.chapters[link.chapter].text), link.offset))
                    )
        for item in book.outline:
            if 0 <= item.chapter < len(book.chapters):
                self.anchors[item.chapter].add(
                    max(0, min(len(book.chapters[item.chapter].text), item.offset))
                )

    def put(self, archive, name, data, *, stored=False):
        check_cancel(self.cancel)
        data = data.encode("utf-8") if isinstance(data, str) else data
        self.entries += 1
        self.archive_bytes += len(data)
        if (
            self.entries > MAX_ZIP_ENTRIES
            or len(data) > MAX_ENTRY_BYTES
            or self.archive_bytes > MAX_ZIP_BYTES
        ):
            raise ConversionError(
                _("The converted EPUB exceeds the reader's archive limits.")
            )
        entry = zipfile.ZipInfo(name)
        entry.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
        entry.external_attr = 0o100644 << 16
        archive.writestr(entry, data)
        if name.startswith("EPUB/") and name != "EPUB/package.opf":
            self.digest.update(hashlib.sha256(data).digest())
        check_cancel(self.cancel)

    def item(self, archive, name, data, media, *, properties="", spine=False):
        identifier = f"item{len(self.manifest) + 1}"
        prop = f' properties="{properties}"' if properties else ""
        self.manifest.append(
            f'<item id="{identifier}" href="{name}" media-type="{media}"{prop}/>'
        )
        if spine:
            self.spine.append(f'<itemref idref="{identifier}"/>')
        self.put(archive, "EPUB/" + name, data)
        return identifier

    def image(self, archive, raw, *, cover=False):
        self.references += not cover
        if self.references > MAX_IMAGE_REFERENCES:
            raise ConversionError(
                _("Too many images for one EPUB. Convert a smaller selection.")
            )
        image = validate_illustration(raw)
        if image is None:
            raise ConversionError(_("A book image is invalid or too large."))
        if image.kind == "webp":
            pixbuf = decode_illustration(image, image.width, image.height)
            if pixbuf is None:
                raise ConversionError(_("A book image could not be decoded."))
            ok, data = pixbuf.save_to_bufferv("png", [], [])
            image = validate_illustration(bytes(data)) if ok else None
            if image is None:
                raise ConversionError(_("A book image is invalid or too large."))
        digest = hashlib.sha256(image.data).digest()
        if digest in self.assets:
            return self.assets[digest]
        if (
            len(self.assets) >= MAX_IMAGES
            or self.asset_bytes + len(image.data) > MAX_TOTAL_IMAGE_BYTES
        ):
            raise ConversionError(
                _(
                    "The converted EPUB exceeds the image limit. Use a smaller page range or lower image quality."
                )
            )
        extension = "jpg" if image.kind == "jpeg" else "png"
        filename = f"image-{len(self.assets) + 1:05d}.{extension}"
        self.asset_bytes += len(image.data)
        self.assets[digest] = filename
        self.digest.update(digest)
        self.item(
            archive,
            filename,
            image.data,
            "image/jpeg" if extension == "jpg" else "image/png",
            properties="cover-image" if cover else "",
        )
        return filename

    def chapter(self, archive, index, chapter):
        # The reader's canonical text uses two newlines between paragraphs.
        # A sweep over boundary events retains anchors and images even inside
        # a paragraph; links are clipped to non-overlapping ranges.
        text = chapter.text
        size = len(text)
        anchors = self.anchors[index]
        events = defaultdict(list)
        display_title = bool(
            chapter.display_title and not text.startswith(chapter.display_title)
        )
        for offset in anchors:
            if display_title and offset == 0:
                continue
            events[offset].append(f'<span id="p{offset}"></span>')
        for offset, number in chapter.source_pages:
            events[offset].append(page_marker(number))
        for offset, prefix in chapter.display_inserts:
            if 0 <= offset <= size:
                events[offset].append(_text(prefix))
        for img in chapter.images:
            filename = self.image(archive, img.image.data)
            alt = img.alt or img.caption_text
            markup = f'<img src="{filename}" alt="{_text(alt)}"/>'
            if img.caption_text:
                markup += f'<span class="caption">{_text(img.caption_text)}</span>'
            events[max(0, min(size, img.offset))].append(markup)
        intervals = []
        for note in chapter.footnotes:
            if 0 <= note.start < note.end <= size and note.text.strip():
                identifier = self.note_ids.get(note.text)
                if identifier is None:
                    identifier = f"note-{len(self.notes) + 1}"
                    self.note_ids[note.text] = identifier
                    self.notes.append((identifier, note.text))
                intervals.append(
                    (note.start, note.end, f"notes.xhtml#{identifier}", True)
                )
        for link in chapter.links:
            if not 0 <= link.start < link.end <= size:
                continue
            if type(link.chapter) is int and 0 <= link.chapter < len(
                self.book.chapters
            ):
                offset = max(
                    0, min(len(self.book.chapters[link.chapter].text), link.offset)
                )
                href = f"{_page_name(link.chapter)}#p{offset}"
            elif link.show_contents:
                href = "nav.xhtml"
                self.links_to_nav = True
            elif web_link(link.url):
                href = link.url
            else:
                continue
            intervals.append((link.start, link.end, href, False))
        # Prefer an explicit footnote reference over a coincident ordinary link.
        ranges = []
        for start, end, href, note in sorted(
            intervals, key=lambda x: (x[0], not x[3], -x[1])
        ):
            if ranges and start < ranges[-1][1]:
                start = ranges[-1][1]
            if start < end:
                ranges.append((start, end, href, note))
        captions = sorted(
            (img.caption for img in chapter.images if img.caption), key=lambda p: p[0]
        )
        headings = {start: (end, level) for start, end, level in chapter.headings}
        code = {start: end for start, end in chapter.code_ranges}
        literary = {start: (end, kind) for start, end, kind in chapter.literary_blocks}
        styles = defaultdict(list)
        for start, end, tag in chapter.conversion_styles:
            if (
                tag in {"strong", "em", "s", "sub", "sup", "code"}
                and 0 <= start < end <= size
            ):
                styles[start].append((tag, 1))
                styles[end].append((tag, -1))
        boundaries = set(events) | set(styles)
        for start, end in captions:
            boundaries.update((max(0, min(size, start)), max(0, min(size, end))))
        for start, end, _href, _noteref in ranges:
            boundaries.update((start, end))
        ordered = sorted(boundaries)
        result = []
        if display_title:
            heading = max(1, min(6, chapter.level + 1))
            result.append(
                f'<h{heading} id="p0">{_paragraph(chapter.display_title)}</h{heading}>'
            )
        ri = bi = ci = 0
        active_styles = defaultdict(int)
        link = None

        def close_link():
            nonlocal link
            if link is not None:
                result.append("</a>")
                link = None

        # Include final empty block for a book consisting solely of artwork.
        blocks = (
            re.finditer(r"[^\n].*?(?=\n\n|\Z)", text, flags=re.DOTALL)
            if text.strip()
            else (None,)
        )
        for number, match in enumerate(blocks):
            if number >= MAX_PARAGRAPHS:
                raise ConversionError(_("A chapter has too many paragraphs."))
            if number % 128 == 0:
                check_cancel(self.cancel)
            start, end = (match.start(), match.end()) if match else (0, 0)
            # Map anchors in paragraph separators to the next visible block.
            while bi < len(ordered) and ordered[bi] < start:
                result.extend(events[ordered[bi]])
                for style, delta in styles[ordered[bi]]:
                    active_styles[style] += delta
                bi += 1
            tag = "p"
            if start in headings and headings[start][0] >= end:
                tag = f"h{max(1, min(6, headings[start][1]))}"
            elif start in code and code[start] >= end:
                tag = "pre"
            elif start in literary and literary[start][0] >= end:
                tag = (
                    "blockquote" if literary[start][1] in {"quote", "epigraph"} else "p"
                )
            result.append(f"<{tag}>")
            cursor = start
            points = []
            while bi < len(ordered) and ordered[bi] <= end:
                points.append(ordered[bi])
                bi += 1
            if not points or points[0] != start:
                points.insert(0, start)
            if points[-1] != end:
                points.append(end)
            for point in points:
                if cursor < point:
                    while ci < len(captions) and captions[ci][1] <= cursor:
                        ci += 1
                    span = _paragraph(text[cursor:point])
                    if (
                        ci < len(captions)
                        and captions[ci][0] <= cursor < captions[ci][1]
                    ):
                        span = '<span class="caption">' + span + "</span>"
                    for style in sorted(active_styles):
                        if active_styles[style] > 0:
                            span = f"<{style}>{span}</{style}>"
                    result.append(span)
                # Close/open when a range ends or begins at this boundary.
                while ri < len(ranges) and ranges[ri][1] <= point:
                    ri += 1
                active = (
                    ranges[ri]
                    if ri < len(ranges) and ranges[ri][0] <= point < ranges[ri][1]
                    else None
                )
                if active != link:
                    close_link()
                    if active is not None and point < end:
                        typ = ' epub:type="noteref"' if active[3] else ""
                        result.append(f'<a href="{_text(active[2])}"{typ}>')
                        link = active
                result.extend(events[point])
                for style, delta in styles[point]:
                    active_styles[style] += delta
                cursor = point
            close_link()
            result.append(f"</{tag}>")
        while bi < len(ordered):
            result.extend(events[ordered[bi]])
            bi += 1
        kind = ' epub:type="endnotes"' if chapter.kind == "notes" else ""
        return f"<section{kind}>" + "".join(result) + "</section>"

    def navigation(self):
        rows = list(self.book.outline) or [
            NavigationEntry(ch.title, index, level=ch.level)
            for index, ch in enumerate(self.book.chapters)
        ]
        seen = set()
        tree = []
        stack = [tree]
        level0 = min((max(0, r.level) for r in rows), default=0)
        for row in rows:
            if not 0 <= row.chapter < len(self.book.chapters):
                continue
            offset = max(0, min(len(self.book.chapters[row.chapter].text), row.offset))
            title = row.title.strip() or self.book.chapters[row.chapter].title or self.book.title or "Untitled"
            key = (row.chapter, offset, title)
            if key in seen:
                continue
            seen.add(key)
            desired = min(8, max(0, row.level - level0))
            while len(stack) > desired + 1:
                stack.pop()
            if desired >= len(stack) and stack[-1]:
                stack.append(stack[-1][-1][2])
            stack[-1].append((title, f"{_page_name(row.chapter)}#p{offset}", []))

        return tree or [(self.book.title or "Untitled", _page_name(0) + "#p0", [])]

    def build(self):
        with zipfile.ZipFile(
            self.path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as archive:
            self.put(archive, "mimetype", b"application/epub+zip", stored=True)
            self.put(
                archive,
                "META-INF/container.xml",
                '<?xml version="1.0" encoding="utf-8"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
            )
            self.item(archive, "style.css", _STYLE, "text/css")
            if self.book.cover is not None:
                self.image(archive, self.book.cover.data, cover=True)
            for index, chapter in enumerate(self.book.chapters):
                check_cancel(self.cancel)
                viewport = None
                if self.fixed_layout:
                    reference = chapter.images[0]
                    filename = self.image(archive, reference.image.data)
                    viewport = (reference.image.width, reference.image.height)
                    markers = "".join(page_marker(number) for _, number in chapter.source_pages)
                    body = f'<div id="p0">{markers}<img src="{filename}" alt="{_text(reference.alt or chapter.title)}"/></div>'
                else:
                    body = self.chapter(archive, index, chapter)
                self.item(
                    archive,
                    _page_name(index),
                    _document(
                        chapter.title or self.book.title,
                        body,
                        self.language,
                        viewport=viewport,
                    ),
                    "application/xhtml+xml",
                    spine=True,
                )
                report_progress(self.cancel, index + 1, len(self.book.chapters) + 1)
            if self.notes:
                # A non-linear note resource is accessible via explicit noterefs.
                body = "".join(
                    f'<aside epub:type="footnote" id="{identifier}"><p>{_paragraph(note)}</p></aside>'
                    for identifier, note in self.notes
                )
                identifier = self.item(
                    archive,
                    "notes.xhtml",
                    _document(self.translate("Notes"), body, self.language),
                    "application/xhtml+xml",
                )
                self.spine.append(f'<itemref idref="{identifier}" linear="no"/>')
            tree = self.navigation()
            pages = [
                (number, f"{_page_name(index)}#page-{number}", [])
                for index, chapter in enumerate(self.book.chapters)
                for _, number in chapter.source_pages
            ]
            nav = navigation_html(tree, pages, _page_name(0), self.translate)
            nav_id = self.item(
                archive,
                "nav.xhtml",
                _document(self.translate("Contents"), nav, self.language),
                "application/xhtml+xml",
                properties="nav",
            )
            if self.links_to_nav:
                self.spine.append(f'<itemref idref="{nav_id}" linear="no"/>')
            title = self.book.title or "Untitled"
            author = (
                f"<dc:creator>{_text(self.book.author)}</dc:creator>"
                if self.book.author
                else ""
            )
            # Freeze the publication identifier before writing either of
            # the two files that refer to it.
            uid = f"urn:sha256:{self.digest.hexdigest()}"
            ncx = self.item(archive, "toc.ncx", legacy_ncx(tree, uid, title, self.language),
                            "application/x-dtbncx+xml")
            progression = ' page-progression-direction="rtl"' if self.rtl else ""
            package = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f'<dc:identifier id="bookid">{uid}</dc:identifier>'
                f"<dc:title>{_text(title)}</dc:title>{author}<dc:language>{_text(self.language)}</dc:language>"
                f'<meta property="dcterms:modified">{_text(self.modified)}</meta>'
                + (
                    '<meta property="rendition:layout">pre-paginated</meta>'
                    if self.fixed_layout
                    else ""
                )
                + "</metadata><manifest>"
                + "".join(self.manifest)
                + f'</manifest><spine toc="{ncx}"{progression}>'
                + "".join(self.spine)
                + "</spine></package>"
            )
            self.put(archive, "EPUB/package.opf", package)


def _publish_no_replace(staged, destination):
    """Atomic no-overwrite publication, including Linux filesystems without links."""
    import errno

    try:
        os.link(staged, destination)
        return
    except OSError as error:
        if error.errno not in {errno.EPERM, errno.EOPNOTSUPP, errno.EXDEV}:
            raise
    # renameat2 with RENAME_NOREPLACE works on many removable filesystems.
    # Never fall back to an overwriting rename.
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is None:
        raise OSError(errno.EOPNOTSUPP, os.strerror(errno.EOPNOTSUPP), str(destination))
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(staged), -100, os.fsencode(destination), 1) != 0:
        value = ctypes.get_errno()
        raise OSError(value, os.strerror(value), str(destination))


def _atomic_output(
    destination, build, cancel, *, expected_images=None, validate_content=False
):
    destination = Path(destination).expanduser().absolute()
    if destination.suffix.casefold() != ".epub":
        raise ConversionError(_("Choose an EPUB output filename."))
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    check_cancel(cancel)
    with tempfile.TemporaryDirectory(
        prefix=".libro-epub-", dir=destination.parent
    ) as directory:
        staged = Path(directory) / "converted.epub"
        build(staged)
        check_cancel(cancel)
        if not 0 < staged.stat().st_size <= MAX_FILE_BYTES:
            raise ConversionError(
                _("The converted EPUB exceeds the reader's archive limits.")
            )
        # Re-open using the real reader before committing. A cancelled or broken
        # job cannot publish a partially written book.
        if validate_content:
            _validate_external(staged, cancel)
        opened = load_book(staged, cancel=cancel)
        if not opened.chapters:
            raise ConversionError(
                _("The converted EPUB contains no readable chapters.")
            )
        expected = expected_images() if callable(expected_images) else expected_images
        if (
            expected is not None
            and sum(len(ch.images) for ch in opened.chapters) != expected
        ):
            raise ConversionError(_("Not all images survived EPUB validation."))
        check_cancel(cancel)
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        _publish_no_replace(staged, destination)
        import errno

        directory_fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        except OSError as error:
            if error.errno not in {errno.EINVAL, errno.EOPNOTSUPP}:
                raise
        finally:
            os.close(directory_fd)
        return opened


def write_epub(book, destination, *, cancel=None, modified=None, fixed_layout=False):
    if not book.chapters or sum(len(c.text) for c in book.chapters) > MAX_TEXT_CHARS:
        raise ConversionError(_("The book text exceeds the size limit"))
    if fixed_layout and not all(
        len(ch.images) == 1 and not ch.text for ch in book.chapters
    ):
        raise ConversionError(_("Invalid conversion options."))
    return _atomic_output(
        destination,
        lambda path: _Writer(path, book, cancel, modified, fixed_layout).build(),
        cancel,
        expected_images=sum(len(ch.images) for ch in book.chapters),
        validate_content=True,
    )


def _write_markup(
    book, source, destination, source_name, cancel, modified, asset_path, options=None
):
    from .epub_markup import MarkupDocument

    document = MarkupDocument(source, source_name, cancel, asset_path=asset_path)
    options = options or ConversionOptions()
    meta = document.metadata
    if not options.title:
        titles = (
            meta.get("dc.title") or meta.get("dcterms.title") or meta.get("og:title")
        )
        if titles:
            book.title = titles[0]
    if not options.author:
        authors = (
            meta.get("dc.creator") or meta.get("dcterms.creator") or meta.get("author")
        )
        if authors:
            book.author = ", ".join(dict.fromkeys(authors))
    if not options.language:
        langs = meta.get("dc.language") or meta.get("dcterms.language")
        if langs and re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", langs[0]):
            book.language = langs[0]
        elif not book.language and document.language:
            book.language = document.language
    if book.cover is None:
        book.cover = document.cover()
    if len(document.sections) > 1:
        book.chapters = [
            Chapter(title or book.title, "") for title in document.section_titles
        ]

    class MarkupWriter(_Writer):
        def chapter(self, archive, index, chapter):
            return document.serialize(self, archive, index)

        def navigation(self):
            return document.navigation(self.book.title)

    def build(path):
        writer = MarkupWriter(path, book, cancel, modified)
        if document.direction in {"rtl", "ltr"}:
            writer.rtl = document.direction == "rtl"
        writer.build()

    result = _atomic_output(
        destination,
        build,
        cancel,
        expected_images=lambda: document.image_count,
        validate_content=True,
    )

    if document.missing_images:
        result.conversion_warnings.append(
            _("Illustrations not preserved: {count}").format(
                count=document.missing_images
            )
        )
    return result


def _render_for_conversion(document, index, width, path):
    from .cbz import CbzDocument
    from .djvu import DjvuDocument

    if isinstance(document, (CbzDocument, DjvuDocument)):
        width = max(1, min(width, round(document.page_size(index)[0])))
    document.render_page(index, path, fit_width=width)


def _raster_image(document, index, options, temporary):
    path = Path(temporary) / "page.png"
    _render_for_conversion(document, index, options.image_width, path)
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path))
    ok, data = pixbuf.save_to_bufferv("jpeg", ["quality"], [str(options.jpeg_quality)])
    image = validate_illustration(bytes(data)) if ok else None
    if image is None:
        raise ConversionError(_("A book image is invalid or too large."))
    return image, path


def _ocr_text_from_tsv(raw):
    """Use Tesseract's word/line/paragraph layout and weighted confidence."""
    import math

    lines = []
    current = None
    confidence = weight = 0
    for row in raw.splitlines():
        fields = row.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5":
            continue
        word = " ".join(fields[11].split())
        if not word:
            continue
        try:
            score = float(fields[10])
            key = tuple(int(x) for x in fields[1:5])
        except ValueError:
            continue
        if not math.isfinite(score) or not 0 <= score <= 100:
            continue
        if key != current:
            if current is not None:
                lines.append("\n\n" if key[:3] != current[:3] else "\n")
            current = key
        elif lines:
            lines.append(" ")
        lines.append(word)
        n = max(1, len(word))
        confidence += score * n
        weight += n
    return "".join(lines).strip(), confidence / weight if weight else 0.0


def _ocr(path, language, cancel):
    engine = external_engine("tesseract")
    if not engine:
        raise ConversionError(_("Install Tesseract to recognize scanned pages."))
    with tempfile.TemporaryFile() as output:
        run_native_command(
            [engine, str(path), "stdout", "-l", language, "--psm", "3", "tsv"],
            timeout=90,
            check=True,
            stdout=output,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            env=dict(os.environ, OMP_THREAD_LIMIT="2"),
        )
        output.seek(0)
        result = output.read(4 * 1024 * 1024 + 1)
    check_cancel(cancel)
    if len(result) > 4 * 1024 * 1024:
        raise ConversionError(_("Recognized page text is too large."))
    text, confidence = _ocr_text_from_tsv(result.decode("utf-8", "replace"))
    if len(text) > 1024 * 1024:
        raise ConversionError(_("Recognized page text is too large."))
    return text if confidence >= 55 else ""


def _reflow(text):
    """Join physical lines cautiously; preserve poetry, lists and headings."""
    paragraphs = re.split(r"\n\s*\n", text.strip())
    result = []
    for part in paragraphs:
        lines = [line.strip() for line in part.splitlines() if line.strip()]
        if not lines:
            continue
        if (len(lines) >= 3 and max(map(len, lines)) <= 42) or any(
            re.match(r"^(?:[•◦▪–—]|\d{1,4}[.)])\s", line) for line in lines
        ):
            result.append("\n".join(lines))
        else:
            result.append(" ".join(lines))
    return "\n\n".join(result)


def _document_outline(document, first, last, cancel):
    """Preserve local bookmarks, never execute a PDF/DjVu action."""
    from .djvu import DjvuDocument
    from .pdf import PdfDocument
    from .tasks import TaskCancelled

    rows = []
    try:
        if isinstance(document, PdfDocument):
            import json
            import sys

            with tempfile.TemporaryFile() as output:
                result = run_native_command(
                    [
                        sys.executable,
                        "-I",
                        str(Path(__file__).with_name("converter_pdf_outline.py")),
                        str(document.path),
                    ],
                    timeout=30,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
                output.seek(0)
                data = output.read(4 * 1024 * 1024 + 1)
                if result.returncode == 0 and len(data) <= 4 * 1024 * 1024:
                    rows = json.loads(data)
        elif isinstance(document, DjvuDocument):
            from .djvu import _run
            from .djvu_links import _forms, _string

            data = _run(
                document.path,
                "djvused",
                ["-u", "-e", "print-outline"],
                limit=4 * 1024 * 1024,
            )

            def visit(items, depth):
                if depth > 12:
                    return
                for item in items:
                    if len(rows) >= 2048:
                        return
                    if (
                        not isinstance(item, list)
                        or len(item) < 2
                        or not all(isinstance(v, bytes) for v in item[:2])
                    ):
                        continue
                    title, target = map(_string, item[:2])
                    page = None
                    if target.startswith("#"):
                        key = target[1:]
                        page = (
                            int(key) - 1
                            if re.fullmatch(r"[0-9]{1,8}", key)
                            else document._page_index_for_id(key)
                        )
                    added = bool(
                        title and page is not None and 0 <= page < document.page_count
                    )
                    if added:
                        rows.append([title[:1024], page, depth])
                    visit(item[2:], depth + int(added))

            for form in _forms(data):
                if form and form[0] == b"bookmarks":
                    visit(form[1:], 0)
    except TaskCancelled:
        raise
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        return []
    entries = []
    if not isinstance(rows, list):
        return entries
    for row in rows[:2048]:
        if (
            isinstance(row, list)
            and len(row) == 3
            and isinstance(row[0], str)
            and type(row[1]) is int
            and first <= row[1] < last
            and type(row[2]) is int
        ):
            entries.append(
                NavigationEntry(row[0], row[1] - first, level=max(0, min(8, row[2])))
            )
    return entries


def _pdf_resources(document, first, last, options, layouts, cancel):
    """Extract a bounded batch of embedded PDF images in an isolated helper."""
    import json
    import sys

    from .converter_reflow import Page

    skip = [
        index
        for index in range(first, last)
        if isinstance(layouts[index - first], Page)
        and sum(len(line.text.split()) for line in layouts[index - first].lines()) >= 35
    ]
    results = defaultdict(list)
    link_results = {}
    style_results = {}
    selected = [
        i
        for i in range(first, last)
        if layouts[i - first] is not None and layouts[i - first].lines()
    ]
    if not selected:
        return results, link_results, style_results
    with (
        tempfile.TemporaryDirectory(prefix="libro-pdf-images-") as directory,
        tempfile.TemporaryFile() as output,
    ):
        run = run_native_command(
            [
                sys.executable,
                "-I",
                str(Path(__file__).with_name("converter_pdf_images.py")),
                str(document.path),
                directory,
                str(first),
                str(last),
                str(options.image_width),
                str(options.jpeg_quality),
                json.dumps(skip),
                json.dumps(selected),
                "yes" if options.include_images else "no",
            ],
            timeout=45,
            stdout=output,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        output.seek(0)
        data = output.read(16 * 1024 * 1024 + 1)
        if run.returncode or len(data) > 16 * 1024 * 1024:
            raise ConversionError(
                _(
                    "Could not preserve PDF illustrations. Choose image pages or disable illustration extraction."
                )
            )
        from .document_links import checked_link

        payload = json.loads(data)
        style_results = {
            int(key): items for key, items in payload.get("styles", {}).items()
        }
        for key, items in payload["links"].items():
            link_results[int(key)] = [
                link
                for fields in items
                if (link := checked_link(fields, document.page_count))
            ]
        for index, x, y, right, bottom, name in payload["images"]:
            check_cancel(cancel)
            if not first <= index < last or Path(name).name != name:
                raise ConversionError(
                    _(
                        "Could not preserve PDF illustrations. Choose image pages or disable illustration extraction."
                    )
                )
            image = validate_illustration((Path(directory) / name).read_bytes())
            if image is None:
                raise ConversionError(_("A book image is invalid or too large."))
            results[index].append((x, y, right, bottom, image))
    return results, link_results, style_results


def _fixed_book(book, options, cancel):
    document = book.page_document
    first, last = options.first_page - 1, options.last_page or document.page_count
    if not 0 <= first < last <= document.page_count or last - first > MAX_PAGES:
        raise ConversionError(_("Invalid page range."))
    outline = _document_outline(document, first, last, cancel)
    chapters = []
    from .converter_reflow import (
        combine_pages,
        linked_endnote,
        map_link_target,
        mapped_pdf_links,
        mapped_pdf_styles,
        page_text,
        paragraphs,
        read_pdf_layouts,
        remove_running_margins,
    )
    from .pdf import PdfDocument

    structured = (
        options.reflow
        and options.document_mode != "images"
        and isinstance(document, PdfDocument)
    )
    layouts = (
        read_pdf_layouts(document, first, last, _Phase(cancel, 0.0, 0.2))
        if structured
        else [None] * (last - first)
    )
    if structured and options.remove_margins:
        remove_running_margins(layouts)
    image_bytes = 0
    text_chars = 0
    image_count = 0
    cover = book.cover
    embedded = {}
    document_links = {}
    document_styles = {}
    pending_links = []
    mapped_blocks = []
    with tempfile.TemporaryDirectory(prefix="libro-document-epub-") as directory:
        for index in range(first, last):
            if structured and (index - first) % 8 == 0:
                embedded, document_links, document_styles = _pdf_resources(
                    document,
                    index,
                    min(last, index + 8),
                    options,
                    layouts[index - first : index - first + 8],
                    cancel,
                )
            check_cancel(cancel)
            layout = layouts[index - first]
            headings = []
            images = []
            footnotes = []
            conversion_styles = []
            blocks = []
            links = []
            if layout is not None:
                blocks = paragraphs(layout)
                text, headings, images, footnotes = page_text(
                    blocks, embedded.pop(index, []), layout
                )
                links = mapped_pdf_links(
                    layout, blocks, document_links.pop(index, []), first, last
                )
                conversion_styles = mapped_pdf_styles(
                    blocks, document_styles.pop(index, [])
                )
                # If only margins were removed, the page is genuinely blank
                # or scan-like; retain it as an image in automatic mode.
            else:
                text = (
                    ""
                    if options.document_mode == "images"
                    else document.page_text(index)
                )
            if not text.strip():
                if options.document_mode == "text" and not options.ocr_language:
                    raise ConversionError(
                        _("A page contains no text. Enable OCR or choose image pages.")
                    )
                if options.document_mode != "images" and options.ocr_language:
                    path = Path(directory) / "ocr-page.png"
                    _render_for_conversion(
                        document, index, max(2200, options.image_width), path
                    )
                    text = _ocr(path, options.ocr_language, cancel)
                    if text and options.reflow:
                        text = _reflow(text)
                if not text.strip():
                    if options.document_mode == "text":
                        raise ConversionError(
                            _(
                                "OCR found no reliable text. Choose automatic or image mode."
                            )
                        )
                    image, _path = _raster_image(document, index, options, directory)
                    images = [InlineImage(0, image, alt=f"Page {index + 1}")]
            image_bytes += sum(len(item.image.data) for item in images)
            image_count += len(images)
            if image_bytes > MAX_TOTAL_IMAGE_BYTES or image_count > MAX_IMAGES:
                raise ConversionError(
                    _(
                        "The converted EPUB exceeds the image limit. Use a smaller page range or lower image quality."
                    )
                )
            text_chars += len(text)
            if text_chars > MAX_TEXT_CHARS:
                raise ConversionError(_("The book text exceeds the size limit"))
            title = _("Page {number}").format(number=index + 1)
            # Explicit page headings keep mixed text/image pages independently
            # addressable in Malferma Libro as well as external EPUB readers.
            if images and not text.strip() and options.document_mode != "images":
                images = [
                    InlineImage(len(title), item.image, item.alt) for item in images
                ]
                text = title
                headings = [(0, len(title), 1)]
            elif text.strip():
                if layout is None:
                    text = _reflow(text) if options.reflow else text.strip()
                if headings and headings[0][0] == 0:
                    title = text[: headings[0][1]]
            mapped_blocks.append(blocks)
            pending_links.append(links)
            chapters.append(
                Chapter(
                    title,
                    text,
                    images=images,
                    headings=headings,
                    footnotes=footnotes,
                    conversion_styles=conversion_styles,
                    source_pages=[(0, index + 1)],
                )
            )
            report_progress(
                _Phase(cancel, 0.2 if structured else 0.0, 0.8 if structured else 1.0),
                index - first + 1,
                last - first,
            )
        if cover is None:
            try:
                from .covers import validate_cover

                image, _path = _raster_image(
                    document, first, replace(options, image_width=600), directory
                )
                cover = validate_cover(image.data, "image/jpeg")
            except (ValueError, OSError):
                pass
    if structured:
        from .books import BookLink

        for chapter, link_rows in zip(chapters, pending_links):
            for link, top in link_rows:
                target = (
                    map_link_target(
                        layouts[link.chapter], mapped_blocks[link.chapter], top
                    )
                    if link.chapter is not None
                    else 0
                )
                note = (
                    linked_endnote(chapter, chapters[link.chapter], link)
                    if link.chapter is not None
                    else None
                )
                if note is not None:
                    if not any(
                        n.start < note.end and note.start < n.end
                        for n in chapter.footnotes
                    ):
                        chapter.footnotes.append(note)
                    continue
                chapter.links.append(
                    BookLink(link.start, link.end, link.chapter, target, link.url)
                )
        chapters, outline = combine_pages(chapters, outline, cancel)
    warnings = []
    if structured and any(layout is None for layout in layouts):
        warnings.append(
            _(
                "PDF pages with unavailable structure: {count}. Image-page mode preserves the original appearance."
            ).format(count=sum(layout is None for layout in layouts))
        )
    return Book(
        book.title,
        book.author,
        chapters,
        book.format,
        outline=outline,
        language=book.language,
        cover=cover,
        conversion_warnings=warnings,
    )


def _resource_is_local(value):
    """External rendering resources must not address the filesystem or network."""
    from urllib.parse import unquote, urlsplit

    try:
        value = unquote(value.strip(), errors="strict")
        parts = urlsplit(value)
        return bool(
            value
            and not parts.scheme
            and not parts.netloc
            and not value.startswith(("/", "\\"))
            and "\\" not in value
            and not any(ord(ch) < 32 for ch in value)
        )
    except (ValueError, UnicodeError):
        return False


def _unsafe_css(css, member):
    from .books import _reference

    # Decode CSS escaped identifiers and URLs before checking. Strip comments
    # and escaped line breaks, which otherwise split protocol or function names.
    def decode(match):
        if match[1]:
            n = int(match[1], 16)
            return (
                chr(n) if 0 < n <= 0x10FFFF and not 0xD800 <= n <= 0xDFFF else "\ufffd"
            )
        return match[2] or ""

    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    css = re.sub(r"\\(?:\r\n|[\r\n\f])", "", css)
    css = re.sub(r"\\(?:([0-9a-fA-F]{1,6})[ \t\r\n\f]?|(.))", decode, css)
    if re.search(
        r"@import\b|(?:image-set|expression)\s*\(|-moz-binding\s*:", css, re.IGNORECASE
    ):
        return True
    argument = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([^()"'\s]+))\s*\)""")
    for match in re.finditer(r"\burl\s*\(", css, re.IGNORECASE):
        value = argument.match(css, match.end())
        if value is None:
            return True
        reference = next((x for x in value.groups() if x is not None), "")
        if not _resource_is_local(reference):
            return True
        try:
            _reference(member, reference)
        except ValueError:
            return True
    return False


def _validate_external(path, cancel):
    """Bound generated resources and reject active or remote-loading content."""
    from .books import _Archive, _child, _local, _reference, _xml

    archive = _Archive(path)
    try:
        container = _xml(archive.read("META-INF/container.xml"), "container.xml")
        rootfile = next(
            (node for node in container.iter() if _local(node.tag) == "rootfile"), None
        )
        if rootfile is None or not rootfile.get("full-path"):
            raise ConversionError(
                _("The converted EPUB contains no readable chapters.")
            )
        package_path = _reference("", rootfile.attrib["full-path"])
        package = _xml(archive.read(package_path), package_path, allow_doctype=True)
        manifest = _child(package, "manifest")
        if manifest is None:
            raise ConversionError(
                _("The converted EPUB contains no readable chapters.")
            )
        image_count = total = 0
        for item in manifest:
            check_cancel(cancel)
            media = item.get("media-type", "")
            href = item.get("href", "")
            if not href:
                continue
            member = _reference(package_path, href)
            if media in {
                "application/javascript",
                "text/javascript",
                "application/ecmascript",
            }:
                raise ConversionError(
                    _("The converted EPUB contains active or remote content.")
                )
            if media in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                size = archive.getinfo(member).file_size
                image_count += 1
                total += size
                if (
                    size > MAX_IMAGE_BYTES
                    or total > MAX_TOTAL_IMAGE_BYTES
                    or image_count > MAX_IMAGES
                ):
                    raise ConversionError(
                        _(
                            "The converted EPUB exceeds the image limit. Use a smaller page range or lower image quality."
                        )
                    )
            elif media in {"application/xhtml+xml", "text/html", "image/svg+xml"}:
                root = _xml(archive.read(member), member, allow_doctype=True)
                for node in root.iter():
                    tag = _local(node.tag).casefold()
                    if tag in {
                        "script",
                        "iframe",
                        "embed",
                        "object",
                        "foreignobject",
                        "form",
                        "animate",
                        "set",
                        "animatetransform",
                        "animatemotion",
                    } or (
                        tag == "meta"
                        and node.get("http-equiv", "").strip().casefold() == "refresh"
                    ):
                        raise ConversionError(
                            _("The converted EPUB contains active or remote content.")
                        )
                    for name, value in node.attrib.items():
                        key = _local(name).casefold()
                        if key.startswith("on") or key in {
                            "srcset",
                            "formaction",
                            "action",
                            "base",
                        }:
                            raise ConversionError(
                                _(
                                    "The converted EPUB contains active or remote content."
                                )
                            )
                        if key == "style" and _unsafe_css(value, member):
                            raise ConversionError(
                                _(
                                    "The converted EPUB contains active or remote content."
                                )
                            )
                        if key in {"href", "src", "poster", "background"}:
                            if tag == "a" and web_link(value):
                                continue
                            data_image = (
                                tag in {"img", "image"}
                                and key in {"href", "src"}
                                and value.casefold().startswith(
                                    (
                                        "data:image/png;base64,",
                                        "data:image/jpeg;base64,",
                                        "data:image/webp;base64,",
                                    )
                                )
                            )
                            if not data_image and not _resource_is_local(value):
                                raise ConversionError(
                                    _(
                                        "The converted EPUB contains active or remote content."
                                    )
                                )
                            if not data_image:
                                try:
                                    _reference(member, value)
                                except ValueError as error:
                                    raise ConversionError(
                                        _(
                                            "The converted EPUB contains active or remote content."
                                        )
                                    ) from error
                    if tag == "style" and _unsafe_css("".join(node.itertext()), member):
                        raise ConversionError(
                            _("The converted EPUB contains active or remote content.")
                        )
            elif media == "text/css" and _unsafe_css(
                archive.read(member).decode("utf-8", "replace"), member
            ):
                raise ConversionError(
                    _("The converted EPUB contains active or remote content.")
                )
    finally:
        archive.close()


def _snapshot(source, folder, cancel, limit):
    destination = Path(folder) / source.name
    fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as incoming, destination.open("xb") as outgoing:
        before = os.fstat(incoming.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ConversionError(_("The source book is empty or too large."))
        copied = 0
        while chunk := incoming.read(1024 * 1024):
            check_cancel(cancel)
            copied += len(chunk)
            if copied > limit:
                raise ConversionError(_("The source book is empty or too large."))
            outgoing.write(chunk)
        after = os.fstat(incoming.fileno())
        if (
            copied != before.st_size
            or after.st_size != before.st_size
            or after.st_mtime_ns != before.st_mtime_ns
        ):
            raise ConversionError(_("The source book changed during conversion."))
    return destination, before


# Only explicit, standalone numbered headings are inferred. Ordinary sentences,
# tables of contents and short lists have no substantial body between headings.
_TXT_HEADING = re.compile(
    r"(?im)(?:\A|(?<=\n\n))"
    r"((?:chapter|глава|розділ|kapitel|chapitre|cap[ií]tulo) +"
    r"(?:[0-9]{1,4}|[IVXLCDM]{1,12})(?:[.:—–-][^\n]{0,150})?"
    r"(?:\n(?!\n)[^\n]{1,150}){0,2})"
    r"(?=\n\n|\Z)"
)


def _txt_metadata(book):
    """Recognize only explicit publisher front matter, without editing text."""
    prefix = book.chapters[0].text[:4096]
    if "PROJECT GUTENBERG" not in prefix.upper():
        return
    title = re.search(r"(?im)^Title:\s*(.{1,300})$", prefix)
    author = re.search(r"(?im)^Author:\s*(.{1,300})$", prefix)
    if title:
        book.title = title[1].strip()
    if author:
        book.author = author[1].strip()
    if not title or not author:
        marker = re.search(
            r"(?im)^\*{3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\*{3}\s*",
            prefix,
        )
        if marker:
            front = prefix[marker.end() :].splitlines()
            title_lines = []
            for line in front[:15]:
                line = line.strip()
                if not line:
                    continue
                by = re.fullmatch(r"(?i)by\s+(.{2,200})", line)
                if by and title_lines:
                    if not title:
                        book.title = " ".join(title_lines)[:300]
                    if not author:
                        book.author = by[1]
                    break
                if (
                    len(line) > 150
                    or len(title_lines) >= 4
                    or re.match(r"(?i)contents|chapter", line)
                ):
                    break
                title_lines.append(line)


def _txt_outline(book, cancel):
    """Split confident plain-text chapters, never discard source characters."""
    text = book.chapters[0].text
    matches = list(_TXT_HEADING.finditer(text))
    if len(matches) < 2 or len(matches) > MAX_PAGES:
        return
    selected = []
    for index, match in enumerate(matches):
        if index % 128 == 0:
            check_cancel(cancel)
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        if len(text[match.end() : end].strip()) >= 80:
            selected.append(match)
    if len(selected) < 2:
        return
    chapters = []
    if selected[0].start():
        chapters.append(Chapter(book.title, text[: selected[0].start()].rstrip("\n")))
    for index, match in enumerate(selected):
        end = selected[index + 1].start() if index + 1 < len(selected) else len(text)
        raw_title = match.group(1)
        title = " ".join(raw_title.split())
        chapters.append(
            Chapter(
                title,
                text[match.start() : end].rstrip("\n"),
                headings=[(0, len(raw_title), 1)],
            )
        )
    # Do not silently drop whitespace or change canonical text if a future
    # parser changes its paragraph rules.
    if "\n\n".join(chapter.text for chapter in chapters) == text:
        book.chapters = chapters
        book.outline = [
            NavigationEntry(chapter.title, index)
            for index, chapter in enumerate(chapters)
        ]


def _txt_flows(book, cancel):
    """Split plain TXT at paragraph boundaries, keeping one TOC entry per chapter."""
    chapters = []
    outline = []
    for chapter in book.chapters:
        check_cancel(cancel)
        outline.append(NavigationEntry(chapter.title, len(chapters)))
        text = chapter.text
        # Even with entity escaping and paragraph tags small chapters fit.
        if len(text) < TXT_FLOW_BYTES // 10 or "\n\n" not in text:
            chapters.append(chapter)
            continue
        start = size = pos = 0
        for i, end in enumerate(re.finditer(r"\n\n|\Z", text)):
            if i >= MAX_PARAGRAPHS:
                raise ConversionError(_("A chapter has too many paragraphs."))
            if i % 128 == 0:
                check_cancel(cancel)
            # A single oversized paragraph stays intact.
            length = end.start() - pos
            if length <= TXT_FLOW_BYTES:
                length = len(_paragraph(text[pos:end.start()]).encode("utf-8")) + len("<p></p>")
            if size and size + length > TXT_FLOW_BYTES:
                chapters.append(replace(chapter, text=text[start:pos - 2]))
                # Only the first file contains the source chapter heading.
                chapter = Chapter(chapter.title, "")
                start = pos
                size = 0
            size += length
            pos = end.end()
        chapters.append(replace(chapter, text=text[start:]))
    if len(chapters) != len(book.chapters):
        book.chapters, book.outline = chapters, outline


def _native_convert(source, destination, options, token, source_name):
    with tempfile.TemporaryDirectory(prefix="libro-source-") as directory:
        cover = None
        if options.cover_path:
            from .covers import MAX_COVER_BYTES, load_thumbnail, validate_cover

            # Validate an immutable, size-limited copy before starting any
            # costly PDF rasterization. Never silently drop a chosen cover.
            cover_dir = Path(directory) / "cover"
            cover_dir.mkdir()
            try:
                cover_file, _info = _snapshot(
                    Path(options.cover_path).expanduser().resolve(strict=True),
                    cover_dir, token, MAX_COVER_BYTES,
                )
                cover = validate_cover(cover_file.read_bytes())
            except (OSError, RuntimeError, ValueError):
                pass
            if cover is None or load_thumbnail(cover) is None:
                raise ConversionError(
                    _("Choose a valid PNG or JPEG cover (up to 4 MiB and 4 megapixels).")
                )
        snapshot, info = _snapshot(source, directory, token, file_size_limit(source))
        suffix = source_suffix(source)
        office_html = None
        if suffix in {".docx", ".odt"}:
            from .converter_office import load_office

            office_dir = Path(directory) / "office"
            office_dir.mkdir()
            book, office_html = load_office(snapshot, office_dir, token)
        elif suffix in {".azw", ".azw3"}:
            from .mobi import load_mobi

            book = load_mobi(snapshot, cancel=token, for_conversion=True)
        else:
            book = load_book(
                snapshot, cancel=token, source_name=source_name, for_conversion=True
            )
        if source_name and book.format == "TXT":
            book.title = Path(source_name).stem
        if cover is not None:
            book.cover = cover
        fixed = book.page_document is not None
        if fixed:
            original = book.page_document
            try:
                book = _fixed_book(book, options, _Phase(token, 0.0, 0.65))
            finally:
                session = getattr(original, "_session", None)
                if session is not None and hasattr(session, "close"):
                    session.close()
        elif options.first_page != 1 or options.last_page is not None:
            raise ConversionError(_("Page ranges are available for PDF, DjVu and CBZ."))
        if book.format == "TXT":
            _txt_metadata(book)
        if options.title:
            book.title = options.title
        if options.author:
            book.author = options.author
        if options.language:
            book.language = options.language
        if book.format == "TXT":
            _txt_outline(book, token)
            _txt_flows(book, token)
        modified = datetime.fromtimestamp(info.st_mtime, UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        if office_html is not None:
            return _write_markup(
                book,
                office_html,
                destination,
                None,
                token,
                modified,
                office_html,
                options,
            )
        if suffix in {".html", ".htm", ".xhtml", ".md", ".markdown"}:
            return _write_markup(
                book,
                snapshot,
                destination,
                source_name,
                token,
                modified,
                source,
                options,
            )
        result = write_epub(
            book,
            destination,
            cancel=_Phase(token, 0.65, 0.35) if fixed else token,
            modified=modified,
            fixed_layout=fixed and options.document_mode == "images",
        )
        result.conversion_warnings.extend(book.conversion_warnings)
        report_progress(token, 1, 1)
        return result


def convert_epub(source, destination, options=None, *, cancel=None, source_name=None):
    options = options or ConversionOptions()
    token = cancel if cancel is not None else OperationToken()
    source = Path(source).expanduser().resolve(strict=True)
    destination = Path(destination).expanduser().absolute()
    if source == destination.resolve() or destination.suffix.casefold() != ".epub":
        raise ConversionError(
            _("Choose an EPUB output filename different from the source.")
        )
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    info = source.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= file_size_limit(
        source
    ):
        raise ConversionError(_("The source book is empty or too large."))
    suffix = source_suffix(source)
    with native_process_cancellation(token):
        if suffix not in NATIVE_SUFFIXES:
            raise ConversionError(_("Unsupported conversion format."))
        return _native_convert(source, destination, options, token, source_name)
