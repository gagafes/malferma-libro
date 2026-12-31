"""Cross-check actual EPUB metrics, worker results and review thresholds."""
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_captions import numbered_caption
from malferma_libro.converter_hyphens import word_break
from malferma_libro.converter_preview import preview_sample
from malferma_libro.converter_report import page_ranges, report_text
from malferma_libro.epub_converter import ConversionOptions, convert_epub
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken
from test_converter_multipage import page
from test_converter_quality import make_pdf


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "result.epub"

    def test_toc_repeated_references_and_real_internal_links(self):
        p = self.root / "book.txt"
        p.write_text("Часть первая\n\nГлава первая\n\n" + "Текст[1]. " * 12
                     + "\n\nГлава вторая\n\n" + "Текст. " * 15 + "\n\nСноски\n\n1. Пример.")
        book = convert_epub(p, self.out)
        self.assertEqual([x.level for x in book.outline], [0, 1, 1])
        q = book.conversion_report
        self.assertEqual(q["source"], dict(toc=3, images=0, notes=12))
        self.assertEqual(q["notes"], 12)
        with ZipFile(self.out) as z:
            links = sum(1 for path in z.namelist() if path.endswith(".xhtml")
                        for n in ET.fromstring(z.read(path)).iter() if n.tag.endswith("}a") and n.get("href"))
        self.assertEqual(q["links"], links)
        self.assertIn("12/12", report_text(q))

    def test_worker_missing_image_and_duplicate(self):
        p = self.root / "missing.fb2"
        p.write_text('<FictionBook xmlns:l="http://www.w3.org/1999/xlink"><body><section>'
                     '<p>Text.</p><image l:href="#missing.png"/></section></body></FictionBook>')
        result = convert_into_library(Library(self.root / "lib"), [ConversionSource(p)] * 2)
        self.assertEqual(len(result.reports), 2)
        self.assertEqual(result.duplicates, 1)
        for key, name, data in result.reports:
            self.assertEqual(key, result.imported[0]["id"])
            self.assertEqual(name, p.name)
            self.assertIn("0/1", report_text(data))

    def test_unresolved_source_and_external_link(self):
        p = self.root / "book.html"
        p.write_text('<p><a href="#missing" role="doc-noteref">1</a> <a href="https://example.org">Web</a></p>')
        b = convert_epub(p, self.out)
        self.assertTrue(b.conversion_warnings)
        self.assertEqual(b.conversion_report["source"]["notes"], 1)
        self.assertEqual(b.conversion_report["notes"], 0)
        self.assertIn("1/—", report_text(b.conversion_report))

    def test_review_uses_original_page_numbers_without_ocr(self):
        p = self.root / "book.pdf"
        make_pdf(p, [page("Hello.", "Word."), page("(gid:1)(gid:2)(gid:3)", "Word.")])
        b = convert_epub(p, self.out, ConversionOptions(first_page=2))
        self.assertEqual(b.conversion_report["review"], [2])
        self.assertEqual(page_ranges([4, 2, 1, 8, 3, 10, 10]), "1–4, 8, 10")
        self.assertFalse(report_text({"source": {}, "links": -1}))

    def test_extended_previews(self):
        for suffix, text in [("html", "<h1>Title</h1><p>Hello</p>"), ("md", "# Title\n\nHello"),
                             ("rtf", r"{\rtf1\ansi Hello.}"),
                             ("fb2", "<FictionBook><body><section><p>Hello</p></section></body></FictionBook>")]:
            p = self.root / ("test." + suffix)
            p.write_text(text)
            r = preview_sample(ConversionSource(p), ConversionOptions(), 1, OperationToken(), "en")
            self.assertIn("Hello", r["original"][0]["text"])
            self.assertIn("Hello", r["chapters"][0]["text"])

    def test_caption_and_word_break_evidence(self):
        self.assertTrue(numbered_caption("Рис. 1 Город"))
        self.assertFalse(numbered_caption("Рис. 1 показывает город."))
        self.assertEqual(word_break("произведе-", "ние"), 1)
        self.assertEqual(word_break("северо-", "запад"), 0)
        self.assertEqual(word_break("расстоя-", "ние", {"расстоя-ние"}), 0)
