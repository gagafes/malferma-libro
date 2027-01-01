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

    def test_pdf_selection_rotation_and_manual_turn(self):
        from malferma_libro.books import load_book
        from malferma_libro.regions import rotate_point
        from test_formats import write_pdf

        path = write_pdf(self.root / "text.pdf")
        w = self.window
        w.page_layout_selector.set_selected(0)
        book = load_book(path)
        w.show_book(self.library.import_book(path, book), book)
        pic = w.document_picture
        self.wait_for(lambda: 0 in w._fixed_text_cache and not w._restoring)
        layout = w.fixed_text_layout(pic)
        if layout is None:
            import gi
            try:
                gi.require_version("Poppler", "0.18")
            except ValueError:
                self.skipTest("Poppler GLib typelib is not installed")
            self.fail("Missing PDF text geometry")
        self.assertTrue(w.document_area_selection.is_ancestor(w.reading_context_popover))
        self.assertTrue(w.continuous_switch.is_ancestor(w.page_layout_button.get_popover()))
        self.assertTrue(w.document_text_expander.is_ancestor(w.search_popover))
        drag = next(c for c in pic.observe_controllers() if isinstance(c, self.Gtk.GestureDrag))
        for angle in (0, 90, 180, 270):
            if angle:
                w.rotate_document(90)
            self.wait_for(lambda: not w._document_render_pending and not w._restoring)
            left, top, width, height = w.fixed_picture_bounds(pic)

            def point(i, fraction):
                x, y, u, v = layout.boxes[i]
                a, b = rotate_point(x + (u - x) * fraction, (y + v) / 2, angle)
                return left + a * width, top + b * height

            x, y = point(0, .15)
            a, b = point(4, .85)
            drag.emit("drag-begin", x, y)
            drag.emit("drag-end", a - x, b - y)
            self.assertEqual(w.selected_fixed_text(), "First")
            w.document_area_selection.set_active(True)
            self.assertFalse(w.selected_fixed_text())
            w.document_area_selection.set_active(False)
        w.toggle_auto_scroll()
        w.move_reading_spread(1)
        self.wait_for(lambda: w.chapter_index == 1 and not w._restoring)
        self.assertIsNotNone(w._auto_scroll_tick)
        w.pause_auto_scroll()

    def test_cbz_prepared_turn_and_superseded_request(self):
        from zipfile import ZipFile
        from malferma_libro.books import load_book
        from test_formats import png

        path = self.root / "turn.cbz"
        with ZipFile(path, "w") as archive:
            for index in range(4):
                archive.writestr(f"{index}.png", png(100, 120 + index))
        w = self.window
        w.page_layout_selector.set_selected(0)
        book = load_book(path)
        with patch("malferma_libro.app.raster_budget", return_value=32 * 1024**2):
            record = self.library.import_book(path, book)
            self.library.save_feature(record["id"], "document_continuous", False)
            w.show_book(record, book)
            self.wait_for(lambda: 1 in w._frames.items and not w._restoring)
            with patch.object(w.page_document, "screen_pixbuf", side_effect=AssertionError("cache miss")):
                w.move_reading_spread(1)
                self.wait_for(lambda: w._document_ready and not w._restoring)
                self.assertEqual(w.document_picture.sheet[1], 1)
            w.display_chapter(0)
            w.display_chapter(3)
            self.wait_for(lambda: w._document_ready and not w._restoring)
            self.assertEqual(w.document_picture.sheet[1], 3)
            w.stack.set_visible_child_name("library")
            self.assertFalse(w._frames.items)

    def test_pdf_standby_is_unbound_and_reaped(self):
        from malferma_libro.books import load_book
        path = linked_pdf(self.root / "standby.pdf")
        w = self.window
        self.library.import_book(path, load_book(path))
        with patch("malferma_libro.library_ui.raster_budget", return_value=32 * 1024**2):
            w.refresh_library()
            self.wait_for(lambda: True in w._standby and w._standby[True].done())
            session = w._standby[True].result()
            self.assertFalse(session.connected)
            process = session.process
            w.clear_decoders()
            self.wait_for(lambda: process.poll() is not None)
        with patch("malferma_libro.library_ui.raster_budget", return_value=8 * 1024**2):
            w.refresh_library()
            self.assertIsNone(w._standby[True].result(timeout=3))

    def test_continuous_reader_rebases_three_sheets_and_restores_page_end(self):
        from zipfile import ZipFile
        from malferma_libro.books import load_book
        from test_formats import png

        path = self.root / "strip.cbz"
        with ZipFile(path, "w") as archive:
            for index in range(5):
                archive.writestr(f"{index}.png", png(100, 140 + index * 10))
        w = self.window
        w.page_layout_selector.set_selected(0)
        book = load_book(path)
        record = self.library.import_book(path, book)
        w.show_book(record, book)
        self.wait_for(lambda: w._document_ready and not w._restoring)
        self.assertTrue(w.continuous_switch.get_active())
        w.document_night.set_active(True)
        self.wait_for(lambda: w._strip and 1 in w._strip and not w._restoring)
        a = w.reader_scroll.get_vadjustment()
        # Wait for GTK to allocate the neighbour before setting a position near the seam.
        self.wait_for(lambda: w._strip and 1 in w._strip and not w._restoring
                      and not w._document_render_pending and w._document_resize_source is None
                      and a.get_upper() - a.get_page_size() >= w.strip_height(0))
        for key, direction, destination in ((self.Gdk.KEY_Down, 1, 1), (self.Gdk.KEY_Up, -1, 0)):
            start, height = w.strip_range()
            edge = start + height if direction > 0 else start
            a.set_value(edge - direction * 80)
            # Release on the crossing frame even if the event loop stays busy.
            def release_on_crossing(_widget, _clock, target=destination, held=key):
                if w.chapter_index != target:
                    return self.GLib.SOURCE_CONTINUE
                w.key_controller.emit("key-released", held, 0, self.Gdk.ModifierType(0))
                return self.GLib.SOURCE_REMOVE

            w.key_controller.emit("key-pressed", key, 0, self.Gdk.ModifierType(0))
            w.reader_scroll.add_tick_callback(release_on_crossing)
            self.wait_for(lambda: w.chapter_index == destination and w._strip_scroll_tick is None)
            start, height = w.strip_range()
            seam = start if direction > 0 else start + height
            self.assertLess(abs(a.get_value() - seam), 64)
        for target in (1, 2, 3, 2):
            self.wait_for(lambda: target in w._strip)
            start, height = w.strip_range()
            a.set_value(start + height + 12 if target > w.chapter_index else start - 60)
            self.wait_for(lambda: w.chapter_index == target and len(w._strip) == 3)
            self.assertEqual(set(w._strip), {target - 1, target, target + 1})
            self.assertEqual(w.document_picture.sheet[1], target)
            self.assertTrue(all(p.night for p in w.sheet_widgets))
            self.assertEqual(w.neighbours[1].sheet[1], target + 1)
        offset = w.current_offset()
        self.assertGreater(offset, 80000)
        w.save_progress()
        w.show_book(record, book)
        self.wait_for(lambda: w._strip and len(w._strip) == 3 and not w._restoring)
        self.assertEqual(w.chapter_index, 2)
        self.assertAlmostEqual(w.current_offset(), offset, delta=150)
        w.toggle_auto_scroll()
        self.assertIsNotNone(w._auto_scroll_tick)
        w.page_layout_selector.set_selected(1)
        self.wait_for(lambda: w._strip is None and not w._document_render_pending and not w._restoring)
        self.assertIsNone(w._auto_scroll_tick)
        self.assertTrue(w.auto_scroll_controls.get_mapped())
        self.assertFalse(w.continuous_switch.get_parent().get_visible())
        w.on_key(None, self.Gdk.KEY_F8, 0, self.Gdk.ModifierType(0))
        self.assertIsNotNone(w._auto_scroll_tick)
        w.page_layout_selector.set_selected(0)
        self.wait_for(lambda: w._strip and not w._restoring)
        self.assertTrue(w.auto_scroll_menu.get_visible())
        self.assertTrue(w.continuous_switch.get_parent().get_visible())
        self.assertTrue(w.continuous_switch.get_active())
        self.assertIsNone(w._auto_scroll_tick)
        w.document_fit_buttons[1].emit("clicked")
        self.wait_for(lambda: w._strip is None and not w._restoring)
        self.assertFalse(w.continuous_switch.get_sensitive())
        self.assertTrue(all(p.get_paintable() is None for p in w.neighbours.values()))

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
        origin_anchor = w._layout_page_anchor
        self.assertGreater(origin, 0)
        h = w.reader_scroll.get_hadjustment()
        h.set_value((h.get_upper() - h.get_page_size()) * .23)
        saved_x = w.fixed_horizontal_fraction()
        self.assertGreater(saved_x, 0)
        gesture = next(c for c in picture.observe_controllers() if isinstance(c, self.Gtk.GestureClick))
        with patch("malferma_libro.app.Gtk.show_uri") as browser:
            gesture.emit("pressed", 1, x, y)
            gesture.emit("released", 1, x, y)
            self.wait_for(lambda: w.chapter_index == 2 and not w._restoring and w._document_ready)
            browser.assert_not_called()
        self.assertEqual(w._layout_page_anchor, 2)
        w.save_progress()
        from malferma_libro.storage import Library
        restored = Library(self.library.root).find(w.record["id"])
        self.assertEqual(restored["navigation_history"]["past"], w.link_past)
        w.reset_link_history(book, restored)
        w.link_back.emit("clicked")
        self.wait_for(lambda: w.chapter_index == 0 and not w._restoring and w._document_ready)
        self.assertEqual(w._layout_page_anchor, origin_anchor)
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
            web_x = left + width * (web.x1 + web.x2) / 2
            web_y = top + height * (web.y1 + web.y2) / 2
            click.emit("pressed", 1, web_x, web_y)
            click.emit("released", 1, web_x, web_y)
            browser.assert_called_once_with(w, web.url, self.Gdk.CURRENT_TIME)
        self.assertEqual(w.link_past, [])
        click.emit("pressed", 1, x, y)
        click.emit("released", 1, x, y)
        self.wait_for(lambda: w.chapter_index == 2 and not w._restoring and w._document_ready)
        adj = w.reader_scroll.get_vadjustment()

        def target_is_aligned():
            found, bounds = view.compute_bounds(w.document_canvas)
            if not found or view.sheet is None or view.sheet[1] != 2:
                return False
            _, top, _, height = w.fixed_picture_bounds(view)
            expected = min(bounds.get_y() + top + .60 * height,
                           adj.get_upper() - adj.get_page_size())
            return expected > 0 and abs(adj.get_value() - expected) <= 2

        # A preceding sheet can change the scrollbar origin before its
        # allocation updates the target picture's position in the canvas.
        self.wait_for(target_is_aligned)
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
        click.emit("pressed", 1, x, y)
        click.emit("released", 1, x, y)
        self.wait_for(lambda: w.chapter_index == 1 and not w._restoring and w._document_ready)
        w.link_back.emit("clicked")
        self.wait_for(lambda: w.chapter_index == 0 and not w._restoring and w._document_ready)
