"""Printed word breaks in reopened EPUB files, including offsets and notes."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.epub_converter import ConversionOptions, convert_epub
from test_converter_quality import line, make_pdf
from test_converter_multipage import page


class WordBreakTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "book.epub"

    def txt(self, text, **options):
        source = self.root / "sample.txt"
        source.write_text(text)
        result = convert_epub(source, self.output, ConversionOptions(**options))
        self.assertEqual(source.read_text(), text)
        return result.chapters[0].text

    def pdf(self, *pages, **options):
        source = self.root / "sample.pdf"
        make_pdf(source, pages, with_link=options.pop("with_link", False))
        return convert_epub(source, self.output, ConversionOptions(**options))

    def chapter(self):
        with ZipFile(self.output) as epub:
            return ET.fromstring(epub.read("EPUB/chapter-00001.xhtml"))

    def test_txt_book_evidence_and_explicit_breaks(self):
        result = self.txt(
            "Произве-\nдение сохранилось. Необыкно\u00ad\nвенный случай.\n\n"
            "Это произведение напечатано по-\nрусски в Санкт-\nПетербурге.\n\n"
            "Старинное описаніе. Въ описа\u00ad\nніи безъ исправленій."
        )
        self.assertIn("Произведение сохранилось. Необыкновенный случай.", result)
        self.assertIn("по-русски в Санкт-Петербурге.", result)
        self.assertIn("Въ описаніи безъ исправленій.", result)

    def test_txt_ambiguous_hyphens_and_punctuation(self):
        result = self.txt(
            "Recreation and re-creation. A re-\ncreation.\n\n"
            "A well-\nknown, little‐\nknown and non‑\nbreaking example.\n\n"
            "Глава 1 —\nначало.\n\nСлово-\n\nновый абзац.\n\nА -\nэто тире."
        )
        self.assertIn("A re-creation.", result)
        self.assertIn("well-known, little‐known and non‑breaking", result)
        self.assertIn("Глава 1 —\nначало.", result)
        self.assertIn("Слово-\n\nновый абзац.", result)
        self.assertIn("А -\nэто тире.", result)

    def test_txt_literal_verse_and_lists(self):
        text = "Стихотворение\nНочь за окном-\nидёт дождь\n\n- Один\n- Два\n- Три"
        self.assertEqual(self.txt(text), text)

    def test_disabled_reflow(self):
        text = "The library has a li-\nbrary and an inter\u00ad\nnal index."
        self.assertEqual(self.txt(text, reflow=False), text)

    def test_pdf_repeated_word_and_exact_bold_range(self):
        book = self.pdf(
            line(55, 700, "The library has a second li-", bold=True)
            + line(55, 685, "brary across the road.")
        )
        self.assertIn("second library across", book.chapters[0].text)
        self.assertEqual(
            "".join(self.chapter().find(".//{*}strong").itertext()),
            "The library has a second li",
        )

    def test_pdf_word_across_pages_retains_marker_and_link(self):
        book = self.pdf(
            line(55, 700, "See website")
            + line(55, 660, "Next page")
            + line(55, 590, "This is a docu-", bold=True),
            line(55, 700, "ment. The original document survives."),
            with_link=True,
            include_images=False,
        )
        ch = book.chapters[0]
        self.assertIn("a document. The original", ch.text)
        self.assertTrue(ch.text[ch.links[-1].offset :].startswith("ment."))
        root = self.chapter()
        self.assertEqual(
            "".join(root.find(".//{*}strong").itertext()), "This is a docu"
        )
        self.assertTrue(root.find(".//*[@id='page-2']").tail.startswith("ment."))

    def test_pdf_ambiguous_and_unknown_are_preserved(self):
        book = self.pdf(
            line(55, 700, "We recover and re-cover. A re-")
            + line(55, 685, "cover and a well-")
            + line(55, 670, "known example written in this rather long passage.")
        )
        self.assertIn("A re-cover and a well-known", book.chapters[0].text)

    def test_ocr_and_page_boundary(self):
        with patch(
            "malferma_libro.epub_converter._ocr",
            side_effect=[
                "Здесь описа-\nние старого собора. Его строи-",
                "тельство. Описание и строительство собора по-\nпрежнему важны.",
            ],
        ):
            book = self.pdf("", "", ocr_language="rus")
        self.assertIn(
            "Здесь описание старого собора. Его строительство.", book.chapters[0].text
        )
        self.assertIn("по-прежнему", book.chapters[0].text)

    def test_pdf_multipage_footnote(self):
        book = self.pdf(
            page("The cathedral [1].", "[1] The history of a cathe-", bold=True),
            page("The main chapter continues.", "dral in the city."),
        )
        note = book.chapters[0].footnotes[0]
        self.assertEqual(note.text, "The history of a cathedral in the city.")
        with ZipFile(self.output) as epub:
            notes = ET.fromstring(epub.read("EPUB/notes.xhtml"))
            self.assertEqual(
                "".join(notes.find(".//{*}strong").itertext()), "The history of a cathe"
            )

    def test_suspended_compounds_and_url(self):
        text = self.txt(
            "Kinder-\nund Jugendbücher.\n\nЮго-\nи северо-запад.\n\n"
            "Example. https://example.com/exam-\nple"
        )
        self.assertIn("Kinder-\nund Jugendbücher.", text)
        self.assertIn("Юго-\nи северо-запад.", text)
        self.assertIn("example.com/exam-ple", text)

    def test_chapter_boundary_is_not_a_word_break(self):
        from malferma_libro.books import Chapter, NavigationEntry
        from malferma_libro.converter_reflow import combine_pages

        chapters = [Chapter("1", "The docu-"), Chapter("2", "ment was edited.")]
        out, nav = combine_pages(
            chapters, [NavigationEntry("Second", 1)], None, {"document"}
        )
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0].text, "The docu-")
        self.assertEqual(nav[0].chapter, 1)

    def test_single_page_footnote(self):
        book = self.pdf(
            page("The cathedral [1].", "[1] The history of a cathe-")
            + line(55, 103, "dral in the city.", 9)
        )
        self.assertEqual(
            book.chapters[0].footnotes[0].text,
            "The history of a cathedral in the city.",
        )

    def test_djvu_word_paragraph_and_deferred_note(self):
        from shutil import which
        import subprocess

        if not all(
            which(name) for name in ("c44", "djvm", "djvused", "ddjvu", "djvutxt")
        ):
            self.skipTest("DjVuLibre tools required")

        def run(*args):
            subprocess.run(
                args, cwd=self.root, check=True, timeout=15, capture_output=True
            )

        (self.root / "page.ppm").write_bytes(
            b"P6\n300 400\n255\n" + bytes(300 * 400 * 3)
        )
        for name, value in (
            ("one", "Старинное описа-"),
            ("two", "ние. Описание города. Собор [7] расположен в"),
            ("three", "Париже."),
        ):
            run("c44", "page.ppm", name + ".djvu")
            footer = '(line 10 30 290 50 "[7] Примечание автора.")' if name == "three" else ""
            (self.root / "text.txt").write_text(
                f'(page 0 0 300 400 (line 10 200 290 240 "{value}") {footer})\n'
            )
            run("djvused", "-s", "-e", "select 1; set-txt text.txt", name + ".djvu")
        run("djvm", "-c", "book.djvu", "one.djvu", "two.djvu", "three.djvu")
        book = convert_epub(self.root / "book.djvu", self.output)
        self.assertIn("Старинное описание. Описание города.", book.chapters[0].text)
        self.assertIn("Собор [7] расположен в Париже.", book.chapters[0].text)
        self.assertEqual(book.chapters[0].footnotes[0].text, "Примечание автора.")
        self.assertTrue(
            self.chapter().find(".//*[@id='page-2']").tail.startswith("ние.")
        )

    def test_explicit_heading_and_numbered_compound(self):
        text = self.txt("Начало-\nГЛАВА II\n\nCOVID-\n19 и Санкт-\nПетербург.")
        self.assertIn("Начало-\nГЛАВА II", text)
        self.assertIn("COVID-19 и Санкт-Петербург.", text)

    def test_true_compound_and_independent_words(self):
        text = self.txt(
            "A notebook, a note and a book. A note-\nbook.\n\n"
            "A re‐creation or recreation. A re-\ncreation."
        )
        self.assertIn("A note-book.", text)
        self.assertIn("A re-creation.", text)

    def test_soft_hyphen_after_prior_page_merge(self):
        from malferma_libro.books import BookLink, Chapter
        from malferma_libro.converter_reflow import combine_pages

        parts = [
            Chapter("1", "The first"),
            Chapter(
                "2",
                "part is extra\u00ad",
                links=[BookLink(8, 14, url="https://example.com")],
                conversion_styles=[(8, 14, "strong")],
            ),
            Chapter("3", "ordinary."),
        ]
        chapters, _ = combine_pages(parts, [], None)
        ch = chapters[0]
        self.assertEqual(ch.text, "The first part is extraordinary.")
        self.assertEqual(ch.source_pages, [])
        link = ch.links[0]
        self.assertEqual(ch.text[link.start : link.end], "extra")
        a, b, _ = ch.conversion_styles[0]
        self.assertEqual(ch.text[a:b], "extra")

    def test_prose_continues_across_pages_without_a_hyphen(self):
        from malferma_libro.books import Chapter
        from malferma_libro.converter_reflow import combine_pages

        for left, right in (("Он отправился в", "Париж."), ("Всё началось в", "1917 году."),
                            ("Мы знали,", "Иван вернётся."), ("Он продолжал", "свой путь."),
                            ("Мы говорили о", "«Тайне соборов».")):
            with self.subTest(left=left):
                pages = [Chapter("1", left), Chapter("2", right, source_pages=[(0, 2)])]
                out, _ = combine_pages(pages, [], None, only_broken=True)
                self.assertEqual([ch.text for ch in out], [left + " " + right])
                self.assertEqual(out[0].source_pages, [(len(left) + 1, 2)])

    def test_do_not_join_distinct_blocks(self):
        from malferma_libro.books import Chapter
        from malferma_libro.converter_reflow import combine_pages

        for left, right in (("Конец…", "начало"), ("Он сказал,", "— Ответ."),
                            ("Оглавление", "вступление"), ("Вопрос,", "1. Первый пункт"),
                            ("Конец.", "продолжение")):
            pages = [Chapter("1", left), Chapter("2", right)]
            if left == "Оглавление":
                pages[0].headings = [(0, len(left), 1)]
            out, _ = combine_pages(pages, [], None, only_broken=True)
            self.assertEqual(len(out), 2)
