"""Follow a real PDF annotation on the right sheet after zoom and rotation."""

import unittest
from unittest.mock import patch

from test_document_links import linked_pdf
import test_gui_ui


class FixedLinksNativeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_gui_ui.ReaderInterfaceTests.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        test_gui_ui.ReaderInterfaceTests.tearDownClass.__func__(cls)

    setUp = test_gui_ui.ReaderInterfaceTests.setUp
    close_window = test_gui_ui.ReaderInterfaceTests.close_window
    pump = test_gui_ui.ReaderInterfaceTests.pump

    def wait_for(self, condition):
        for _attempt in range(50):
            if condition():
                return
            self.pump(.10)
        self.assertTrue(condition())

    def test_second_sheet_quote_rotation_and_backup(self):
        from malferma_libro.books import load_book
        from malferma_libro.library_backup import export_library, restore_library
        from malferma_libro.storage import Library
        from test_formats import write_pdf
        path = write_pdf(self.root / "quotes.pdf")
        before = path.read_bytes()
        book = load_book(path)
        w = self.window
        w.set_default_size(1200, 680)
        w.page_layout_options[1].set_active(True)
        w.show_book(self.library.import_book(path, book), book)
        self.wait_for(lambda: not w._restoring and w._document_ready)
        rect = [0.02, 0.02, 0.8, 0.45]
        w.region_editor(w.document_pictures[1], rect)
        win = next(x for x in self.Gtk.Window.get_toplevels() if x.get_transient_for() is w and x.get_visible())
        text = next(x for x in test_gui_ui.descendants(win) if isinstance(x, self.Gtk.TextView))
        self.wait_for(lambda: text.get_buffer().get_char_count() > 0)
        win.get_child().get_last_child().get_last_child().emit("clicked")
        q = w.record["quotes"][0]
        self.assertEqual((q["chapter"], q["box"], q["text"]), (1, rect, "Second page"))
        w.rotate_document(90)
        self.wait_for(lambda: not w._restoring and not w._document_render_pending)
        w.jump_quote(q)
        self.wait_for(lambda: not w._restoring and w._document_ready)
        self.assertEqual(w.document_pictures[1].sheet[1:], (1, 90))
        export_library(self.library, self.root / "regions.zip")
        restored = Library(self.root / "restored")
        restore_library(restored, self.root / "regions.zip")
        self.assertEqual(restored.books[0]["quotes"], [q])
        self.assertEqual(path.read_bytes(), before)

    def test_right_pdf_sheet_link_follows_geometry_and_history(self):
        from malferma_libro.books import load_book
        from malferma_libro.document_links import rotate_point

        path = linked_pdf(self.root / "linked.pdf")
        book = load_book(path)
        w = self.window
        w.set_default_size(1200, 680)
        w.page_layout_options[1].set_active(True)
        w.show_book(self.library.import_book(path, book), book)
        self.wait_for(lambda: not w._restoring and w._document_ready)
        w.document_zoom.set_value(300)
        w.rotate_document(90)
        self.wait_for(lambda: not w._restoring and not w._document_render_pending
                      and 1 in w._fixed_link_cache)
        picture = w.document_pictures[1]
        link, = w._fixed_link_cache[1]
        x, y = rotate_point((link.x1 + link.x2) / 2, (link.y1 + link.y2) / 2, 90)
        left, top, width, height = w.fixed_picture_bounds(picture)
        x, y = left + x * width, top + y * height
        self.assertEqual(w.fixed_link_at(picture, x, y), link)
        adj = w.reader_scroll.get_vadjustment()
        adj.set_value((adj.get_upper() - adj.get_page_size()) * .24)
        origin = w.visible_offset()
        self.assertGreater(origin, 0)
        h = w.reader_scroll.get_hadjustment()
        h.set_value((h.get_upper() - h.get_page_size()) * .23)
        saved_x = w.fixed_horizontal_fraction()
        self.assertGreater(saved_x, 0)
        gesture = next(c for c in picture.observe_controllers() if isinstance(c, self.Gtk.GestureClick))
        with patch("malferma_libro.app.Gtk.show_uri") as browser:
            gesture.emit("released", 1, x, y)
            self.wait_for(lambda: w.chapter_index == 2 and not w._restoring and w._document_ready)
            browser.assert_not_called()
        self.assertEqual(w._layout_page_anchor, 2)
        w.link_back.emit("clicked")
        self.wait_for(lambda: w.chapter_index == 0 and not w._restoring and w._document_ready)
        self.assertEqual(w._layout_page_anchor, 1)
        self.assertAlmostEqual(w.visible_offset(), origin, delta=5)
        self.assertAlmostEqual(w.fixed_horizontal_fraction(), saved_x, places=3)
        w.link_forward.emit("clicked")
        self.wait_for(lambda: w.chapter_index == 2 and not w._restoring and w._document_ready)

    def test_pdf_named_target_scrolls_to_authored_position_at_current_zoom(self):
        from malferma_libro.books import load_book

        path = linked_pdf(self.root / "named.pdf")
        w = self.window
        w.page_layout_options[0].set_active(True)
        book = load_book(path)
        w.show_book(self.library.import_book(path, book), book)
        self.wait_for(lambda: not w._restoring and w._document_ready and 0 in w._fixed_link_cache)
        w.document_zoom.set_value(170)
        self.wait_for(lambda: not w._restoring and not w._document_render_pending)
        view = w.document_pictures[0]
        link = next(link for link in w._fixed_link_cache[0] if link.page is not None)
        left, top, width, height = w.fixed_picture_bounds(view)
        x, y = left + width * (link.x1 + link.x2) / 2, top + height * (link.y1 + link.y2) / 2
        click = next(c for c in view.observe_controllers() if isinstance(c, self.Gtk.GestureClick))
        web = next(link for link in w._fixed_link_cache[0] if link.url)
        with patch("malferma_libro.app.Gtk.show_uri") as browser:
            click.emit("released", 1, left + width * (web.x1 + web.x2) / 2,
                       top + height * (web.y1 + web.y2) / 2)
            browser.assert_called_once_with(w, web.url, self.Gdk.CURRENT_TIME)
        self.assertEqual(w.link_past, [])
        click.emit("released", 1, x, y)
        self.wait_for(lambda: w.chapter_index == 2 and not w._restoring and w._document_ready)
        found, bounds = view.compute_bounds(w.document_canvas)
        self.assertTrue(found)
        _, top, _, h = w.fixed_picture_bounds(view)
        adj = w.reader_scroll.get_vadjustment()
        expected = min(bounds.get_y() + top + .60 * h, adj.get_upper() - adj.get_page_size())
        self.assertGreater(expected, 0)
        self.assertAlmostEqual(adj.get_value(), expected, delta=2)
        self.assertEqual(w.document_zoom.get_value(), 170)

    def test_slow_annotation_reader_does_not_hold_up_the_raster(self):
        from threading import Event

        from malferma_libro.books import load_book
        from malferma_libro.pdf import PdfDocument

        started, release = Event(), Event()
        self.addCleanup(release.set)
        path = linked_pdf(self.root / "slow.pdf")
        w = self.window
        book = load_book(path)
        w.page_layout_options[0].set_active(True)

        def slow(_document, _index):
            started.set()
            release.wait(5)
            return ()

        with patch.object(PdfDocument, "page_links", slow):
            w.show_book(self.library.import_book(path, book), book)
            self.wait_for(lambda: started.is_set() and not w._restoring and w._document_ready)
            self.assertIsNotNone(w.document_picture.get_paintable())
            self.assertNotIn(0, w._fixed_link_cache)
            release.set()
            self.wait_for(lambda: 0 in w._fixed_link_cache)

    def test_djvu_clicks_native_annotation_and_returns(self):
        import subprocess
        from malferma_libro.books import load_book

        root = self.root
        (root / "page.ppm").write_bytes(b"P6\n80 120\n255\n" + bytes(80 * 120 * 3))

        def run(*args):
            subprocess.run(args, cwd=root, check=True, timeout=15, capture_output=True)

        run("c44", "page.ppm", "front.djvu")
        run("c44", "page.ppm", "second.djvu")
        run("djvm", "-c", "both.djvu", "front.djvu", "second.djvu")
        (root / "local.ant").write_text('(maparea "#second.djvu" "Internal" (rect 8 72 24 24) (none))\n',
                                        encoding="ascii")
        run("djvused", "-s", "-e", "select 1; set-ant local.ant", "both.djvu")
        path = root / "both.djvu"
        w = self.window
        w.page_layout_options[0].set_active(True)
        book = load_book(path)
        w.show_book(self.library.import_book(path, book), book)
        self.wait_for(lambda: not w._restoring and w._document_ready and 0 in w._fixed_link_cache)
        ref, = w._fixed_link_cache[0]
        self.assertEqual(ref.page, 1)
        view = w.document_pictures[0]
        left, top, width, height = w.fixed_picture_bounds(view)
        x, y = left + width * .25, top + height * .30
        self.assertEqual(w.fixed_link_at(view, x, y), ref)
        click = next(c for c in view.observe_controllers() if isinstance(c, self.Gtk.GestureClick))
        click.emit("released", 1, x, y)
        self.wait_for(lambda: w.chapter_index == 1 and not w._restoring and w._document_ready)
        w.link_back.emit("clicked")
        self.wait_for(lambda: w.chapter_index == 0 and not w._restoring and w._document_ready)
