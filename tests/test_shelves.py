from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from malferma_libro.library_backup import export_library, restore_library
from malferma_libro.shelves import matches, export_text
from malferma_libro.storage import Library, LibraryError


class Shelves(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = Library(self.root / "library")
        self.file = self.root / "text.txt"
        self.file.write_text("Предисловие. Любимая книга <script>.")
        self.book = self.library.import_book(self.file)
        self.quote = dict(chapter=0, start=13, text="Любимая книга <script>", note="Перечитать", color=4)
        self.shelf = dict(name="Мои книги", rules=dict(color="4", notes="1", collection="романы"))

    def test_backup(self):
        for key, value in (("quotes", [self.quote]), ("collections", "Романы, на лето"), ("favorite", True)):
            self.library.save_feature(self.book["id"], key, value)
        self.library.save_feature(None, "shelves", [self.shelf])
        export_library(Library(self.root / "library"), self.root / "archive.zip")
        dest = Library(self.root / "restored")
        restore_library(dest, self.root / "archive.zip")
        self.assertEqual(dest.shelves, [self.shelf])
        book = dest.books[0]
        self.assertTrue(matches(book, dest.shelves[0]))
        self.assertEqual(book["quotes"], [self.quote])
        self.assertTrue(book["favorite"])
        self.assertEqual(Path(book["path"]).read_bytes(), self.file.read_bytes())

    def test_collection_counts_match_filter(self):
        from malferma_libro.shelves import collection_counts
        books = [{"collections": " Эссе, Эссе, Poésie "}, {"collections": "эссе, ,POÉSIE"}, {}]
        counts = collection_counts(books)
        self.assertEqual(counts, {"Эссе": 2, "Poésie": 2})
        for name, count in counts.items():
            self.assertEqual(count, sum(matches(book, {"rules": {"collection": name}}) for book in books))

    def test_collection_counts_merge_memberships_per_pdf(self):
        from malferma_libro.paired_formats import groups
        from malferma_libro.shelves import collection_counts
        books = [dict(id="a", format="PDF", collections="History, Art"),
                 dict(id="b", format="EPUB", source_pdf_id="a", collections="art, Travel, TRAVEL"),
                 dict(id="c", format="EPUB", source_pdf_id="a", collections="Travel, History"),
                 dict(id="d", format="EPUB", collections="ART, travel")]
        self.assertEqual(collection_counts(books, groups(books)), {"Art": 2, "History": 1, "Travel": 2})

    def test_rules(self):
        b = self.book
        self.assertFalse(matches(b, self.shelf))
        b["quotes"] = [self.quote]
        self.assertTrue(matches(b, self.shelf | {"any": True}))
        self.assertFalse(matches(b, self.shelf))
        b["progress_percent"] = 60.1
        self.assertTrue(matches(b, {"rules": {"minimum": "60", "maximum": "99", "quotes": "1"}}))
        self.assertFalse(matches(b, {"rules": {"quotes": "2"}}))

    def test_invalid_and_rollback(self):
        for q in ({"color": 5}, {"start": -1}, {"text": "a\0b"}, {"text": " "}, {"note": "n"*2001}):
            with self.assertRaises(LibraryError):
                self.library.save_feature(self.book["id"], "quotes", [self.quote | q])
        self.assertNotIn("quotes", self.book)
        with patch.object(self.library, "save", side_effect=OSError), self.assertRaises(OSError):
            self.library.save_feature(None, "shelves", [self.shelf])
        self.assertEqual(self.library.shelves, [])

    def test_export(self):
        rows = [(self.book, self.quote)]
        for fmt in ("html", "md"):
            content = export_text(rows, fmt)
            self.assertNotIn("<script>", content)
            self.assertIn("Перечитать", content)
        self.assertIn(self.quote["text"], export_text(rows, "txt"))


class MatteHighlightTests(unittest.TestCase):
    def test_paper_controls_palette_not_interface(self):
        from malferma_libro.appearance import quote_palette, reading_palette, _luminance
        for paper in ("", "#10131a", "#fbf8f2", "#787878", "#a38a6d", "#537b6b", "#d9cce5"):
            for brightness in (0.3, 0.6, 1):
                for theme in ("light", "dark", "sepia"):
                    for contrast in (60, 100, 150):
                        page, ink, _ = reading_palette(theme, brightness, False, paper, contrast=contrast)
                        marks = quote_palette(page, ink)
                        self.assertEqual(len(set(marks)), 5)
                        for fill, text in marks:
                            for other, minimum in ((text, 4.5), (page, 1.2)):
                                lo, hi = sorted((_luminance(fill), _luminance(other)))
                                self.assertGreaterEqual((hi+.05)/(lo+.05), minimum)
        for paper in ("#10131a", "#fbf8f2"):
            self.assertEqual(*(quote_palette(*reading_palette(theme, 1, False, paper)[:2])
                               for theme in ("dark", "light")))


class PageRegionTests(unittest.TestCase):
    def test_normalized_region_rotation(self):
        from malferma_libro.regions import rotate_box, valid_box, pixel_box
        original = [.1, .2, .4, .6]
        for angle in (0, 90, 180, 270):
            rotated = rotate_box(original, angle)
            self.assertTrue(valid_box(rotated))
            for a, b in zip(original, rotate_box(rotated, -angle)):
                self.assertAlmostEqual(a, b)
        self.assertEqual(pixel_box(rotate_box(original, 90), 500, 300), (200, 30, 200, 90))

    def test_reject_invalid_areas(self):
        from malferma_libro.shelves import valid_marks
        mark = dict(text="", chapter=1, start=0, color=2)
        for area in ([0, 0, 1, 2], [0, 0, 1, float("nan")], [1, 1, 0, 0], [], None):
            self.assertFalse(valid_marks(dict(quotes=[dict(mark, box=area)])))
        self.assertTrue(valid_marks(dict(quotes=[dict(mark, box=[0, 0, 1, 1])])))

    def test_optional_engine(self):
        from malferma_libro.regions import languages, recognize
        with patch("malferma_libro.regions.find_native_tool", return_value=None):
            self.assertEqual(languages(), [])
            with self.assertRaises(FileNotFoundError):
                recognize(b"", "rus")
