"""Profile persistence, isolation and recovery of interrupted conversions."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from malferma_libro.converter_batch import ConversionSource
from malferma_libro.converter_profiles import DEFAULT, FIELDS, KEY, Profiles
from malferma_libro.converter_resume import QueueJournal, load_saved_queue
from malferma_libro.epub_converter import ConversionOptions
from malferma_libro.storage import Library


class ProfileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.library = Library(self.root)
        self.profiles = Profiles(self.library)
        self.scan = ConversionOptions(
            document_mode="text",
            image_width=1600,
            jpeg_quality=90,
            target_mib=6,
            ocr_language="deu+eng",
            reflow=False,
            remove_margins=False,
            include_images=False,
            cover_style="night",
        )

    def test_roundtrip(self):
        self.profiles.save("  Скан  ", self.scan)
        self.profiles.save("Обычный", DEFAULT)
        self.profiles.select("Скан")
        reopened = Profiles(Library(self.root))
        self.assertEqual(reopened.selected, "Скан")
        self.assertEqual(reopened.items["Скан"], self.scan)
        reopened.save("Книга", self.scan, previous="Скан")
        self.assertNotIn("Скан", reopened.items)
        self.assertEqual(reopened.selected, "Книга")
        reopened.save("Книга", DEFAULT, previous="Книга")
        self.assertEqual(Profiles(Library(self.root)).items["Книга"], DEFAULT)
        reopened.delete("Книга")
        self.assertEqual(Profiles(Library(self.root)).selected, "")
        self.assertIn("Обычный", reopened.items)

    def test_reset_and_duplicate_protection(self):
        self.profiles.save("Дома", self.scan)
        for name in (" дома ", "", "x" * 81, "A\nB"):
            with self.assertRaises(ValueError):
                self.profiles.save(name, DEFAULT)
        self.profiles.select("")
        self.assertEqual(self.profiles.items, {"Дома": self.scan})
        self.assertEqual(Profiles(Library(self.root)).selected, "")

    def test_only_shared_fields(self):
        opts = ConversionOptions(
            title="Private",
            author="Writer",
            first_page=5,
            last_page=20,
            isbn="0306406152",
            series="Series",
            description="Private",
            language="de",
            cover_path="/home/example/private.png",
            cover_style="auto",
        )
        self.profiles.save("Public", opts)
        raw = self.library.settings[KEY]["items"]["Public"]
        self.assertEqual(set(raw), set(FIELDS))
        self.assertEqual(Profiles(Library(self.root)).items["Public"], DEFAULT)

    def test_broken_settings(self):
        self.library.update_settings(
            {
                KEY: {
                    "selected": ["bad"],
                    "items": {
                        "bad": {"image_width": 999999},
                        "bad2": {"ocr_language": []},
                        "bad3": {"document_mode": {}},
                        "ok": {"cover_style": "linen", "title": "bad"},
                    },
                }
            }
        )
        reopened = Profiles(Library(self.root))
        self.assertEqual(list(reopened.items), ["ok"])
        self.assertFalse(reopened.items["ok"].title)
        self.assertEqual(reopened.selected, "")

    def test_save_rollback(self):
        self.profiles.save("A", self.scan)
        with patch.object(self.library, "save", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.profiles.delete("A")
        self.assertEqual(self.profiles.selected, "A")
        self.assertEqual(self.profiles.items, {"A": self.scan})

    def test_saved_queue_independent(self):
        source = ConversionSource(self.root / "sample.pdf")
        QueueJournal(self.library, [source], self.scan)
        self.profiles.save("New", DEFAULT)
        self.assertEqual(load_saved_queue(self.library).options, self.scan)
