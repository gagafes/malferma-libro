"""Per-book edits must round-trip through both EPUB navigation formats."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_resume import QueueJournal, load_saved_queue
from malferma_libro.converter_toc import Contents, inspect_contents, validate_edits
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken


class ContentsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.txt"
        self.source.write_text("Первый абзац.\n\nВторой абзац.\n\nПоследний абзац.")
        self.out = self.root / "result.epub"

    def edited(self):
        model = inspect_contents(
            ConversionSource(self.source), ConversionOptions(), OperationToken(), "en"
        )
        target = next(i for i, label in enumerate(model["labels"]) if "Второй" in label)
        return {
            "signature": model["signature"],
            "rows": [
                ["Начало & <текст>", model["rows"][0][1], 0],
                ["Глава", target, 1],
            ],
        }

    def test_roundtrip(self):
        book = convert_epub(self.source, self.out, toc=Contents(self.edited()))
        self.assertEqual(book.chapters[0].text, self.source.read_text())
        self.assertEqual(
            [(r.title, r.level) for r in book.outline],
            [("Начало & <текст>", 0), ("Глава", 1)],
        )
        self.assertEqual(book.outline[1].offset, book.chapters[0].text.index("Второй"))
        with ZipFile(self.out) as z:
            nav = ET.fromstring(z.read("EPUB/nav.xhtml"))
            ncx = ET.fromstring(z.read("EPUB/toc.ncx"))
            href = nav.find(".//{*}li/{*}ol/{*}li/{*}a").get("href")
            self.assertEqual(
                href, ncx.find(".//{*}navPoint/{*}navPoint/{*}content").get("src")
            )

    def test_markup_remove_automatic_entry(self):
        self.source = self.source.with_suffix(".html")
        self.source.write_text("<h1>A</h1><p>First</p><h1>B</h1><p>Второй</p>")
        book = convert_epub(self.source, self.out, toc=Contents(self.edited()))
        self.assertEqual([r.title for r in book.outline], ["Начало & <текст>", "Глава"])
        self.assertIn("B", "".join(c.text for c in book.chapters))

    def test_stale(self):
        edits = self.edited()
        self.source.write_text("Changed.")
        with self.assertRaises(ConversionError):
            convert_epub(self.source, self.out, toc=Contents(edits))
        self.assertFalse(self.out.exists())

    def test_queue(self):
        library = Library(self.root / "lib")
        other = self.root / "other.txt"
        other.write_text("Another book")
        sources = [
            ConversionSource(self.source, toc=self.edited()),
            ConversionSource(other),
        ]
        QueueJournal(library, sources, ConversionOptions())
        saved = load_saved_queue(library)
        self.assertEqual(saved.sources, sources)
        result = convert_into_library(library, saved.sources, folder=self.root)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.exported), 2)
        self.assertEqual(
            sorted(report["toc"] for _, _, report in result.reports), [1, 2]
        )

    def test_validation(self):
        for rows in (
            [],
            [["A", -1, 0]],
            [["", 0, 0]],
            [["A", 0, 1]],
            [["A", 0, 0], ["B", 1, 2]],
            [["X", "bad", 0]],
        ):
            with self.assertRaises(ValueError):
                validate_edits({"signature": "a" * 64, "rows": rows})
