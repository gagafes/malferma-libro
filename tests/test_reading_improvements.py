import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from malferma_libro.books import Book, Chapter, _fb2, _html_details
from malferma_libro.markup import load_markdown
from malferma_libro.search import text_matches
from malferma_libro.storage import _normalize_settings
from malferma_libro.textlayout import document_is_rtl


class ReadingImprovements(unittest.TestCase):
    def test_markdown_duplicate_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "book.md"
            path.write_text("[TOC]\n\n# Глава\n\nТекст\n\nГлава\n-----\n\n"
                            "[Вторая](#глава-1)\n\n```\n[TOC]\n```", encoding="utf-8")
            book = load_markdown(path)
        chapter = book.chapters[0]
        self.assertEqual(chapter.text, "[TOC]\n\nГлава\n\nТекст\n\nГлава\n\nВторая\n\n[TOC]\n")
        self.assertEqual([entry.title for entry in book.outline], ["Глава", "Глава"])
        targets = [entry.offset for entry in book.outline]
        self.assertLess(*targets)
        self.assertEqual([chapter.text[i:i + 5] for i in targets], ["Глава"] * 2)
        contents, jump = chapter.links
        self.assertTrue(contents.show_contents)
        self.assertEqual(chapter.text[contents.start:contents.end], "[TOC]")
        self.assertEqual(jump.offset, targets[1])

    def test_markdown_preserves_published_duplicate_links(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "book.md"
            path.write_text("[Alias](#section-1) [Second](#section-2) [Third](#section-3)\n\n"
                            "# Section\n\nOne\n\n# Section\n\nTwo\n\n# Section\n\nThree", encoding="utf-8")
            book = load_markdown(path)
        _, second, third = [item.offset for item in book.outline]
        self.assertEqual([link.offset for link in book.chapters[0].links], [second, second, third])

    def test_heading_ranges(self):
        result = _html_details(b'<h1>Title</h1><p>Body</p><h2>A <i>chapter</i></h2>'
                               b'<p role="heading" aria-level="3">End</p>', "example")
        self.assertEqual([(result.text[i:j], level) for i, j, level in result.headings],
                         [("Title", 1), ("A chapter", 2), ("End", 3)])

    def test_fb2_title_keeps_saved_offsets(self):
        data = b'<FictionBook><body><section><title><p>One</p></title><p>Body</p></section></body></FictionBook>'
        chapter = _fb2(data, Path("sample.fb2")).chapters[0]
        self.assertEqual(chapter.display_title, "One")
        self.assertEqual(chapter.text, "Body")

    def test_diacritic_offsets(self):
        with patch("malferma_libro.search.SEARCH_CHUNK_CHARS", 2):
            text = "café Cafe\u0301"
            self.assertEqual(list(text_matches(text, "cafe", ignore_diacritics=True)), [(0, 4), (5, 10)])
            self.assertEqual(list(text_matches(text, "cafe")), [(5, 9)])
            self.assertEqual(list(text_matches(text, "\u0301", ignore_diacritics=True)), [])
            self.assertEqual(list(text_matches("Straße", "strasse", ignore_diacritics=True)), [(0, 6)])

    def test_direction(self):
        book = Book("Book", "", [Chapter("", "Title"), Chapter("", "שלום לכולם")], "TXT")
        self.assertTrue(document_is_rtl(book))
        book.chapters.pop()
        self.assertFalse(document_is_rtl(book))
        book.language = "ar-EG"
        self.assertTrue(document_is_rtl(book))

    def test_layout_settings(self):
        self.assertEqual(_normalize_settings({"paragraph_indent": 300})["paragraph_indent"], 120)
        self.assertFalse(_normalize_settings({"justify_text": "yes"})["justify_text"])
