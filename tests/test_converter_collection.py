"""A collection publishes one verified EPUB or nothing."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from test_formats import png

from malferma_libro.books import Book, BookLink, Chapter, Footnote, load_book
from malferma_libro.converter_batch import BatchToken, ConversionSource
from malferma_libro.converter_collection import convert_collection
from malferma_libro.converter_css import PRESETS
from malferma_libro.epub_converter import ConversionError, ConversionOptions, write_epub
from malferma_libro.illustrations import ImageData, InlineImage
from malferma_libro.storage import Library
from malferma_libro.tasks import TaskCancelled


class CollectionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = Library(self.root / "library")
        self.sources = []
        self.opts = ConversionOptions(title="Две книги", css_template=PRESETS[0])
        for number in (1, 2):
            path = self.root / f"{number}.epub"
            chapters = [
                Chapter("First", "See [1] and chapter two.",
                        footnotes=[Footnote(4, 7, f"Note {number}.")],
                        links=[BookLink(12, 23, chapter=1, offset=2)]),
                Chapter("Second", f"Second chapter of book {number}.",
                        images=[InlineImage(0, ImageData(png(80, 120), "png", 80, 120))]),
            ]
            write_epub(Book(f"Book {number}", f"Author {number}", chapters, "TXT", language="en"), path)
            self.sources.append(ConversionSource(path))

    def test_collection_order_navigation_notes_and_images(self):
        originals = [s.path.read_bytes() for s in self.sources]
        folder = self.root / "out"
        folder.mkdir()
        existing = folder / "Две книги.epub"
        existing.write_bytes(b"existing")
        batch = convert_collection(self.lib, self.sources[::-1], self.opts, cancel=BatchToken(), folder=folder)
        self.assertEqual(len(batch.exported), 1)
        self.assertFalse(self.lib.books)
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertEqual([s.path.read_bytes() for s in self.sources], originals)
        book = load_book(batch.exported[0])
        self.assertEqual(book.title, self.opts.title)
        self.assertEqual(book.author, "Author 2, Author 1")
        self.assertEqual([n.title for n in book.outline if n.level == 0], ["Book 2", "Book 1"])
        for start, number in ((0, 2), (2, 1)):
            chapter = book.chapters[start]
            self.assertEqual(chapter.footnotes[0].text, f"Note {number}.")
            self.assertEqual(chapter.links[0].chapter, start + 1)
            self.assertEqual(chapter.links[0].offset, 2)
            self.assertIn(f"book {number}", book.chapters[start + 1].text)
            self.assertEqual(len(book.chapters[start + 1].images), 1)
        with ZipFile(batch.exported[0]) as z:
            self.assertIn(b"line-height: 1.32", z.read("EPUB/style.css"))
            self.assertEqual(z.read("EPUB/notes.xhtml").count(b'epub:type="backlink"'), 2)
        self.assertFalse(batch.warnings)

    def test_mixed_formats_and_library_only(self):
        plain = self.root / "first.txt"
        plain.write_text("A small tale about an old ship.")
        html = self.root / "second.html"
        html.write_text("<h1>Another tale</h1><p>A distant island.</p>")
        sources = [ConversionSource(plain, title="Story"), ConversionSource(html)]
        batch = convert_collection(self.lib, sources, self.opts, cancel=BatchToken())
        self.assertEqual(len(batch.imported), 1)
        self.assertEqual(len(self.lib.books), 1)
        result = load_book(batch.imported[0]["path"])
        text = " ".join(ch.text for ch in result.chapters)
        self.assertLess(text.index("old ship"), text.index("distant island"))
        self.assertEqual(batch.reports[0][2]["toc"], batch.reports[0][2]["source"]["toc"])

    def test_failure_and_cancellation_publish_nothing(self):
        self.sources[1].path.unlink()
        with self.assertRaises((ConversionError, OSError)):
            convert_collection(self.lib, self.sources, self.opts, cancel=BatchToken())
        self.assertFalse(self.lib.books)
        token = BatchToken()
        token.add_progress_callback(lambda done, total: token.cancel() if done >= 1 else None)
        with self.assertRaises(TaskCancelled):
            convert_collection(self.lib, self.sources, self.opts, cancel=token, folder=self.root)
        self.assertFalse((self.root / "Две книги.epub").exists())
