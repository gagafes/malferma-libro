"""Reading order and sidebar placement in reflowable EPUB."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.converter_layout import _djvu_page
from malferma_libro.converter_reflow import Line, Page, paragraphs
from malferma_libro.epub_converter import _ocr_text_from_tsv, convert_epub
from test_converter_quality import line, make_pdf


def row(text, x, y, width=145, height=12):
    return Line(text, x, y, x + width, y + height)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "book.epub"

    def test_three_columns_restart_at_spanning_title(self):
        lines = []
        for i in range(4):
            if i == 2:
                lines.append(row("Chapter II", 90, 150, 440, 20))
            for j, x in enumerate([20, 220, 420]):
                lines.append(row("ABC"[j] + str(i), x, 65 + i * 36 + (60 if i >= 2 else 0)))
        result = paragraphs(Page(600, 800, [lines]))
        self.assertEqual(" ".join(b.text for b in result).split(),
                         "A0 A1 B0 B1 C0 C1 Chapter II A2 A3 B2 B3 C2 C3".split())

    def test_bottom_note_stays_below_both_columns(self):
        lines = [row(label, x, y) for y in (70, 100)
                 for label, x in [("Left", 40), ("Right", 320)]]
        lines.append(row("[1] Printed note.", 40, 710, 160, 8))
        result = paragraphs(Page(600, 800, [[l] for l in lines]))
        self.assertEqual(" ".join(b.text for b in result), "Left Left Right Right [1] Printed note.")
        self.assertFalse(any(b.sidebar for b in result))

    def test_numeric_rows_do_not_create_columns(self):
        lines = [row(label, x, y) for y in (70, 100, 130)
                 for label, x in [("Price", 40), (str(y), 320)]]
        result = paragraphs(Page(600, 800, [[l] for l in lines]))
        self.assertEqual([b.text for b in result], ["Price\t70\nPrice\t100\nPrice\t130"])

    def test_right_to_left_and_ambiguous_pairs(self):
        lines = [row(label, x, y) for y in (70, 100)
                 for label, x in [("يسار", 40), ("يمين", 320)]]
        for n, expected in [(2, "يسار يمين"), (4, "يمين يمين يسار يسار")]:
            result = paragraphs(Page(600, 800, [[l] for l in lines[:n]]))
            self.assertEqual(" ".join(b.text for b in result), expected)

    def test_ocr_merged_words_and_disabled_reflow(self):
        rows = [f"5\t1\t1\t1\t{i}\t{j}\t{x}\t{i * 30}\t100\t12\t94\t{name}{i}"
                for i in (1, 2, 3) for j, x, name in [(1, 40, "Left"), (2, 330, "Right")]]
        text, confidence = _ocr_text_from_tsv("\n".join(rows))
        self.assertEqual(text.split(), "Left1 Left2 Left3 Right1 Right2 Right3".split())
        self.assertEqual(confidence, 94)
        plain, _ = _ocr_text_from_tsv("\n".join(rows), reflow=False)
        self.assertEqual(plain.split(), "Left1 Right1 Left2 Right2 Left3 Right3".split())
        bad, _ = _ocr_text_from_tsv("\n".join(rows).replace("330", "-1"))
        self.assertEqual(bad, plain)

    def test_ocr_sidebar_survives_reflow_and_reopening(self):
        from unittest.mock import patch
        from malferma_libro.books import load_book
        from malferma_libro.epub_converter import ConversionOptions

        source = self.root / "ocr.pdf"
        make_pdf(source, [""])
        rows = [
            (1, 1, 30, 50, 390, 20, "The mountain road climbed"),
            (2, 1, 480, 50, 90, 14, "Margin note."),
            (1, 2, 30, 76, 380, 20, "through the woods."),
            (3, 1, 30, 130, 390, 20, "Second paragraph."),
        ]
        # Tesseract groups the two main lines in one paragraph.
        raw = "\n".join(f"5\t1\t1\t{para}\t{n}\t1\t{x}\t{y}\t{w}\t{h}\t95\t{text}"
                        for para, n, x, y, w, h, text in sorted(rows))

        def recognize(*args, **kwargs):
            return _ocr_text_from_tsv(raw, **kwargs)[0]

        with patch("malferma_libro.epub_converter._ocr", side_effect=recognize):
            convert_epub(source, self.output, ConversionOptions(ocr_language="eng"))
        chapter = load_book(self.output).chapters[0]
        self.assertIn("climbed through the woods.", chapter.text)
        self.assertEqual([chapter.text[a:b].strip() for a, b, kind in chapter.literary_blocks
                          if kind == "sidebar"], ["Margin note."])
        self.assertLess(chapter.text.index("Margin note."), chapter.text.index("Second paragraph."))

    def test_sidebar_is_attached_after_whole_paragraph_in_epub(self):
        source = self.root / "sidebar.pdf"
        stream = line(40, 710, "This is a fairly long body paragraph. The story is just beginning.")
        stream += line(40, 695, "These are the second and third sentences in the body paragraph.")
        stream += line(450, 704, "A side note.", 9) + line(450, 692, "More details.", 9)
        stream += line(40, 630, "Another paragraph belongs to the main text of the book.")
        make_pdf(source, [line(40, 700, "Opening page."), stream])
        book = convert_epub(source, self.output)
        text = " ".join(ch.text for ch in book.chapters)
        self.assertLess(text.index("These are"), text.index("A side note."))
        self.assertLess(text.index("More details."), text.index("Another paragraph"))
        self.assertEqual(text.count("A side note."), 1)
        self.assertEqual([ch.text[a:b].strip() for ch in book.chapters
                          for a, b, kind in ch.literary_blocks if kind == "sidebar"],
                         ["A side note. More details."])
        with ZipFile(self.output) as z:
            notes = [a for name in z.namelist() if name.startswith("EPUB/chapter-")
                     for a in ET.fromstring(z.read(name)).iterfind(".//{*}aside")]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].get("{http://www.idpf.org/2007/ops}type"), "sidebar")
        self.assertIn("More details.", "".join(notes[0].itertext()))

    def test_djvu_invalid_geometry_does_not_return_partial_layout(self):
        bad = [b"page", b"0", b"0", b"600", b"800",
               [b"line", b"10", b"10", b"30", b"20", b'"Good"'],
               [b"line", b"10", b"20", b"5", b"30", b'"Bad"']]
        with self.assertRaises(ValueError):
            _djvu_page(bad)

    @unittest.skipUnless(all(shutil.which(x) for x in ("c44", "djvused", "djvutxt", "ddjvu")),
                         "DjVuLibre tools required")
    def test_interleaved_djvu_layer(self):
        source = self.root / "book.djvu"
        (self.root / "scan.ppm").write_bytes(b"P6\n600 800\n255\n" + b"\xff" * 600 * 800 * 3)
        layer = " ".join(f'(line {x} {y} {x + 210} {y + 17} "{word}{i}")'
                         for i, y in enumerate((680, 650, 620))
                         for x, word in [(40, "Лево"), (330, "Право")])
        (self.root / "layer.txt").write_text(f"(page 0 0 600 800 {layer})")
        for cmd in (["c44", "scan.ppm", source.name],
                    ["djvused", "-s", "-e", "select 1; set-txt layer.txt", source.name]):
            subprocess.run(cmd, cwd=self.root, timeout=15, check=True)
        book = convert_epub(source, self.output)
        self.assertEqual(book.chapters[0].text.split(), "Лево0 Лево1 Лево2 Право0 Право1 Право2".split())
