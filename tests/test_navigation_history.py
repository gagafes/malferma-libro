"""Navigation stack integrity and per-book storage."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from malferma_libro.books import Book, Chapter
from malferma_libro.navigation_history import LIMIT, normalize_history, traverse
from malferma_libro.storage import Library


class NavigationHistoryTests(unittest.TestCase):
    def test_move_several_steps_and_back(self):
        back = [(0, x) for x in range(5)]
        ahead = []
        self.assertEqual(traverse(back, ahead, (0, 5), 3), (0, 2))
        self.assertEqual(back, [(0, 0), (0, 1)])
        self.assertEqual(ahead, [(0, 5), (0, 4), (0, 3)])
        self.assertIsNone(traverse(ahead, back, (0, 2), 4))
        self.assertEqual(traverse(ahead, back, (0, 2), 3), (0, 5))
        self.assertEqual(back, [(0, x) for x in range(5)])
        self.assertFalse(ahead)

    def test_bounds_and_stale_entries(self):
        result = normalize_history({"past": [(0, i) for i in range(200)], "future": [(0, 300)]})
        self.assertEqual(len(result["past"]), LIMIT)
        self.assertEqual(result["past"][-1], (0, 199))
        self.assertNotIn("future", result)
        book = Book("Book", "", [Chapter("One", "abc")], "TXT")
        raw = [[0, 1], [0, 1], [1, 0], [0, 4], [True, 1], [0, -1], [0, 1, 0, None, [100, False]]]
        self.assertEqual(normalize_history({"past": raw}, book), {"past": [(0, 1)]})
        for bad in (None, [], {"past": [None, "ab", [0, 1, 0, 0, [999, False]]]}):
            self.assertEqual(normalize_history(bad), {})

    def test_save_reload_rollback_and_clear_without_moving(self):
        with TemporaryDirectory() as root:
            library = Library(Path(root) / "library")
            source = Path(root) / "book.txt"
            source.write_text("A book with a long passage.")
            ident = library.import_book(source)["id"]
            state = {"past": [(0, 3)], "future": [(0, 9)]}
            def write(data):
                library.update_reading_progress(ident, 0, 6, 20, history=data)
            write(state)
            self.assertEqual(Library(library.root).find(ident)["navigation_history"], state)
            with patch.object(library, "save", side_effect=OSError), self.assertRaises(OSError):
                write({})
            self.assertEqual(library.find(ident)["navigation_history"], state)
            write({})
            self.assertNotIn("navigation_history", Library(library.root).find(ident))
            pdf = {"past": [(3, 42500, .5, 1, (150, False))]}
            write(pdf)
            self.assertEqual(Library(library.root).find(ident)["navigation_history"], pdf)
