import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from malferma_libro.books import Book, Chapter
from malferma_libro.storage import Library
from malferma_libro.library_backup import export_library, restore_library
from malferma_libro.scan_view import normalize_scan, scoped_crop, source_fraction, view_fraction
from malferma_libro.i18n import SUPPORTED_LANGUAGES, translation_for
_MESSAGES = ("Scanned books", "Show original page", "Original", "Manual", "Page margins",
             "All pages", "Odd pages", "Even pages", "Apply to", "Left", "Top", "Right", "Bottom",
             "Split scanned spread", "Fold position, %", "Right to left", "Brightness adjustment, %",
             "Reset", "Too many individual page settings")

class ScanStorageTests(unittest.TestCase):
    def test_roundtrip_book_progress_and_backup(self):
        with TemporaryDirectory() as t:
            root=Path(t)
            path=root/"book.pdf";path.write_bytes(b"%PDF-1.4 synthetic bytes")
            content=Book("Scan","",[Chapter("Page 1",""),Chapter("Page 2","")],"PDF")
            lib=Library(root/"lib")
            record=lib.import_book(path,content);ident=record["id"]
            self.assertNotIn("document_scan",record)
            settings=scoped_crop(normalize_scan(None),"even",1,(.1,.2,.9,.8))
            settings.update(split=True,rtl=True,fold=.55,contrast=120,brightness=5,zoom=175)
            lib.save_feature(ident,"document_scan",settings)
            lib.update_reading_progress(ident,1,34567,65.4,scan_half=1)
            lib.add_bookmark(ident,1,34567,"Left",page=2,scan_half=0)
            lib.add_bookmark(ident,1,34567,"Right",page=2,scan_half=1)
            reopened=Library(root/"lib").find(ident)
            self.assertEqual(normalize_scan(reopened["document_scan"]),settings)
            self.assertEqual((reopened["chapter"],reopened["offset"],reopened["document_scan_half"]),(1,34567,1))
            self.assertEqual([x["scan_half"] for x in reopened["bookmarks"]],[0,1])
            archive=root/"backup.zip";export_library(lib,archive)
            restored=Library(root/"restored")
            self.assertEqual(restore_library(restored,archive),1)
            recovered=restored.find(ident)
            self.assertEqual(normalize_scan(recovered["document_scan"]),settings)
            self.assertEqual(recovered["document_scan_half"],1)
            self.assertEqual([x["scan_half"] for x in recovered["bookmarks"]],[0,1])
            self.assertEqual(hashlib.sha256(Path(recovered["path"]).read_bytes()).digest(),hashlib.sha256(path.read_bytes()).digest())

    def test_source_fraction_roundtrip(self):
        for box in ((0,0,1,1),(.1,.2,.8,.9),(.2,0,.7,1)):
            for offset in (0,1,1000,51000,99999,100000):
                self.assertLessEqual(abs(view_fraction(source_fraction(offset,box),box)-offset),1)

    def test_all_bundled_locale_messages(self):
        for language in set(SUPPORTED_LANGUAGES)-{"en"}:
            catalog=translation_for(language)
            for message in _MESSAGES:
                self.assertIn(message,catalog._catalog,(language,message))
                self.assertTrue(catalog.gettext(message).strip())
