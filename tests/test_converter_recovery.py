"""Recover readable EPUB content only inside a verified ZIP container."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from malferma_libro.books import BookError, load_book
from malferma_libro.converter_batch import ConversionSource
from malferma_libro.converter_preview import preview_sample
from malferma_libro.converter_preview_index import PreviewSession
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.tasks import OperationToken, TaskCancelled


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        text = self.root / "source.txt"
        text.write_text("\n\n".join(f"Chapter {i}\n\n" + (word + " ") * 50
                                    for i, word in enumerate(("Alpha", "Beta", "Gamma"), 1)))
        self.good = self.root / "good.epub"
        convert_epub(text, self.good, ConversionOptions(title="Three"))
        self.bad = self.root / "broken.epub"
        self.out = self.root / "result.epub"

    def damage(self, remove=(), **replacements):
        with ZipFile(self.good) as src, ZipFile(self.bad, "w") as dst:
            for name in src.namelist():
                if name not in remove and name not in replacements:
                    dst.writestr(name, src.read(name))
            for name, value in replacements.items():
                dst.writestr(name, value)

    def recover(self):
        before = self.bad.read_bytes()
        result = convert_epub(self.bad, self.out)
        self.assertEqual(self.bad.read_bytes(), before)
        self.assertTrue(result.conversion_warnings)
        self.assertEqual(load_book(self.out).title, result.title)
        return result

    def test_container_only_keeps_content_and_layout(self):
        self.damage(["META-INF/container.xml", "mimetype"])
        self.assertEqual(self.recover().title, "Three")
        with ZipFile(self.good) as src, ZipFile(self.out) as dst:
            for name in src.namelist():
                if not name.startswith("META-INF/"):
                    self.assertEqual(src.read(name), dst.read(name))

    def test_partial_book(self):
        self.damage(["EPUB/chapter-00002.xhtml"])
        book = self.recover()
        text = " ".join(c.text for c in book.chapters)
        self.assertNotIn("Beta", text)
        self.assertLess(text.index("Alpha"), text.index("Gamma"))
        self.assertIn("chapter-00002.xhtml", " ".join(book.conversion_warnings))

    def test_broken_navigation(self):
        self.damage(**{"EPUB/nav.xhtml": "<broken"})
        book = self.recover()
        self.assertEqual(len(book.chapters), 3)
        self.assertEqual(len(book.outline), 3)

    def test_missing_package_and_preview(self):
        self.damage(["EPUB/package.opf"])
        book = self.recover()
        self.assertEqual(len(book.chapters), 3)
        session = PreviewSession()
        self.addCleanup(session.close)
        for cache in (None, session):
            result = preview_sample(ConversionSource(self.bad), ConversionOptions(), 1,
                                    OperationToken(), "en", session=cache)
            self.assertTrue(result["warnings"])
            self.assertTrue(result["chapters"])

    def test_protection_ambiguity_and_unsafe_archives(self):
        for name in ("META-INF/encryption.xml", "META-INF/signatures.xml", "../bad.xhtml", "other.opf"):
            with self.subTest(name=name):
                self.damage(["META-INF/container.xml"], **{name: "data"})
                with self.assertRaises((ConversionError, BookError)):
                    convert_epub(self.bad, self.out)
                self.assertFalse(self.out.exists())

    def test_no_readable_text_or_cancel(self):
        self.bad.write_bytes(b"not a zip")
        with self.assertRaises((BookError, ConversionError)):
            convert_epub(self.bad, self.out)
        self.damage(["EPUB/chapter-00001.xhtml", "EPUB/chapter-00002.xhtml", "EPUB/chapter-00003.xhtml"])
        with self.assertRaises((BookError, ConversionError)):
            convert_epub(self.bad, self.out)
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            convert_epub(self.bad, self.out, cancel=token)
        self.assertFalse(self.out.exists())

    def test_missing_spine_uses_navigation_not_archive_order(self):
        from xml.etree import ElementTree as ET

        with ZipFile(self.good) as src:
            package = ET.fromstring(src.read("EPUB/package.opf"))
            package.remove(package.find("{*}spine"))
            nav = src.read("EPUB/nav.xhtml").replace(b"chapter-00001", b"temporary")
            nav = nav.replace(b"chapter-00002", b"chapter-00001").replace(b"temporary", b"chapter-00002")
        self.damage(**{"EPUB/package.opf": ET.tostring(package), "EPUB/nav.xhtml": nav})
        book = self.recover()
        self.assertIn("Beta", book.chapters[0].text)
        self.assertIn("Alpha", book.chapters[1].text)

    def test_empty_section_warns_and_preserves_survivors(self):
        self.damage(**{"EPUB/chapter-00002.xhtml": b""})
        book = self.recover()
        self.assertEqual(len(book.chapters), 2)
        self.assertIn("chapter-00002.xhtml", " ".join(book.conversion_warnings))

    def test_no_package_or_navigation_uses_natural_file_order(self):
        with ZipFile(self.bad, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            for number in (10, 2, 1):
                archive.writestr(f"part{number}.xhtml", f"<html><body><p>Text {number}</p></body></html>")
        book = self.recover()
        self.assertEqual([ch.text for ch in book.chapters], ["Text 1", "Text 2", "Text 10"])
