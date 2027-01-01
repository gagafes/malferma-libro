"""Integration with real converter, library reload and page-local text alignment."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from malferma_libro.books import Book, Chapter, load_book
from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.epub_converter import ConversionOptions
from malferma_libro.paired_formats import Transfer, cards, format_badge, groups, transfer
from malferma_libro.storage import Library
from test_converter_quality import line, make_pdf


class FormatBadgeTests(unittest.TestCase):
    def test_badge_uses_distinct_linked_formats(self):
        pdf = dict(id="p", format="PDF", title="Story")
        epub = dict(id="e", format="EPUB", title="Story", source_pdf_id="p")
        other = dict(epub, id="second")
        unrelated = dict(id="txt", format="TXT", title="Story")
        families = groups([epub, other, pdf, unrelated])
        for record in (pdf, epub, other):
            self.assertEqual(format_badge(families[record["id"]]), "PDF + EPUB")
        self.assertEqual(format_badge(families.get("txt", ())), "")
        self.assertEqual(format_badge([epub, other]), "")
        self.assertEqual(format_badge(groups([pdf]).get("p", ())), "")


class PairTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = Library(self.root / "library")
        self.path = self.root / "book.pdf"
        make_pdf(self.path, [line(55, 705, f"Original page number {i}.")
                             + line(55, 530, f"A distinctive sentence on sheet {i}.")
                             for i in range(1, 4)])
        self.pdf = self.lib.import_book(self.path)
        self.doc = load_book(self.pdf["path"]).pdf_document

    def convert(self, **kw):
        result = convert_into_library(self.lib, [ConversionSource(Path(self.pdf["path"]))],
                                      ConversionOptions(**kw))
        self.assertFalse(result.failures)
        self.record, = result.imported
        self.assertEqual(self.record["source_pdf_id"], self.pdf["id"])
        return load_book(self.record["path"])

    def test_group_reload_filter_reconvert_delete(self):
        self.convert()
        self.convert()
        unrelated = self.root / "book.txt"
        unrelated.write_text("Another edition")
        self.lib.import_book(unrelated)
        lib = Library(self.lib.root)
        self.assertEqual(len(lib.books), 3)
        family = groups(lib.books)
        self.assertEqual(len(cards(lib.books, family)), 2)
        ep = lib.find(self.record["id"])
        self.assertEqual(cards([ep], family), [ep])
        lib.mark_opened(ep["id"])
        self.assertIs(cards(lib.books, family)[0], ep)
        lib.remove_book(self.pdf["id"])
        self.assertFalse(groups(lib.books))
        self.assertTrue(Path(ep["path"]).is_file())

    def test_forward_reverse_and_no_duplicate(self):
        epub = self.convert()
        layout = self.doc.page_text_layout(1)
        if not layout:
            self.skipTest("PDF text geometry unavailable")
        value = "A distinctive sentence"
        start = layout.text.index(value)
        offset = round(100000 * layout.boxes[start][1])
        self.lib.add_bookmark(self.pdf["id"], 1, offset, "Test", note="Keep this note.", page=2)
        self.pdf.update(chapter=1, offset=offset, quotes=[
            dict(chapter=1, start=start, color=2, text=value, note="Read again.")])
        before = deepcopy(self.pdf)
        mapped = transfer(self.pdf, epub, self.doc)
        ch, pos = mapped.position
        self.assertTrue(epub.chapters[ch].text[pos:].startswith(value))
        self.assertEqual(mapped.bookmarks[0]["note"], "Keep this note.")
        self.assertNotIn("page", mapped.bookmarks[0])
        self.assertEqual(mapped.quotes[0]["start"], pos)
        self.lib.merge_format_marks(self.record, mapped)
        self.record["quotes"][0]["note"] = "Edited here"
        self.lib.merge_format_marks(self.record, mapped)
        self.assertEqual(len(self.record["bookmarks"]), 1)
        self.assertEqual(len(self.record["quotes"]), 1)
        self.assertEqual(self.record["quotes"][0]["note"], "Edited here")
        self.assertEqual(before, self.pdf)
        self.record.update(chapter=ch, offset=pos)
        back = transfer(self.record, epub, self.doc)
        self.assertEqual(back.position, (1, offset))
        self.assertFalse(back.quotes or back.bookmarks)
        for mark in self.record["quotes"] + self.record["bookmarks"]:
            mark.pop("paired_from")
        back = transfer(self.record, epub, self.doc)
        self.assertEqual(back.bookmarks[0]["page"], 2)
        self.assertTrue(back.quotes[0]["text_boxes"])
        self.assertEqual(back.quotes[0]["start"], start)

    def test_deleted_copy_stays_deleted_after_restart(self):
        epub = self.convert()
        self.lib.add_bookmark(self.pdf["id"], 0, 0, "Original")
        mapped = transfer(self.pdf, epub, self.doc)
        self.lib.merge_format_marks(self.record, mapped)
        self.assertEqual(len(self.record["bookmarks"]), 1)
        self.record["bookmarks"].clear()
        self.lib.save()
        lib = Library(self.lib.root)
        target = lib.find(self.record["id"])
        lib.merge_format_marks(target, mapped)
        self.assertFalse(target["bookmarks"])
        self.assertEqual(len(lib.find(self.pdf["id"])["bookmarks"]), 1)

    def test_range_excludes_outside_marks(self):
        epub = self.convert(first_page=2, last_page=3)
        self.lib.add_bookmark(self.pdf["id"], 0, 0, "Outside")
        self.pdf.update(chapter=0)
        mapped = transfer(self.pdf, epub, self.doc)
        self.assertIsNone(mapped.position)
        self.assertFalse(mapped.bookmarks)
        self.pdf.update(chapter=1)
        self.assertEqual(transfer(self.pdf, epub, self.doc).position, (0, 0))

    def test_repeated_text_and_graphic_quotes_are_not_guessed(self):
        epub = Book("Book", "", [Chapter("A", "Original page number 1. " * 2,
                                          anchors={"page-1": 0})], "EPUB", compact_paragraphs=True)
        quote = dict(text="Original page number 1.", start=0, chapter=0, color=0)
        self.pdf["quotes"] = [quote, dict(quote, box=[0, 0, .1, .1])]
        self.assertFalse(transfer(self.pdf, epub, self.doc).quotes)
        epub.chapters[0].anchors.clear()
        self.assertIsNone(transfer(self.pdf, epub, self.doc).position)

    def test_save_rollback(self):
        self.convert()
        before = deepcopy(self.record)
        mapped = Transfer(bookmarks=[dict(chapter=0, offset=0, label="A")])
        with patch.object(self.lib, "save", side_effect=OSError), self.assertRaises(OSError):
            self.lib.merge_format_marks(self.record, mapped)
        self.assertEqual(before, self.record)
