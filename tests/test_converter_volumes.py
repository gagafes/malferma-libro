"""Volume boundaries, navigation and publication through the real worker."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from test_formats import png

from malferma_libro.books import (
    Book,
    BookLink,
    Chapter,
    Footnote,
    NavigationEntry,
    load_book,
)
from malferma_libro.converter_batch import ConversionSource
from malferma_libro.converter_css import PRESETS
from malferma_libro.converter_text_check import flow_signature
from malferma_libro.converter_volumes import convert_volumes, volumes
from malferma_libro.epub_converter import ConversionError, ConversionOptions, write_epub
from malferma_libro.illustrations import ImageData, InlineImage
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken, TaskCancelled


class VolumeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = Library(self.root / "library")
        self.output = self.root / "out"
        self.output.mkdir()
        self.path = self.root / "input.epub"
        self.chapters = [
            Chapter("A", "See B and C.", links=[BookLink(4, 5, chapter=1), BookLink(10, 11, chapter=2)]),
            Chapter("B", "Second chapter. " * 20),
            Chapter("C", "See [1] and D.", footnotes=[Footnote(4, 7, "Endnote.")],
                    links=[BookLink(12, 13, chapter=3)],
                    images=[InlineImage(0, ImageData(png(80, 120), "png", 80, 120))]),
            Chapter("D", "Final chapter."),
        ]
        self.book = Book("Book", "Author", self.chapters, "EPUB", language="en",
                         outline=[NavigationEntry(ch.title, i, level=i % 2) for i, ch in enumerate(self.chapters)])
        write_epub(self.book, self.path)

    def convert(self, n=2, folder=None, cancel=None):
        return convert_volumes(self.lib, ConversionSource(self.path), ConversionOptions(css_template=PRESETS[2]),
                               n, cancel=cancel or OperationToken(), folder=folder)

    def test_export_all_and_preserve_links(self):
        original = self.path.read_bytes()
        result = self.convert(folder=self.output)
        self.assertEqual(len(result.exported), 2)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(self.lib.books)
        self.assertFalse(result.warnings)
        one, two = map(load_book, result.exported)
        self.assertEqual([x.title for x in one.outline], ["A", "B"])
        self.assertEqual([x.title for x in two.outline], ["C", "D"])
        self.assertEqual(one.chapters[0].links[0].chapter, 1)
        self.assertIn("2 · C", one.chapters[0].footnotes[0].text)
        self.assertEqual(two.chapters[0].links[0].chapter, 1)
        self.assertEqual(two.chapters[0].footnotes[0].text, "Endnote.")
        self.assertEqual(len(two.chapters[0].images), 1)
        self.assertEqual(two.publication["volume"], "2")
        self.assertEqual(one.publication["series"], "Book")
        self.assertEqual(flow_signature(one.chapters + two.chapters, None), flow_signature(self.chapters, None))
        with ZipFile(result.exported[1]) as archive:
            self.assertIn(b"line-height: 1.55", archive.read("EPUB/style.css"))
        again = self.convert(folder=self.output)
        self.assertFalse(set(result.exported) & set(again.exported))

    def test_library_import(self):
        batch = self.convert()
        self.assertEqual(len(batch.imported), 2)
        self.assertEqual(len(self.lib.books), 2)
        self.assertNotEqual(batch.imported[0]["id"], batch.imported[1]["id"])
        self.assertEqual(len(batch.reports), 2)

    def test_internal_outline_offsets_and_ranges(self):
        text = "Part A\n\nSee B.\n\nPart B\n\nSee [2] here."
        cut = text.index("Part B")
        note = text.index("[2]")
        chapter = Chapter("A", text, footnotes=[Footnote(note, note + 3, "Local")],
                          links=[BookLink(text.index("B"), text.index("B") + 1, chapter=0, offset=cut)],
                          headings=[(cut, cut + 6, 1)], conversion_styles=[(0, len(text), "strong")])
        book = Book("Title", "Author", [chapter], "EPUB",
                    outline=[NavigationEntry("A", 0), NavigationEntry("B", 0, cut)])
        one, two = volumes(book, 2)
        self.assertEqual(one.chapters[0].text + two.chapters[0].text, text)
        self.assertEqual(two.chapters[0].headings, [(0, 6, 1)])
        self.assertEqual(two.chapters[0].conversion_styles, [(0, len(text) - cut, "strong")])
        self.assertEqual(two.chapters[0].footnotes[0].start, note - cut)
        self.assertIn("2 · B", one.chapters[0].footnotes[0].text)
        self.assertEqual(two.outline[0].offset, 0)
        self.assertEqual(chapter.footnotes[0].start, note)

    def test_paragraph_fallback_and_protected_verse(self):
        text = "One\n\nLine A\n\nLine B\n\nTwo"
        chapter = Chapter("Only", text, literary_blocks=[(5, text.index("Two") - 2, "stanza")])
        book = Book("Title", "", [chapter], "TXT")
        parts = list(volumes(book, 3))
        self.assertEqual("".join(p.chapters[0].text for p in parts), text)
        self.assertIn("Line A\n\nLine B", parts[1].chapters[0].text)
        with self.assertRaises(ConversionError):
            list(volumes(book, 4))

    def test_failure_does_not_publish_partial_books(self):
        with self.assertRaises(ConversionError):
            self.convert(20, self.output)
        self.assertFalse(list(self.output.iterdir()))
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            self.convert(2, self.output, token)
        self.assertFalse(self.lib.books)

    def test_plain_text_fallback_localization_and_order(self):
        self.lib.update_settings({"interface_language": "ru"})
        self.path = self.root / "Чтение.txt"
        paragraphs = [f"Абзац номер {i}. Вечером мы вместе читали книгу." for i in range(1, 41)]
        self.path.write_text("\n\n".join(paragraphs))
        batch = self.convert(3, self.output)
        texts = []
        for i, path in enumerate(batch.exported, 1):
            book = load_book(path)
            self.assertTrue(book.title.endswith(f"Том {i}"))
            texts.extend(ch.text for ch in book.chapters)
        self.assertEqual(" ".join(" ".join(texts).split()), " ".join(paragraphs))

    def test_fixed_pages(self):
        self.path = self.root / "book.cbz"
        with ZipFile(self.path, "w") as archive:
            for i in range(4):
                archive.writestr(f"{i}.png", png(90 + i, 120))
        result = convert_volumes(self.lib, ConversionSource(self.path), ConversionOptions(document_mode="images"),
                                 2, cancel=OperationToken(), folder=self.output)
        for path in result.exported:
            with ZipFile(path) as archive:
                self.assertIn(b"pre-paginated", archive.read("EPUB/package.opf"))
            self.assertEqual(len(load_book(path).chapters), 2)
