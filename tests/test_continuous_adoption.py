"""Persist the implicit PDF/DjVu strip preference with its converted offset."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from malferma_libro.storage import Library


class ContinuousAdoptionTests(unittest.TestCase):
    def test_adoption_is_atomic_and_does_not_override_explicit_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = Library(root / "library")
            source = root / "text.txt"
            source.write_text("Test book.")
            book = lib.import_book(source)
            ident = book["id"]
            self.assertNotIn("document_continuous", book)
            with patch.object(lib, "save", side_effect=OSError("test failure")):
                with self.assertRaises(OSError):
                    lib.update_reading_progress(ident, 0, 100, 1, continuous=True)
            self.assertNotIn("document_continuous", book)
            self.assertEqual(book["offset"], 0)
            lib.update_reading_progress(ident, 0, 100, 1, continuous=True)
            reopened = Library(lib.root).find(ident)
            self.assertEqual(reopened["offset"], 100)
            self.assertIs(reopened["document_continuous"], True)
            lib.save_feature(ident, "document_continuous", False)
            lib.update_reading_progress(ident, 0, 110, 2, continuous=True)
            self.assertIs(Library(lib.root).find(ident)["document_continuous"], False)
