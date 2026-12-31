"""Reprocess EPUB containers without flattening the publisher's documents."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

from test_books import write_epub
from test_formats import png

from malferma_libro.books import load_book
from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_preview import preview_sample
from malferma_libro.converter_preview_index import PreviewSession
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken, TaskCancelled


class ExistingEPUBTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = write_epub(self.root / "Book.EPUB", extra=[
            ("OPS/style.css", "p { color: navy }"), ("OPS/type.woff", b"font data")])
        self.out = self.root / "new.epub"

    def test_metadata_and_exact_resources(self):
        before = self.src.read_bytes()
        opts = ConversionOptions(title="A & B", author="Автор", language="ru",
                                 series="Том", volume="2", isbn="9780306406157",
                                 publisher="Издатель", year="2025", genre="Роман", description="Текст")
        result = convert_epub(self.src, self.out, opts)
        self.assertEqual(self.src.read_bytes(), before)
        self.assertEqual((result.title, result.author, result.language), ("A & B", "Автор", "ru"))
        for key in ("series", "volume", "publisher", "year", "genre", "description", "isbn"):
            self.assertEqual(result.publication[key], getattr(opts, key))
        with ZipFile(self.src) as src, ZipFile(self.out) as out:
            self.assertEqual(out.namelist()[0], "mimetype")
            self.assertEqual(out.getinfo("mimetype").compress_type, ZIP_STORED)
            for name in src.namelist():
                if name != "OPS/book.opf":
                    self.assertEqual(src.read(name), out.read(name))
        self.assertEqual(result.outline, load_book(self.src).outline)
        self.assertGreater(result.conversion_report["text_sections"], 0)

    def test_cover_and_another_pass(self):
        image = self.root / "cover.png"
        image.write_bytes(png(120, 180))
        first = convert_epub(self.src, self.out, ConversionOptions(cover_path=image))
        self.assertEqual(first.cover.data, image.read_bytes())
        again = self.root / "again.epub"
        second = convert_epub(self.out, again, ConversionOptions(cover_style="night"))
        self.assertNotEqual(first.cover.data, second.cover.data)
        self.assertEqual(first.outline, second.outline)

    def test_no_overwrite_cancel_and_protection(self):
        with self.assertRaises(ConversionError):
            convert_epub(self.src, self.src)
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            convert_epub(self.src, self.out, cancel=token)
        with ZipFile(self.src, "a") as archive:
            archive.writestr("META-INF/encryption.xml", "<encryption/>")
        with self.assertRaises(ConversionError):
            convert_epub(self.src, self.out)
        self.assertFalse(self.out.exists())

    def test_preview_and_batch(self):
        source = ConversionSource(self.src)
        opts = ConversionOptions(title="New title")
        session = PreviewSession()
        self.addCleanup(session.close)
        for cache in (None, session):
            result = preview_sample(source, opts, 1, OperationToken(), "en", session=cache)
            self.assertTrue(result["chapters"])
        lib = Library(self.root / "library")
        batch = convert_into_library(lib, [source], opts, folder=self.root)
        self.assertFalse(batch.failures)
        self.assertEqual(load_book(batch.exported[0]).title, "New title")
        self.assertFalse(lib.books)

    def test_epub2_ncx_and_series(self):
        src = self.root / "older.epub"
        package = """<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">
        <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
        <dc:title>Original</dc:title><dc:identifier id="uid">test</dc:identifier>
        <dc:creator>One</dc:creator><dc:creator>Two</dc:creator><dc:language>en</dc:language>
        </metadata><manifest>
        <item id="c" media-type="application/xhtml+xml" href="chapter.xhtml"/>
        <item id="n" media-type="application/x-dtbncx+xml" href="toc.ncx"/>
        </manifest><spine toc="n"><itemref idref="c"/></spine></package>"""
        ncx = """<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>
        <navPoint id="n"><navLabel><text>Beginning</text></navLabel>
        <content src="chapter.xhtml"/></navPoint></navMap></ncx>"""
        write_epub(src, overrides={"OPS/book.opf": package}, extra=[("OPS/toc.ncx", ncx)])
        opts = ConversionOptions(series="Works", volume="3", title="Revised")
        result = convert_epub(src, self.out, opts)
        self.assertEqual(result.author, "One, Two")
        self.assertEqual(result.title, "Revised")
        self.assertEqual(result.publication["volume"], "3")
        with ZipFile(self.out) as archive:
            self.assertIn(b'version="2.0"', archive.read("OPS/book.opf"))
            self.assertEqual(archive.read("OPS/toc.ncx"), ncx.encode())

    def test_library_import_preserves_original_and_no_edit_keeps_package(self):
        lib = Library(self.root / "library")
        original = lib.import_book(self.src)
        path = Path(original["path"])
        batch = convert_into_library(lib, [ConversionSource(path)], ConversionOptions(title="Revised"))
        self.assertFalse(batch.failures)
        self.assertEqual(len(lib.books), 2)
        self.assertEqual(path.read_bytes(), self.src.read_bytes())
        self.assertEqual(batch.imported[0]["title"], "Revised")
        convert_epub(self.src, self.out)
        with ZipFile(self.src) as src, ZipFile(self.out) as dst:
            self.assertEqual(src.read("OPS/book.opf"), dst.read("OPS/book.opf"))

    def test_interrupted_or_changed_content_never_published(self):
        from unittest.mock import patch

        original = ZipFile.writestr

        def damaged(archive, name, data, *args, **kwargs):
            if name == "OPS/chapter.xhtml":
                data = data.replace("Надія".encode(), b"Lost")
            return original(archive, name, data, *args, **kwargs)

        with patch.object(ZipFile, "writestr", damaged), self.assertRaises(ConversionError):
            convert_epub(self.src, self.out)
        self.assertFalse(self.out.exists())

    def test_signed_input_is_left_intact(self):
        with ZipFile(self.src, "a") as archive:
            archive.writestr("META-INF/signatures.xml", "<signatures/>")
        original = self.src.read_bytes()
        with self.assertRaises(ConversionError):
            convert_epub(self.src, self.out, ConversionOptions(title="New"))
        self.assertEqual(self.src.read_bytes(), original)
        self.assertFalse(self.out.exists())
