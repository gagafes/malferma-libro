"""Saved PDF selections retain source glyph geometry and reject unbounded metadata."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from malferma_libro.books import Book, Chapter
from malferma_libro.storage import Library
from malferma_libro.library_backup import export_library, restore_library
from malferma_libro.shelves import valid_marks, export_text

class PdfQuoteGeometryTests(unittest.TestCase):
    def quote(self):
        return dict(chapter=0,start=7,text="Selected PDF text",color=2,note="A note",
                    text_boxes=[[.1,.2,.4,.24],[.1,.25,.3,.29]])

    def test_reject_invalid_geometry(self):
        for boxes in ([],[[.1,.2,.1,.4]],[[0,0,float("nan"),1]],[[0,0,2,1]],
                      [[.1,.2,.4,.5]]*2049,"bad"):
            with self.subTest(boxes=str(boxes)[:70]):
                self.assertFalse(valid_marks({"quotes":[dict(self.quote(),text_boxes=boxes)]}))
        self.assertFalse(valid_marks({"quotes":[dict(self.quote(),box=[0,0,1,1])]}))
        self.assertTrue(valid_marks({"quotes":[self.quote()]}))

    def test_persistence_round_trip_and_text_export(self):
        with TemporaryDirectory() as t:
            root=Path(t);path=root/"book.pdf";path.write_bytes(b"%PDF-1.4 fixture")
            content=Book("Source PDF","",[Chapter("Page 1","")],"PDF")
            lib=Library(root/"lib");record=lib.import_book(path,content);ident=record["id"]
            quote=self.quote()
            lib.save_feature(ident,"quotes",[quote])
            self.assertEqual(Library(root/"lib").find(ident)["quotes"],[quote])
            backup=root/"backup.zip";export_library(lib,backup)
            restored=Library(root/"restored");self.assertEqual(restore_library(restored,backup),1)
            saved=restored.find(ident)
            self.assertEqual(saved["quotes"],[quote])
            for fmt in ("txt","md","html"):
                data=export_text([(saved,quote)],fmt)
                self.assertIn("Selected PDF text",data)
                self.assertIn("A note",data)
