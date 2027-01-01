"""Regression tests for retaining the viewport during library mutations.

Run with RUN_GUI_TESTS=1 under a real GTK/libadwaita display.
"""

import os
import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch


class LibraryScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("RUN_GUI_TESTS") != "1":
            raise unittest.SkipTest("Set RUN_GUI_TESTS=1 to exercise native GTK")
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, GLib, Gtk
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(f"Native GTK/libadwaita unavailable: {error}") from error
        if not Gtk.init_check():
            raise unittest.SkipTest("Native GTK requires a graphical display")
        Adw.init()
        cls.Gtk, cls.GLib = Gtk, GLib
        from malferma_libro.app import ReaderApplication, ReaderWindow
        cls.ReaderWindow = ReaderWindow
        cls.application = ReaderApplication()
        cls.application.register(None)

    @classmethod
    def tearDownClass(cls):
        cls.application.quit()

    def setUp(self):
        from malferma_libro.storage import Library
        directory = tempfile.TemporaryDirectory(prefix="libro-scroll-test-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.library = Library(self.root / "library")
        self.library.update_settings({"reopen_last_book": False, "close_to_tray": False})
        original = self.add_book("Original")
        for i in range(120):
            book_id = f"{i:064x}"
            dest = self.library.books_dir / f"{book_id}.txt"
            dest.write_text(f"Test book {i}.", encoding="utf-8")
            self.library.books.append(dict(
                original, id=book_id, path=str(dest), title=f"Book {i:04d}",
                added_at=(datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=i)).isoformat(),
            ))
        self.library.save()
        with patch("malferma_libro.app.Library", return_value=self.library):
            self.window = self.ReaderWindow(self.application)
        self.addCleanup(self.close_window)
        self.window.set_default_size(1100, 760)
        self.window.present()
        self.wait_render()

    def add_book(self, title):
        path = self.root / (title + ".txt")
        path.write_text(title + "\n\nUnique source text.", encoding="utf-8")
        return self.library.import_book(path)

    def close_window(self):
        self.window.close()
        self.pump()

    def pump(self, duration=0.25):
        deadline = time.monotonic() + duration
        context = self.GLib.MainContext.default()
        while time.monotonic() < deadline:
            if context.pending():
                context.iteration(False)
            else:
                time.sleep(0.005)

    def wait_render(self):
        deadline = time.monotonic() + 45
        while self.window._library_render is not None and time.monotonic() < deadline:
            self.pump(0.1)
        self.assertIsNone(self.window._library_render, "Timed out waiting for library rendering")
        self.pump()

    def rows(self):
        child = self.window.library_list.get_first_child()
        while child is not None:
            yield child
            child = child.get_next_sibling()

    def visible(self):
        viewport = self.window.library_scroll
        result = []
        for row in self.rows():
            valid, bounds = row.compute_bounds(viewport)
            if (valid and bounds.get_y() + bounds.get_height() > 0
                    and bounds.get_y() < viewport.get_height()):
                result.append((row.book_id, bounds.get_y(), row))
        return result

    def assert_anchor_retained(self, before, deleted=()):
        """The first surviving book stays visible at the same offset."""
        prev_id, prev_y, prev_row = next(item for item in before if item[0] not in deleted)
        now = {book_id: (y, row) for book_id, y, row in self.visible()}
        self.assertIn(prev_id, now)
        y, row = now[prev_id]
        self.assertAlmostEqual(prev_y, y, delta=1)
        self.assertIs(prev_row, row, "Unchanged book card was recreated")

    def test_search_respects_active_shelf_and_model_changes(self):
        w = self.window
        records = [book for book in self.library.books if book["title"].startswith("Book 00")]
        records[0]["favorite"] = True
        w.refresh_library()
        self.wait_render()
        index = next(i for i, (shelf, _) in enumerate(w._shelf_count_rows)
                     if "favorite" in shelf["rules"])
        w._shelf_select_buttons[index].emit("clicked")
        self.wait_render()
        count = w._shelf_count_rows[index][1]
        with patch.object(w, "shelf_filter", wraps=w.shelf_filter) as recount:
            for query in ("Book", "Book 00", "Missing"):
                w.library_search.set_text(query)
                self.pump(.4)
                self.wait_render()
                self.assertEqual(w._library_view_key[0], query)
                self.assertEqual([row.book_id for row in self.rows()],
                                 [] if query == "Missing" else [records[0]["id"]])
                self.assertEqual(count.get_text(), "1")
            self.assertEqual(recount.call_count, 0)
        # A queued quote edit must reach its shelf even if a search cancels
        # the previous rendering pass before it can flush the edit.
        records[0]["quotes"] = [dict(text="Sample", chapter=0, start=0, color=0)]
        w._pending_quote_books.add(records[0]["id"])
        w.refresh_library(search_only=True)
        self.wait_render()
        quotes = next(label for shelf, label in w._shelf_count_rows if "quotes" in shelf["rules"])
        self.assertEqual(quotes.get_text(), "1")
        self.assertFalse(w._pending_quote_books)
        records[1]["favorite"] = True
        w.refresh_library()
        self.wait_render()
        self.assertEqual(count.get_text(), "2")
        w.library_search.set_text("")
        self.pump(.4)
        self.wait_render()
        self.assertEqual({row.book_id for row in self.rows()}, {book["id"] for book in records[:2]})

    def test_import_delete_and_filter_preserve_scroll(self):
        w = self.window
        w.library_sort.set_selected(3)  # Recently added
        self.wait_render()
        adj = w.library_scroll.get_vadjustment()
        # At the top a new book should be shown immediately.
        book = self.add_book("Top")
        w.refresh_library()
        self.wait_render()
        self.assertEqual(adj.get_value(), 0)
        self.assertEqual(next(self.rows()).book_id, book["id"])
        adj.set_value(adj.get_upper() * 0.43)
        self.pump()
        before = self.visible()
        self.assertGreater(adj.get_value(), 0)
        sidebar = w._shelf_count_rows[0][1]
        book = self.add_book("New")
        w.refresh_library()
        self.wait_render()
        self.assert_anchor_retained(before)
        self.assertIs(sidebar, w._shelf_count_rows[0][1])

        before = self.visible()
        self.library.remove_book(book["id"])
        w.refresh_library()
        self.wait_render()
        self.assert_anchor_retained(before)

        # Remove the actual first visible card through the real modal.
        before = self.visible()
        deleted = before[0][0]
        w.confirm_remove_book(deleted)
        self.pump()
        dialog = next(win for win in self.Gtk.Window.list_toplevels()
                      if isinstance(win, self.Gtk.MessageDialog) and win.get_visible())
        dialog.response(self.Gtk.ResponseType.ACCEPT)
        self.wait_render()
        self.assert_anchor_retained(before, deleted=(deleted,))

        # Searching intentionally starts at the top. Unrelated additions
        # and successive deletions must not disturb that filtered viewport.
        with patch.object(w, "shelf_filter", wraps=w.shelf_filter) as recount:
            w.library_search.set_text("Book 00")
            self.pump(0.4)
            self.wait_render()
            self.assertEqual(w._library_view_key[0], "Book 00")
            self.assertEqual(recount.call_count, 0)
        self.assertEqual(adj.get_value(), 0)
        adj.set_value(adj.get_upper() * 0.4)
        self.pump()
        before = self.visible()
        self.add_book("Outside results")
        w.refresh_library()
        self.wait_render()
        self.assert_anchor_retained(before)
        before = self.visible()
        for row in list(self.rows())[:2]:
            self.library.remove_book(row.book_id)
            w.refresh_library()
        self.wait_render()
        self.assert_anchor_retained(before)


if __name__ == "__main__":
    unittest.main()
