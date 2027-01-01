"""Inject silent omissions while leaving the EPUB XML and navigation valid."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from malferma_libro import epub_converter as converter
from malferma_libro.books import Book, Chapter, Footnote
from malferma_libro.converter_report import report_text
from malferma_libro.converter_text_check import retained
from malferma_libro.epub_markup import MarkupDocument


class TextCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "checked.epub"

    def test_normalization_and_order(self):
        self.assertTrue(retained("«Сло-\nво» — в книге", '"Слово" в\xa0книге'))
        self.assertFalse(retained("abc abc", "abc"))
        self.assertFalse(retained("Пример 1", "Пример 2"))
        self.assertFalse(retained("a b c", "c b a"))

    def test_lost_paragraph_with_equal_length_replacement(self):
        original = converter._Writer.chapter

        def damaged(*args):
            return original(*args).replace("second", "absent")

        book = Book(
            "Book",
            "",
            [Chapter("A", "first"), Chapter("B", "one\n\nsecond\n\nthree")],
            "TXT",
        )
        with patch.object(converter._Writer, "chapter", damaged):
            opened = converter.write_epub(book, self.out)
        self.assertEqual(opened.conversion_report["text_sections"], 2)
        self.assertIn("2", report_text(opened.conversion_report))
        self.assertEqual(len(opened.conversion_warnings), 1)
        self.assertIn("2", opened.conversion_warnings[0])

    def test_deduplicated_note(self):
        notes = [Footnote(1, 4, "Note body"), Footnote(5, 8, "Note body")]
        book = Book("Book", "", [Chapter("A", "A[1]B[1]", footnotes=notes)], "FB2")
        with patch.object(converter, "_note_html", return_value="Note"):
            opened = converter.write_epub(book, self.out)
        self.assertEqual(len(opened.conversion_warnings), 1)
        self.assertIn("1", opened.conversion_warnings[0])

    def test_markup(self):
        path = self.out.with_suffix(".html")
        path.write_text("<p>Some <em>important</em> words</p>")
        original = MarkupDocument.serialize

        def damaged(*args):
            return original(*args).replace("important", "")

        with patch.object(MarkupDocument, "serialize", damaged):
            opened = converter.convert_epub(path, self.out)
        self.assertEqual(len(opened.conversion_warnings), 1)

    def test_preprocessing_loss_prevents_publish(self):
        path = self.out.with_suffix(".txt")
        path.write_text("First paragraph.\n\nLost paragraph.")
        with patch.object(converter, "_unwrap_txt", return_value="First paragraph."):
            with self.assertRaises(converter.ConversionError):
                converter.convert_epub(path, self.out)
        self.assertFalse(self.out.exists())

    def test_healthy_export(self):
        path = self.out.with_suffix(".txt")
        path.write_text('Он сказал: "Слово".\n\nПовтор.\n\nПовтор.')
        opened = converter.convert_epub(path, self.out)
        self.assertFalse(opened.conversion_warnings)
        self.assertEqual(opened.conversion_report["text_sections"], 1)
