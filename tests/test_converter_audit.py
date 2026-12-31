"""Regression cases for EPUB converter audits through Alpha 46."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from malferma_libro.books import Chapter, load_book
from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_preview import preview_sample
from malferma_libro.converter_preview_index import PreviewSession
from malferma_libro.converter_resume import load_saved_queue
from malferma_libro.converter_text_check import flow_signature, retained
from malferma_libro.epub_converter import ConversionOptions, convert_epub
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken


class AuditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "result.epub"

    def test_reciprocal_numbered_note_and_repeat(self):
        path = self.root / "book.html"
        path.write_text(
            '<html><body><h1>Chapter 1</h1><p>First<a href="#Nt_1" id="r1"><sup>[1]</sup></a>. '
            'Again<a href="#Nt_1"><sup>[1]</sup></a>.</p>'
            '<p><a id="regular" href="#other">[2]</a> Ordinary link.</p>'
            '<p id="other">A different destination.</p>'
            '<p>Folio <span class="pagenum"><a id="page1"></a>[1]</span></p><h1>NOTES</h1>'
            '<div class="note"><p><a href="#r1" id="Nt_1">[1]</a> Note body.</p></div>'
            '</body></html>'
        )
        convert_epub(path, self.out)
        book = load_book(self.out)
        self.assertEqual([n.text for c in book.chapters for n in c.footnotes], ["Note body."] * 2)
        with ZipFile(self.out) as archive:
            body = b"".join(archive.read(k) for k in archive.namelist() if "chapter-" in k)
        self.assertEqual(body.count(b'epub:type="noteref"'), 2)
        self.assertEqual(body.count(b'epub:type="backlink"'), 2)

    def test_printed_contents_and_short_epilogue(self):
        path = self.root / "book.txt"
        headings = ["Глава 1", "Глава 2", "Эпилог"]
        path.write_text("\n\n".join(["Оглавление", *headings, "Слово редактора. " * 12,
                                    headings[0], "Первый текст. " * 15,
                                    headings[1], "Второй текст. " * 15, headings[2], "Конец."]))
        book = convert_epub(path, self.out)
        self.assertEqual([x.title for x in book.outline][1:], headings)
        self.assertIn("Слово редактора", book.chapters[0].text)
        self.assertIn("Конец.", book.chapters[book.outline[-1].chapter].text)

    def test_short_final_section_without_list(self):
        path = self.root / "book.txt"
        path.write_text("Chapter 1\n\n" + "A long sentence. " * 10 + "\n\nEpilogue\n\nDone.")
        book = convert_epub(path, self.out)
        self.assertEqual([x.title for x in book.outline], ["Chapter 1", "Epilogue"])

    def test_reference_crossing_preview_page(self):
        path = self.root / "note.fb2"
        path.write_text(
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" '
            'xmlns:l="http://www.w3.org/1999/xlink"><body><section><p>'
            + "A" * 2999 + '<a l:href="#n1" type="note">[1]</a>' + "b" * 88 +
            '</p></section></body><body name="notes"><section id="n1">'
            '<p>Footnote body.</p></section></body></FictionBook>'
        )
        session = PreviewSession()
        self.addCleanup(session.close)
        for cache in (None, session):
            result = preview_sample(ConversionSource(path), ConversionOptions(), 1,
                                    OperationToken(), "en", session=cache)
            notes = [(c["text"][a:b], t) for c in result["chapters"] for a, b, t in c["notes"]]
            self.assertEqual(notes, [("[1]", "Footnote body.")])

    def interrupted(self, stage):
        src = self.root / "story.txt"
        src.write_text("Book text.")
        lib = Library(self.root / "lib")
        with (
            patch("malferma_libro.converter_batch." + stage, side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            convert_into_library(lib, [ConversionSource(src)], folder=self.root)
        self.assertEqual(len(list(self.root.glob("*.epub"))), 1)
        return lib

    def test_crash_after_publication(self):
        self.assertIsNone(load_saved_queue(self.interrupted("QueueJournal.exported")))

    def test_crash_before_queue_cleanup(self):
        self.assertIsNone(load_saved_queue(self.interrupted("clear_saved_queue")))

    def test_replaced_export_must_not_consume_job(self):
        lib = self.interrupted("QueueJournal.exported")
        next(self.root.glob("*.epub")).write_text("different")
        self.assertEqual(len(load_saved_queue(lib).sources), 1)

    def test_flow_signature_at_chunk_and_page_boundaries(self):
        def signature(*pages):
            return flow_signature([Chapter("", page) for page in pages], None)

        prefix = "A" * 65535
        self.assertEqual(signature(prefix + "-\nb"), signature(prefix, "b"))
        self.assertNotEqual(signature(prefix + "-", "42"), signature(prefix + "42"))

    def test_signs_survive_both_text_checks(self):
        for before, after in [("X = -42", "X = 42"), ("3-2", "32"), ('"слово"', "слово"),
                              ("-0.1", "0.1"), ("-12 °C", "12 °C")]:
            self.assertFalse(retained(before, after))
            self.assertNotEqual(flow_signature([Chapter("", before)], None),
                                flow_signature([Chapter("", after)], None))

    def test_restart_keeps_failed_and_pending_books_after_name_collision(self):
        library = Library(self.root / "library")
        first, second, third = [self.root / f"{n}.txt" for n in range(3)]
        second.write_text("Second story.")
        third.write_text("Third story.")
        original = self.root / "Same.epub"
        original.write_bytes(b"existing")
        queue = [ConversionSource(p, title="Same") for p in (first, second, third)]
        with (
            patch("malferma_libro.converter_batch.QueueJournal.exported", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            convert_into_library(library, queue, folder=self.root)
        self.assertEqual(original.read_bytes(), b"existing")
        self.assertTrue((self.root / "Same (2).epub").is_file())
        saved = load_saved_queue(library)
        self.assertEqual([s.path for s in saved.sources], [first, third])

    def test_outer_superscript_and_paragraph_destination(self):
        path = self.root / "source.html"
        path.write_text(
            '<html><body><h1>Chapter 1</h1><p>Text<sup><a id="ref" href="#n">[1]</a></sup>.</p>'
            '<h1>Appendix</h1><p id="n"><a href="#ref">[1]</a> Explanation.</p></body></html>'
        )
        convert_epub(path, self.out)
        book = load_book(self.out)
        self.assertEqual([n.text for c in book.chapters for n in c.footnotes], ["Explanation."])
        with ZipFile(self.out) as archive:
            body = b"".join(archive.read(k) for k in archive.namelist() if "chapter-" in k)
        self.assertEqual(body.count(b'epub:type="noteref"'), 1)
        self.assertEqual(body.count(b'epub:type="backlink"'), 1)

    def test_short_prologue_after_contents(self):
        path = self.root / "prologue.txt"
        headings = ["Пролог", "Глава 1", "Эпилог"]
        path.write_text("\n\n".join(["Оглавление", *headings, "Пролог", "Смеркалось.",
                                    "Глава 1", "Наступила ночь. " * 12, "Эпилог", "Рассвет."]))
        book = convert_epub(path, self.out)
        self.assertEqual([x.title for x in book.outline][1:], headings)
        self.assertIn("Смеркалось.", book.chapters[book.outline[1].chapter].text)

    def test_preview_target_inside_note(self):
        from types import SimpleNamespace

        from malferma_libro.books import Footnote
        from malferma_libro.converter_preview_index import indexed_pages

        chapter = Chapter("", "Text [12] here.", footnotes=[Footnote(5, 9, "Explanation.")])
        book = SimpleNamespace(chapters=[chapter])
        spans, *_ = indexed_pages(book, False, 1, 1, (0, 7), OperationToken(), include_index=False)
        self.assertEqual(spans[0][1], 5)

    def test_restart_before_publication(self):
        from malferma_libro.converter_resume import QueueJournal

        original = QueueJournal.before_export

        def interrupt(*args):
            original(*args)
            raise SystemExit

        source = self.root / "source.txt"
        source.write_text("Unfinished export.")
        lib = Library(self.root / "lib")
        with (
            patch.object(QueueJournal, "before_export", interrupt),
            self.assertRaises(SystemExit),
        ):
            convert_into_library(lib, [ConversionSource(source)], folder=self.root)
        self.assertFalse(list(self.root.glob("*.epub")))
        self.assertEqual([s.path for s in load_saved_queue(lib).sources], [source])

    def test_numeric_changes_cannot_hide_behind_added_characters(self):
        for before, after in (("x = -42", "x = -142"), ("Цена 12", "Цена 120"),
                              ("3–5", "3–50"), ("1.25", "1.205")):
            self.assertFalse(retained(before, after))
        self.assertTrue(retained("Цена 12", "[3] Цена 12 ↩2"))

    def test_numeric_damage_surfaces_in_final_report(self):
        from malferma_libro import epub_converter as converter

        path = self.root / "numbers.txt"
        path.write_text("Temperature: -42 °C.")
        original = converter._Writer.chapter

        def damaged(*args, **kwargs):
            return original(*args, **kwargs).replace("-42", "-142")

        with patch.object(converter._Writer, "chapter", damaged):
            opened = convert_epub(path, self.out)
        self.assertIn("-142", opened.chapters[0].text)
        self.assertEqual(opened.conversion_report["text_sections"], 1)
        self.assertEqual(len(opened.conversion_warnings), 1)
        self.assertIn("1", opened.conversion_warnings[0])
