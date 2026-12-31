"""Structure and glyph preservation in scientific books."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.books import Chapter, load_book
from malferma_libro.converter_reflow import combine_pages
from malferma_libro.converter_science import formula
from malferma_libro.epub_converter import _ocr_text_from_tsv, _reflow, convert_epub
from test_converter_quality import line, make_pdf


class ScienceTests(unittest.TestCase):
    def test_pdf_table_and_formula_round_trip(self):
        rows = [["Name", "Year", "Count"], ["Alpha", "1910", "21"], ["Beta", "1920", "23"]]
        with TemporaryDirectory() as root:
            src = Path(root) / "sample.pdf"
            out = src.with_suffix(".epub")
            grid = "".join(line(45 + 160*j, 670 - 25*i, text, 12, i == 0)
                           for i, row in enumerate(rows) for j, text in enumerate(row))
            make_pdf(src, [line(40, 740, "Before the table") + grid + line(40, 480, "E = mc^2")
                           + line(40, 411, "after the equation.")])
            convert_epub(src, out)
            with ZipFile(out) as z:
                tree = ET.fromstring(z.read(next(n for n in z.namelist() if "chapter-" in n)))
            cells = [["".join(c.itertext()) for c in r.findall("{*}td")] for r in tree.findall(".//{*}tr")]
            self.assertEqual(cells, rows)
            self.assertEqual(tree.find(".//{*}td/{*}strong").text, "Name")
            self.assertEqual(tree.find(".//*[@role='math']").text, "E = mc^2")
            text = load_book(out).chapters[0].text
            self.assertIn("Beta | 1920 | 23", text)
            self.assertIn("E = mc^2", text)

    def test_formula_boundaries(self):
        for value in ("E = mc²", "a² + b² = c²", "x ≤ 7", "∑ xᵢ", "sin(x) = 0"):
            self.assertTrue(formula(value), value)
            self.assertEqual(_reflow(f"первая строка\n{value}\nпродолжение"),
                             f"первая строка\n\n{value}\n\nпродолжение")
        for value in ("Глава 2", "1914-1918", "name=value", "https://a.org/?x=1", "C++", "x ="):
            self.assertFalse(formula(value), value)

    def test_page_boundary(self):
        for block in ("x = 2", "A\tB\n1\t2\n3\t4"):
            pages = [Chapter("1", "текст в"), Chapter("2", block), Chapter("3", "новый текст")]
            chapters, _ = combine_pages(pages, [], None)
            self.assertEqual(chapters[0].text, f"текст в\n\n{block}\n\nновый текст")

    def test_ocr_requires_support(self):
        words = [("собор", 98), ("соб0р,", 61), ("собoр", 95), ("Соб0р", 54), ("1930", 40),
                 ("сл0во", 45), ("x03", 62), ("образ", 97), ("обра3", 40)]
        raw = "\n".join(f"5\t1\t1\t1\t1\t{i}\t{i*50}\t30\t40\t20\t{score}\t{word}"
                        for i, (word, score) in enumerate(words))
        self.assertEqual(_ocr_text_from_tsv(raw)[0], "собор собор, собoр Соб0р 1930 сл0во x03 образ образ")
        self.assertEqual(_ocr_text_from_tsv(raw, reflow=False)[0], " ".join(w for w, _ in words))

    def test_ocr_grid(self):
        rows = [["Год", "Итог"], ["1900", "45"], ["1901", "57"]]
        raw = "\n".join(f"5\t1\t1\t1\t{i}\t{j}\t{30+200*j}\t{50+i*30}\t55\t18\t95\t{word}"
                        for i, row in enumerate(rows) for j, word in enumerate(row))
        text = _ocr_text_from_tsv(raw)[0]
        self.assertEqual(_reflow(text), "Год\tИтог\n1900\t45\n1901\t57")

    def test_text_grid_and_ordinary_columns(self):
        from malferma_libro.converter_reflow import Line, Page, paragraphs

        def convert(header):
            data = [header, ("Франция", "Париж"), ("Италия", "Рим")]
            lines = [[Line(word, x, y, x + 80, y + 14)]
                     for y, row in zip((40, 65, 90), data)
                     for x, word in zip((30, 230), row)]
            return [p.text for p in paragraphs(Page(500, 720, lines))]

        self.assertEqual(convert(("Страна", "Столица")),
                         ["Страна\tСтолица\nФранция\tПариж\nИталия\tРим"])
        self.assertFalse(any("\t" in s for s in convert(("Новый", "раздел"))))
