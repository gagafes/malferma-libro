"""Conservative scan cleanup and preservation of EPUB navigation."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from malferma_libro.books import load_book
from malferma_libro.converter_reflow import Line, Page, clean_plain_scan, remove_running_margins
from malferma_libro.epub_converter import ConversionOptions, _ocr_text_from_tsv, convert_epub
from test_converter_quality import line, make_pdf


def page(header, footer):
    return Page(700, 1000, [[Line(text, 60, y, 300, y + 20)]
                             for y, text in [(22, header), (330, "Main text"), (960, footer)]])


class ScanCleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_alternating_headers_and_combined_folios(self):
        pages = [page(("Author", "Book title")[i % 2], f"Edition — {34 + i}") for i in range(6)]
        remove_running_margins(pages)
        for p in pages:
            self.assertEqual([l.text for l in p.lines()], ["Main text"])

    def test_preserve_dates_stars_notes_and_chapter_titles(self):
        for header, footer in (("Часть первая", "***"), ("Примечания", "[1] Примечание"),
                               ("Глава IV", "† Сноска"), ("Введение", "— Продолжение")):
            pages = [page(header, footer) for _ in range(4)]
            remove_running_margins(pages)
            self.assertTrue(all(len(p.lines()) == 3 for p in pages))
        pages = [page(str(1986 + i), str(30 + 3*i)) for i in range(4)]
        remove_running_margins(pages)
        self.assertTrue(all(len(p.lines()) == 3 for p in pages))

    def test_unconfirmed_numbers_and_noise_only_pages(self):
        pages = [page("Heading", str(i)) for i in range(2)]
        remove_running_margins(pages)
        self.assertTrue(all(len(p.lines()) == 3 for p in pages))
        self.assertEqual(clean_plain_scan("|||"), "|||")
        self.assertEqual(clean_plain_scan("Текст\n� �\n¦¦¦\n***\nА|Б\nсло�во"), "Текст\n***\nА|Б\nсло�во")

    def test_one_uncertain_folio_requires_matching_geometry_and_sequence(self):
        from malferma_libro.converter_reflow import MarginLine, _folio_evidence

        bounds = (.48, .95, .53, .97)
        def evidence(first="а", score=34, box=bounds, last="37"):
            line = MarginLine(first, score, box)
            edges = {0: {"bottom": line}, 1: {"bottom": MarginLine("36", 96, bounds)},
                     2: {"bottom": MarginLine(last, 98, bounds)}}
            return _folio_evidence(edges, 0, line)

        self.assertEqual(evidence(), "35")
        self.assertEqual(evidence(score=93), "а")
        self.assertEqual(evidence(box=(.22, .95, .27, .97)), "а")
        self.assertEqual(evidence(last="39"), "а")
        self.assertEqual(evidence(first="†"), "†")
        self.assertEqual(evidence(first="III"), "III")

    def test_pdf_removes_only_confirmed_margins(self):
        path = self.root / "sample.pdf"
        make_pdf(path, [line(40, 770, f"Page {13+i}") + line(40, 600, f"Line {i}.")
                        + line(40, 450, "***") + line(40, 410, "|||") + line(40, 30, "BOOK TITLE")
                        for i in range(3)])
        for clean in (True, False):
            out = self.root / f"{clean}.epub"
            convert_epub(path, out, ConversionOptions(remove_margins=clean))
            text = " ".join(ch.text for ch in load_book(out).chapters)
            self.assertEqual("Page 13" in text, not clean)
            self.assertEqual("BOOK TITLE" in text, not clean)
            self.assertEqual(text.count("***"), 3)
            self.assertNotIn("|||", text)
            for i in range(3):
                self.assertIn(f"Line {i}.", text)

    def test_ocr_preserves_references_and_page_map(self):
        path = self.root / "scan.pdf"
        make_pdf(path, ["", "", ""])
        def recognize(*args, **kwargs):
            i = next(numbers)
            rows = ["1\t1\t0\t0\t0\t0\t0\t0\t800\t1000\t-1\t"]
            for n, (y, height, text) in enumerate([(12, 16, "МОЯ КНИГА"), (160, 30, f"Сло\ufeffво {i}[1]."),
                                                   (550, 20, "|||"), (810, 16, f"[1] Примечание {i}."),
                                                   (950, 17, f"Стр. {i+15}")], 1):
                rows.append(f"5\t1\t1\t{n}\t1\t1\t60\t{y}\t230\t{height}\t95\t{text}")
            return _ocr_text_from_tsv("\n".join(rows), **kwargs)[0]

        for clean in (True, False):
            numbers = iter(range(3))
            out = self.root / f"{clean}.epub"
            with patch("malferma_libro.epub_converter._ocr", side_effect=recognize):
                convert_epub(path, out, ConversionOptions(ocr_language="rus", remove_margins=clean))
            book = load_book(out)
            text = " ".join(ch.text for ch in book.chapters)
            self.assertEqual("МОЯ КНИГА" in text, not clean)
            self.assertEqual("Стр. 15" in text, not clean)
            self.assertNotIn("|||", text)
            self.assertEqual(text.count("Слово"), 3)
            self.assertEqual([(c.text[n.start:n.end], n.text) for c in book.chapters for n in c.footnotes],
                             [("[1]", f"Примечание {i}.") for i in range(3)])
            with ZipFile(out) as z:
                self.assertEqual(z.read("EPUB/notes.xhtml").count(b'epub:type="backlink"'), 3)
                for i in range(1, 4):
                    self.assertIn(f"#page-{i}".encode(), z.read("EPUB/nav.xhtml"))

    @unittest.skipUnless(all(shutil.which(x) for x in ("c44", "djvused", "djvutxt", "ddjvu", "djvm")),
                         "DjVuLibre required")
    def test_djvu_single_column(self):
        def run(*cmd):
            subprocess.run(cmd, check=True, timeout=15, cwd=self.root)
        (self.root / "scan.ppm").write_bytes(b"P6\n300 400\n255\n" + b"\xff"*300*400*3)
        pages = []
        for i in range(3):
            pages.append(f"{i}.djvu")
            run("c44", "scan.ppm", pages[-1])
            (self.root / "layer.txt").write_text(
                f'(page 0 0 300 400 (line 10 380 280 395 "Название книги") '
                f'(line 10 200 280 220 "Текст страницы {i}.") (line 10 100 280 115 "|||") '
                f'(line 10 5 280 20 "{25+i}"))')
            run("djvused", "-s", "-e", "select 1; set-txt layer.txt", pages[-1])
        run("djvm", "-c", "book.djvu", *pages)
        book = convert_epub(self.root / "book.djvu", self.root / "book.epub")
        self.assertEqual([c.text.strip() for c in book.chapters], [f"Текст страницы {i}." for i in range(3)])
