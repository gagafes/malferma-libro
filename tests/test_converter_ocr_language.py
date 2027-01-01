"""Automatic local OCR selection, model availability and safe fallbacks."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_converter_quality import line, make_pdf

from malferma_libro.converter_batch import ConversionSource
from malferma_libro.converter_ocr_language import AutoLanguage, model_code
from malferma_libro.converter_profiles import Profiles
from malferma_libro.converter_report import report_text
from malferma_libro.converter_resume import QueueJournal, load_saved_queue
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.storage import Library
from malferma_libro.tasks import TaskCancelled

PROBE = "malferma_libro.converter_ocr_language._probe"
OCR = "malferma_libro.epub_converter._ocr"
ENGINE = "malferma_libro.epub_converter.external_engine"
RUSSIAN = "Это первая глава книги о том, как люди читают книги на русском языке."
GERMAN = "Das ist ein deutsches Buch und die Geschichte ist sehr interessant."
OSD = "Script: Cyrillic\nScript confidence: 8.68\n"


class ModelTests(unittest.TestCase):
    def test_metadata_and_locales(self):
        for tag, expected in (("ru-RU", "rus"), ("de", "deu"), ("uk", "ukr"), ("zh-Hant", "chi_tra"),
                              ("zh-CN", "chi_sim"), ("fra", "fra"), ("und", "")):
            self.assertEqual(model_code(tag), expected)
        with patch(PROBE, return_value="eng\nosd\ndeu") as probe:
            auto = AutoLanguage("de-DE")
            auto.observe(RUSSIAN)
            self.assertEqual(auto.choose("engine", "file", None), "deu")
            probe.assert_called_once()

    def test_script_after_blank_cover_and_cache(self):
        with patch(PROBE, side_effect=["osd\nequ\nrus\neng\ndeu\n--untrusted\n",
                                       subprocess.CalledProcessError(1, "osd"), OSD]) as probe:
            auto = AutoLanguage("")
            self.assertEqual(auto.choose("engine", "cover", None), "eng+rus+deu")
            self.assertEqual(auto.choose("engine", "page", None), "rus+eng")
            self.assertEqual(auto.choose("engine", "page2", None), "rus+eng")
            self.assertEqual(probe.call_count, 3)

    def test_installed_only_and_adaptive_order(self):
        with patch(PROBE, return_value="eng\nrus\nukr\ndeu\nfra\nosd\nequ\n") as probe:
            for sample, code in ((RUSSIAN, "rus"), (GERMAN, "deu"),
                                 ("Це перша українська книга, яка є дуже цікавою для читання.", "ukr")):
                auto = AutoLanguage("")
                auto.observe(sample)
                result = auto.choose("engine", "file", None).split("+")
                self.assertEqual(result[0], code)
                self.assertLessEqual(len(result), 3)
            self.assertEqual(probe.call_count, 3)
        with patch(PROBE, return_value="eng\nrus"):
            auto = AutoLanguage("")
            self.assertEqual(auto.choose("engine", "first", None), "eng+rus")
            auto.observe(RUSSIAN)
            self.assertEqual(auto.choose("engine", "second", None), "rus+eng")

    def test_missing_model_and_cancellation(self):
        with patch(PROBE, side_effect=["eng\nosd", OSD]):
            self.assertEqual(AutoLanguage("").choose("engine", "file", None), "")
        with patch(PROBE, side_effect=TaskCancelled), self.assertRaises(TaskCancelled):
            AutoLanguage("").choose("engine", "file", None)
        with self.assertRaises(ConversionError):
            ConversionOptions(ocr_language="auto+eng")


class DocumentTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "example.pdf"
        self.output = self.root / "converted.epub"
        engine = patch(ENGINE, return_value="/usr/bin/tesseract")
        engine.start()
        self.addCleanup(engine.stop)

    def convert(self, **kw):
        kw.setdefault("ocr_language", "auto")
        return convert_epub(self.source, self.output, ConversionOptions(**kw))

    def test_report_and_layer_hint(self):
        make_pdf(self.source, ["", line(55, 650, GERMAN), ""])
        with patch(PROBE, return_value="osd\neng\ndeu") as probe, patch(OCR, return_value=GERMAN) as ocr:
            book = self.convert()
        probe.assert_called_once()
        self.assertEqual([call.args[1] for call in ocr.call_args_list], ["deu+eng"] * 2)
        self.assertIn("deu+eng", report_text(book.conversion_report))
        self.assertEqual(book.conversion_warnings, [])

    def test_missing_pack_preserves_images_and_strict_mode_stops(self):
        make_pdf(self.source, ["", ""])
        with patch(PROBE, return_value="osd\neng") as probe, patch(OCR) as ocr:
            book = self.convert(language="ru")
            probe.assert_called_once()
            self.assertEqual(sum(len(ch.images) for ch in book.chapters), 2)
            self.assertIn("rus", " ".join(book.conversion_warnings))
            self.output = self.root / "strict.epub"
            with self.assertRaisesRegex(ConversionError, "rus"):
                self.convert(language="ru", document_mode="text")
            self.assertFalse(self.output.exists())
            ocr.assert_not_called()

    def test_no_probing_for_manual_healthy_and_image_modes(self):
        with patch(PROBE) as probe, patch(OCR, return_value=RUSSIAN) as ocr:
            make_pdf(self.source, [line(55, 650, GERMAN)])
            self.convert()
            self.output = self.root / "images.epub"
            self.convert(document_mode="images")
            self.output = self.root / "manual.epub"
            make_pdf(self.source, [""])
            self.convert(ocr_language="rus+eng")
            ocr.assert_called_once()
            self.assertEqual(ocr.call_args.args[1], "rus+eng")
            probe.assert_not_called()

    def test_probe_timeout_keeps_source_and_never_uses_auto_as_a_model(self):
        make_pdf(self.source, ["", ""])
        with patch(PROBE, side_effect=subprocess.TimeoutExpired("tesseract", 6)) as probe, patch(OCR) as ocr:
            book = self.convert()
        probe.assert_called_once()
        ocr.assert_not_called()
        self.assertEqual(sum(len(ch.images) for ch in book.chapters), 2)
        self.assertTrue(book.conversion_warnings)
        self.assertNotIn("ocr", book.conversion_report)

    def test_profiles_and_queue(self):
        make_pdf(self.source, [""])
        library = Library(self.root / "lib")
        options = ConversionOptions(ocr_language="auto")
        Profiles(library).save("Auto", options)
        self.assertEqual(Profiles(library).items["Auto"], options)
        QueueJournal(library, [ConversionSource(self.source)], options)
        self.assertEqual(load_saved_queue(library).options, options)
