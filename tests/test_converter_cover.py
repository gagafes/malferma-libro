"""Custom EPUB covers, including isolation of per-book overrides."""

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.covers import MAX_COVER_BYTES, extract_cover
from malferma_libro.epub_converter import ConversionError, ConversionOptions, convert_epub
from malferma_libro.storage import Library
from test_formats import png
from test_illustrations import jpeg_header


class ConverterCoverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "sample.txt"
        self.source.write_text("A small book.")
        self.cover = self.root / "Обложка.png"
        self.cover.write_bytes(png(120, 180))
        self.options = ConversionOptions(cover_path=self.cover)
        self.output = self.root / "result.epub"

    def test_worker_accepts_png_and_keeps_source_unchanged(self):
        library = Library(self.root / "library")
        source = ConversionSource(self.source)
        result = convert_into_library(library, [source], self.options)
        self.assertFalse(result.failures)
        self.assertEqual(extract_cover(result.imported[0]["path"]).data, png(120, 180))
        self.assertEqual(self.source.read_text(), "A small book.")
        self.assertEqual(self.cover.read_bytes(), png(120, 180))

    def test_batch_does_not_apply_single_book_cover(self):
        library = Library(self.root / "library")
        other = self.root / "another.txt"
        other.write_text("A second book.")
        sources = [ConversionSource(path) for path in (self.source, other)]
        result = convert_into_library(library, sources, self.options)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.imported), 2)
        for record in result.imported:
            self.assertIsNone(extract_cover(record["path"]))

    def test_custom_jpeg_supersedes_html_cover_without_removing_inline_image(self):
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        custom = self.root / "alternative.jpg"
        pixels = GdkPixbuf.Pixbuf.new_from_file(str(self.cover))
        pixels.savev(str(custom), "jpeg", [], [])
        html = self.root / "sample.html"
        (self.root / "cover.png").write_bytes(png(10, 15))
        html.write_text(
            '<html><head><link type="image/x-cover" href="cover.png"/></head>'
            '<body><p>Chapter one.</p><img src="cover.png" alt="Photo"/></body></html>'
        )
        book = convert_epub(html, self.output, ConversionOptions(cover_path=custom))
        self.assertEqual(book.cover.mime_type, "image/jpeg")
        self.assertEqual(book.cover.data, custom.read_bytes())
        self.assertEqual(book.chapters[0].images[0].image.data, png(10, 15))

    def test_image_mode_preserves_first_page_alongside_custom_cover(self):
        comic = self.root / "pages.cbz"
        with ZipFile(comic, "w") as archive:
            archive.writestr("page.png", png(90, 150))
        options = ConversionOptions(document_mode="images", cover_path=self.cover)
        book = convert_epub(comic, self.output, options)
        self.assertEqual(book.cover.data, self.cover.read_bytes())
        self.assertEqual(len(book.chapters), 1)
        self.assertEqual(len(book.chapters[0].images), 1)
        self.assertNotEqual(book.chapters[0].images[0].image.data, book.cover.data)

    def test_invalid_missing_or_oversized_cover_never_publishes_output(self):
        for data in (b"<svg/>", jpeg_header(20, 20), png(4097, 1),
                     b"x" * (MAX_COVER_BYTES + 1), None):
            with self.subTest(size=len(data) if data else None):
                if data is None:
                    self.cover.unlink()
                else:
                    self.cover.write_bytes(data)
                with self.assertRaises(ConversionError):
                    convert_epub(self.source, self.output, self.options)
                self.assertFalse(self.output.exists())
                self.assertEqual(self.source.read_text(), "A small book.")
