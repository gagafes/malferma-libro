"""Regression cases for selective second-pass OCR on PDF and DjVu pages."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.tasks import TaskCancelled
from test_converter_quality import make_pdf, line

DAMAGED = "?????? ?????? ?????? ?????? ?????? ?????? ??????"
CLEAN = "Readers came to find a book about the sea."
OCR = "malferma_libro.epub_converter._ocr"


class SelectiveOCRTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "sample.pdf"
        self.output = self.root / "book.epub"

    def convert(self, **options):
        options.setdefault("ocr_language", "eng")
        return convert_epub(self.source, self.output, ConversionOptions(**options))

    @staticmethod
    def text(book):
        return "\n".join(chapter.text for chapter in book.chapters)

    def test_only_damaged_and_blank_pages_are_recognized(self):
        make_pdf(
            self.source,
            [
                line(55, 650, "Chapter 1"),
                line(55, 650, DAMAGED, bold=True),
                "",
                line(55, 650, "Concluding remarks."),
            ],
        )
        with patch(OCR, side_effect=[CLEAN, "A new page."]) as ocr:
            book = self.convert()
        self.assertEqual(ocr.call_count, 2)
        text = self.text(book)
        self.assertIn("Chapter 1", text)
        self.assertIn("Concluding remarks.", text)
        self.assertIn(CLEAN, text)
        self.assertNotIn("????", text)
        self.assertIn("A new page.", text)
        self.assertEqual(book.conversion_warnings, [])
        with ZipFile(self.output) as epub:
            chapters = b"".join(
                epub.read(name) for name in epub.namelist() if "chapter-" in name
            )
            self.assertNotIn(b"<strong>", chapters)
            self.assertEqual(chapters.count(b'epub:type="pagebreak"'), 4)

    def test_failed_retry_keeps_text_and_reports_original_page(self):
        make_pdf(
            self.source, [line(55, 650, "Skip"), line(55, 650, DAMAGED, bold=True)]
        )
        with patch(OCR, return_value="") as ocr:
            book = self.convert(first_page=2, document_mode="text")
        ocr.assert_called_once()
        self.assertIn(DAMAGED, self.text(book))
        self.assertIn("2", book.conversion_warnings[0])
        with ZipFile(self.output) as epub:
            self.assertIn(b"<strong>", epub.read("EPUB/chapter-00001.xhtml"))

    def test_retry_without_reflow_and_with_multiple_languages(self):
        make_pdf(self.source, [line(55, 650, DAMAGED)])
        with patch(OCR, return_value="Первая строка\nSecond line") as ocr:
            text = self.text(self.convert(reflow=False, ocr_language="rus+eng"))
        self.assertEqual(ocr.call_args.args[1], "rus+eng")
        self.assertIn("Первая строка\nSecond line", text)

    def test_ocr_off(self):
        make_pdf(self.source, [line(55, 650, DAMAGED)])
        with patch(OCR) as ocr:
            self.assertIn(DAMAGED, self.text(self.convert(ocr_language="")))
        ocr.assert_not_called()

    def test_image_mode(self):
        make_pdf(self.source, [line(55, 650, DAMAGED)])
        with patch(OCR) as ocr:
            book = self.convert(document_mode="images")
        ocr.assert_not_called()
        self.assertEqual(len(book.chapters[0].images), 1)

    def test_ocr_failure_does_not_destroy_existing_text(self):
        make_pdf(self.source, [line(55, 650, DAMAGED)])
        with patch(OCR, side_effect=subprocess.TimeoutExpired("tesseract", 90)):
            book = self.convert()
        self.assertIn(DAMAGED, self.text(book))
        self.assertTrue(book.conversion_warnings)

    def test_retry_can_be_cancelled(self):
        make_pdf(self.source, [line(55, 650, DAMAGED)])
        with patch(OCR, side_effect=TaskCancelled()), self.assertRaises(TaskCancelled):
            self.convert()
        self.assertFalse(self.output.exists())

    def test_empty_page_still_requires_reliable_ocr_in_text_mode(self):
        make_pdf(self.source, [""])
        with patch(OCR, return_value=""), self.assertRaises(ConversionError):
            self.convert(document_mode="text")

    def test_keep_separate_illustration_not_full_scan(self):
        make_pdf(
            self.source,
            [
                "q 600 0 0 800 0 0 cm /Im1 Do Q\n"
                + "q 160 0 0 120 55 440 cm /Im1 Do Q\n"
                + line(55, 650, DAMAGED)
            ],
            with_image=True,
        )
        with patch(OCR, return_value=CLEAN):
            book = self.convert()
        self.assertIn(CLEAN, self.text(book))
        self.assertEqual(sum(len(ch.images) for ch in book.chapters), 1)

    @unittest.skipUnless(
        all(shutil.which(x) for x in ("c44", "djvused", "djvutxt", "ddjvu")),
        "DjVuLibre tools required",
    )
    def test_djvu_corrupt_hidden_text(self):
        self.source = self.root / "book.djvu"
        (self.root / "scan.ppm").write_bytes(
            b"P6\n300 400\n255\n" + b"\xff" * 300 * 400 * 3
        )
        (self.root / "layer.txt").write_text(
            f'(page 0 0 300 400 (line 10 200 290 240 "{DAMAGED}"))\n'
        )
        subprocess.run(["c44", "scan.ppm", "book.djvu"], cwd=self.root, check=True)
        subprocess.run(
            ["djvused", "-s", "-e", "select 1; set-txt layer.txt", "book.djvu"],
            cwd=self.root,
            check=True,
        )
        with patch(OCR, return_value=CLEAN) as ocr:
            book = self.convert()
        ocr.assert_called_once()
        self.assertIn(CLEAN, self.text(book))
        self.assertNotIn("????", self.text(book))

    def test_defects_and_healthy_multilingual_text(self):
        from malferma_libro.converter_ocr import retry_minimum

        for text in (
            "�" * 10,
            "\ue100" * 30,
            "(cid:42)" * 5,
            "РџСЂРёРІРµС‚",
            "ÐŸÑ€Ð¸Ð²ÐµÑ‚",
            "??? ??????",
        ):
            with self.subTest(text=text):
                self.assertGreater(retry_minimum(text), 0)
        for text in (
            "ГЛАВА IV",
            "Съ вѣрою и надеждой. Œuvre — № 2.",
            "Українська мова, Deutsch, 中文、日本語。",
            "123",
            "١٢ الأبواب",
            "∑ x² + y² = 1",
            "П р о л о г",
            "Кто???",
            "• \ue003 2026",
            "normal prose " * 50 + "????",
        ):
            with self.subTest(text=text):
                self.assertEqual(retry_minimum(text), 0)

    def test_incomplete_or_corrupt_replacement_is_rejected(self):
        make_pdf(
            self.source,
            [line(55, 650, "This passage should survive.") + line(55, 580, DAMAGED)],
        )
        for candidate in ("12", "Only title", "Replacement " + "�" * 30, "А" * 80):
            with self.subTest(candidate=candidate), patch(OCR, return_value=candidate):
                book = self.convert()
                self.assertIn("This passage should survive.", self.text(book))
                self.assertTrue(book.conversion_warnings)
                self.output.unlink()

    def test_partial_text_survives_wrong_ocr_language(self):
        make_pdf(
            self.source,
            [line(55, 650, "This passage should survive.") + line(55, 580, DAMAGED)],
        )
        with patch(OCR, return_value="Другая строка не соответствует тексту книги."):
            book = self.convert()
        self.assertIn("This passage should survive.", self.text(book))
        self.assertTrue(book.conversion_warnings)
        self.output.unlink()
        with patch(OCR, return_value="This passage should survive. A second sentence."):
            corrected = self.convert()
        self.assertIn("A second sentence.", self.text(corrected))
        self.assertFalse(corrected.conversion_warnings)

    def test_incoming_link_points_to_corrected_page(self):
        make_pdf(
            self.source,
            [line(55, 660, "See next page."), line(55, 700, DAMAGED)],
            with_link=True,
        )
        with patch(OCR, return_value=CLEAN):
            book = self.convert()
        link = book.chapters[0].links[0]
        self.assertTrue(
            book.chapters[link.chapter].text[link.offset :].startswith(CLEAN)
        )
