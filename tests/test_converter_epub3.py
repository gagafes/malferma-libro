"""EPUB 3 writer contracts, including the final publication boundary."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from test_formats import png

from malferma_libro.books import Book, BookLink, Chapter, Footnote
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    _atomic_output,
    _validate_external,
    convert_epub,
    write_epub,
)
from malferma_libro.tasks import TaskCancelled

OPF = "EPUB/package.opf"
NAV = "EPUB/nav.xhtml"
CHAPTER = "EPUB/chapter-00001.xhtml"


class EPUB3Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.good = self.root / "source.epub"
        self.copy = self.root / "changed.epub"
        book = Book(
            "Book",
            "Author",
            [
                Chapter(
                    "First",
                    "See [1] and chapter two.",
                    footnotes=[Footnote(4, 7, "Note.")],
                    links=[BookLink(12, 23, chapter=1, offset=2)],
                    source_pages=[(0, 1)],
                ),
                Chapter("Second", "Second chapter.", source_pages=[(0, 2)]),
            ],
            "TXT",
            language="en",
        )
        write_epub(book, self.good, modified="2026-01-02T03:04:05Z")

    def rewrite(self, name, old, new, *, output=None):
        with ZipFile(self.good) as src, ZipFile(output or self.copy, "w") as dest:
            self.assertIn(name, src.namelist())
            for info in src.infolist():
                data = src.read(info)
                if info.filename == name:
                    self.assertIn(old, data)
                    data = data.replace(old, new, 1)
                dest.writestr(info, data)

    def rejected(self, changes):
        for name, old, new in changes:
            with self.subTest(member=name, value=new):
                self.rewrite(name, old, new)
                with self.assertRaises(ConversionError):
                    _validate_external(self.copy, None)

    def test_ocf_and_package_metadata(self):
        self.rejected(
            [
                ("mimetype", b"epub+zip", b"epub+bad"),
                ("META-INF/container.xml", b"EPUB/package.opf", b"EPUB/absent.opf"),
                (OPF, b'version="3.0"', b'version="2.0"'),
                (OPF, b'unique-identifier="bookid"', b'unique-identifier="missing"'),
                (OPF, b">Book<", b"> <"),
                (OPF, b">en<", b">en_US<"),
                (OPF, b"2026-01-02", b"2026-02-31"),
                (OPF, b"dcterms:modified", b"modified"),
            ]
        )

    def test_compressed_or_misplaced_mimetype(self):
        for compress in (False, True):
            with self.subTest(compress=compress), ZipFile(self.good) as src:
                with ZipFile(self.copy, "w") as dest:
                    entries = src.infolist()
                    if not compress:
                        entries.reverse()
                    for info in entries:
                        data = src.read(info)
                        if compress and info.filename == "mimetype":
                            info.compress_type = ZIP_DEFLATED
                        dest.writestr(info, data)
                with self.assertRaises(ConversionError):
                    _validate_external(self.copy, None)

    def test_manifest_and_reading_order(self):
        self.rejected(
            [
                (OPF, b'id="item2"', b'id="item1"'),
                (OPF, b'href="style.css"', b'href="missing.css"'),
                (OPF, b"text/css", b"image/png"),
                (OPF, b'properties="nav"', b'properties="other"'),
                (OPF, b'idref="item2"', b'idref="item1"'),
                (OPF, b'idref="item2"', b'idref="unknown"'),
                (OPF, b'idref="item3"', b'idref="item2"'),
            ]
        )

    def test_xhtml_navigation_footnotes_and_forward_references(self):
        self.rejected(
            [
                (NAV, b'epub:type="toc"', b'epub:type="other"'),
                (NAV, b"#page-1", b"#page-7"),
                (CHAPTER, b"http://www.w3.org/1999/xhtml", b"urn:wrong"),
                (CHAPTER, b'id="p0"', b'id="page-1"'),
                (CHAPTER, b"notes.xhtml#note-1", b"notes.xhtml#missing"),
                (CHAPTER, b"chapter-00002.xhtml#p2", b"chapter-00002.xhtml#p9"),
                (CHAPTER, b'href="style.css"', b'href="absent.css"'),
                ("EPUB/toc.ncx", b"#p0", b"#absent"),
                ("EPUB/toc.ncx", b"urn:sha256:", b"urn:other:"),
            ]
        )

    def test_fixed_layout_page_needs_viewport_and_embedded_image(self):
        comic = self.root / "comic.cbz"
        with ZipFile(comic, "w") as archive:
            archive.writestr("page.png", png(80, 100))
        self.good = self.root / "comic.epub"
        convert_epub(comic, self.good, ConversionOptions(document_mode="images"))
        self.rejected(
            [
                (CHAPTER, b'name="viewport"', b'name="wrong"'),
                (CHAPTER, b"width=80", b"width=0"),
                (CHAPTER, b'src="image-', b'src="absent-'),
                (CHAPTER, b"alt=", b"data-alt="),
            ]
        )

    def test_invalid_result_never_published_even_if_reader_would_accept_it(self):
        def build(path):
            self.rewrite(NAV, b"#p0", b"#missing", output=path)

        with (
            patch("malferma_libro.epub_converter.load_book") as reader,
            self.assertRaises(ConversionError),
        ):
            _atomic_output(self.copy, build, None, validate_content=True)
        reader.assert_not_called()
        self.assertFalse(self.copy.exists())
        self.assertFalse(list(self.root.glob(".libro-epub-*")))

    def test_cancel_during_validation(self):
        calls = 0

        def stop():
            nonlocal calls
            calls += 1
            return calls == 4

        with self.assertRaises(TaskCancelled):
            _validate_external(self.good, stop)

    def test_writer_samples(self):
        # The normal suite runs offline. Release checks supply the pinned W3C jar.
        source = self.root / "article.html"
        (self.root / "picture.png").write_bytes(png(120, 180))
        source.write_text(
            '<h1 id="one">Title</h1><p><a href="#two">Next</a></p>'
            '<figure><img alt="Map" src="picture.png"><figcaption>Map</figcaption></figure>'
            '<h2 id="two">End</h2><p>Final text.</p>'
        )
        convert_epub(source, self.root / "article.epub")
        comic = self.root / "comic.cbz"
        with ZipFile(comic, "w") as archive:
            archive.writestr("page.png", png(80, 100))
        convert_epub(
            comic, self.root / "comic.epub", ConversionOptions(document_mode="images")
        )
        rtf = self.root / "sample.rtf"
        rtf.write_bytes(
            rb"{\rtf1\ansi\ansicpg1251\deflang1049\outlinelevel0 Chapter\par"
            rb"\pard Text {\b bold} \u1040?{\footnote Note.}\par"
            rb"{\pict\pngblip " + png(48, 60).hex().encode() + b"}}"
        )
        convert_epub(rtf, self.root / "rtf.epub")
        for path in sorted(self.root.glob("*.epub")):
            with self.subTest(file=path.name):
                _validate_external(path, None)
                if jar := os.environ.get("EPUBCHECK_JAR"):
                    subprocess.run(
                        ["java", "-jar", jar, str(path), "--failonwarnings"],
                        check=True,
                        timeout=90,
                    )
