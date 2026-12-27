"""Native illustration layout, asynchronous lifetime and viewer checks.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import os
from pathlib import Path
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch


class IllustrationInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("RUN_GUI_TESTS") != "1":
            raise unittest.SkipTest("Set RUN_GUI_TESTS=1 to exercise native illustrations")
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, GdkPixbuf, Gio, GLib, Gtk
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(f"Native GTK/libadwaita unavailable: {error}") from error
        if not Gtk.init_check():
            raise unittest.SkipTest("Native GTK requires a graphical display")
        Adw.init()
        cls.GLib, cls.Gtk, cls.GdkPixbuf = GLib, Gtk, GdkPixbuf
        from malferma_libro.app import ReaderApplication, ReaderWindow
        cls.ReaderWindow = ReaderWindow
        cls.application = ReaderApplication()
        cls.application.set_flags(cls.application.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
        cls.application.register(None)

    @classmethod
    def tearDownClass(cls):
        cls.application.quit()

    def setUp(self):
        from malferma_libro.storage import Library
        self.temporary = tempfile.TemporaryDirectory(prefix="malferma-image-ui-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.library = Library(self.root / "library")
        with patch("malferma_libro.app.Library", return_value=self.library):
            self.window = self.ReaderWindow(self.application)
        self.window.present()
        self.pump()
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window.close()
        self.pump(0.05)

    def pump(self, duration=0.15):
        deadline = time.monotonic() + duration
        context = self.GLib.MainContext.default()
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            time.sleep(0.005)

    def wait_for(self, condition, duration=4):
        deadline = time.monotonic() + duration
        while not condition() and time.monotonic() < deadline:
            self.pump(0.02)
        self.assertTrue(condition(), "Native illustration operation did not finish")

    def image(self, width=640, height=320, kind="png"):
        from malferma_libro.illustrations import validate_illustration
        pixbuf = self.GdkPixbuf.Pixbuf.new(self.GdkPixbuf.Colorspace.RGB, False, 8, width, height)
        pixbuf.fill(0x90B0D0FF)
        success, data = pixbuf.save_to_bufferv(kind, [], [])
        self.assertTrue(success)
        result = validate_illustration(bytes(data))
        self.assertIsNotNone(result)
        return result

    def open_book(self, text, images):
        from malferma_libro.books import Book, Chapter
        book = Book("Illustrated fixture", "", [Chapter("One", text, images=images)], "EPUB")
        path = self.root / "fixture.txt"
        path.write_text(text)
        record = self.library.import_book(path, book)
        self.window.show_book(record, book)
        self.pump()

    def test_auto_scroll_keeps_partly_visible_tall_illustration_on_screen(self):
        from malferma_libro.illustrations import InlineImage

        window = self.window
        window.set_default_size(700, 500)
        window.page_layout_selector.set_selected(0)
        prefix = "A paragraph before the illustration.\n\n" * 22
        text = prefix + "A paragraph after the illustration.\n\n" * 24
        self.open_book(text, [InlineImage(len(prefix), self.image(210, 900))])
        self.wait_for(lambda: not window._restoring and bool(window._illustration_resident))
        view = window.text_view
        item = window._illustration_items[0]
        anchor = window.buffer.get_iter_at_child_anchor(item.anchor)
        image_line = view.get_iter_location(anchor)
        viewport = view.get_visible_rect()
        self.assertGreater(image_line.height, viewport.height)
        adjustment = window.reader_scroll.get_vadjustment()
        window.toggle_auto_scroll()
        self.pump()
        # Focus and footer changes are complete; position 120 visible pixels
        # of the actual image at the bottom of the viewport.
        viewport = view.get_visible_rect()
        image_line = view.get_iter_location(anchor)
        adjustment.set_value(adjustment.get_value() + image_line.y - viewport.y - viewport.height + 120)
        before = adjustment.get_value()
        self.pump(0.60)
        # Subpixel requests may be rounded away repeatedly at 200%.
        self.assertGreater(adjustment.get_value() - before, 2)
        self.assertIsNotNone(window._auto_scroll_tick)
        viewport = view.get_visible_rect()
        image_line = view.get_iter_location(anchor)
        self.assertLess(viewport.y, image_line.y)
        self.assertGreater(viewport.y + viewport.height, image_line.y)
        self.assertLess(viewport.y + viewport.height, image_line.y + image_line.height)
        self.assertEqual(view.page_lines()[2:], (viewport.y, viewport.y + viewport.height))
        window.toggle_auto_scroll()
        paused = adjustment.get_value()
        self.pump()
        self.assertEqual(adjustment.get_value(), paused)
        self.assertEqual(view.page_lines()[2:], (viewport.y, viewport.y + viewport.height))
        window.manual_scroll()
        self.assertLess(view.page_lines()[3], viewport.y + viewport.height,
                        "Paged reading still clips the partial line")

    def test_caption_has_own_line_without_shifting_book_offsets(self):
        from malferma_libro.illustrations import InlineImage

        text = "Таблица I 🙂\n\n" + "An extended caption to read. " * 7 + "\n\nOrdinary paragraph."
        short_end = text.index("\n")
        long_start = short_end + 2
        long_end = text.index("\n", long_start) - 1
        self.open_book(text, [
            InlineImage(0, self.image(96, 42), caption=(0, short_end)),
            InlineImage(long_start, self.image(180, 90), caption=(long_start, long_end)),
        ])
        window = self.window
        self.wait_for(lambda: bool(window._illustration_resident))
        view = window.text_view
        first = window.reader_iter_at_offset(0, after_images=True)
        other = window.reader_iter_at_offset(long_start, after_images=True)
        from gi.repository import Pango
        window.justify_switch.set_active(True)
        tag = window._caption_text
        self.assertTrue(first.has_tag(tag))
        self.assertTrue(other.has_tag(tag))
        self.assertFalse(tag.props.scale_set)
        self.assertEqual(tag.props.style, Pango.Style.ITALIC)
        self.assertEqual(tag.props.justification, self.Gtk.Justification.LEFT)
        self.assertGreater(tag.get_priority(), window._reader_direction_tags["ltr"].get_priority())
        self.assertFalse(tag.props.foreground_set)
        self.assertFalse(window.reader_iter_at_offset(text.index("Ordinary")).has_tag(tag))
        anchor = window.buffer.get_iter_at_child_anchor(window._illustration_items[0].anchor)
        bounds = view.get_iter_location(anchor)
        self.assertGreaterEqual(view.get_iter_location(first).y, bounds.y + bounds.height)
        for offset in range(len(text) + 1):
            self.assertEqual(window.reader_text_offset(window.reader_iter_at_offset(offset)), offset)
            self.assertEqual(window.reader_text_offset(window.reader_iter_at_offset(offset, after_images=True)),
                             offset)

    def test_fb2_title_is_visible_below_image_without_inserting_it_into_book_text(self):
        import base64

        from malferma_libro.books import load_book

        title = "Таблица I: западный фасад"
        encoded = base64.b64encode(self.image(128, 45).data).decode()
        path = self.root / "titled.fb2"
        path.write_text('<FictionBook xmlns:xlink="http://www.w3.org/1999/xlink">'
                        '<description><title-info><book-title>Fixture</book-title>'
                        '</title-info></description><body><section><p>До 🙂</p>'
                        f'<image xlink:href="#p" title="{title}" alt="Фасад"/>'
                        '<p id="after">Текст после иллюстрации.</p></section></body>'
                        f'<binary id="p" content-type="image/png">{encoded}</binary></FictionBook>')
        book = load_book(path)
        window = self.window
        window.show_book(self.library.import_book(path, book), book)
        self.wait_for(lambda: bool(window._illustration_resident))
        chapter = book.chapters[0]
        item = window._illustration_items[0]
        caption = item.button.get_child().get_last_child()
        self.assertIsInstance(caption, self.Gtk.Label)
        self.assertEqual(caption.get_text(), title)
        self.assertTrue(caption.get_mapped())
        from gi.repository import Pango
        self.assertEqual(caption.get_justify(), self.Gtk.Justification.LEFT)
        self.assertEqual(caption.get_xalign(), 0)
        font = caption.get_pango_context().get_font_description()
        self.assertEqual(font.get_style(), Pango.Style.ITALIC)
        self.assertEqual(font.get_size(), window.text_view.get_pango_context().get_font_description().get_size())
        after = chapter.anchors["after"]
        view = window.text_view
        anchor = window.buffer.get_iter_at_child_anchor(item.anchor)
        anchor_box = view.get_iter_location(anchor)
        self.assertGreaterEqual(
            view.get_iter_location(window.reader_iter_at_offset(after, after_images=True)).y,
            anchor_box.y + anchor_box.height)
        self.assertNotIn(title, window.buffer.get_text(window.buffer.get_start_iter(),
                                                       window.buffer.get_end_iter(), True))
        for pos in range(len(chapter.text) + 1):
            self.assertEqual(window.reader_text_offset(window.reader_iter_at_offset(pos)), pos)
        item.button.emit("clicked")
        self.wait_for(lambda: window._illustration_viewer_state["caption"].get_mapped())
        self.assertEqual(window._illustration_viewer_state["caption"].get_text(), title)

    def test_caption_group_respects_page_height_and_forward_progress(self):
        from malferma_libro.illustrations import InlineImage

        body = "Opening paragraph.\n\n"
        text = body + "Artwork caption.\n\nFollowing paragraph."
        offset = len(body)
        self.open_book(text, [InlineImage(offset, self.image(90, 45),
                                         caption=(offset, offset + len("Artwork caption.")))])
        window = self.window
        self.wait_for(lambda: bool(window._illustration_resident))
        view = window.text_view
        first = window.buffer.get_start_iter()
        stop = window.reader_iter_at_offset(offset, after_images=True)
        anchor = window.buffer.get_iter_at_child_anchor(window._illustration_items[0].anchor)
        self.assertEqual(view.keep_group_before_break(first, stop, 800).get_offset(),
                         anchor.get_offset())
        self.assertIsNone(view.keep_group_before_break(first, stop, 30))
        self.assertIsNone(view.keep_group_before_break(anchor, stop, 800))

    def test_spread_moves_a_fitting_captioned_image_to_next_column(self):
        from malferma_libro.illustrations import InlineImage

        opening = "Opening paragraph.\n\n" * 7
        caption = "An illustration caption."
        text = opening + caption + "\n\n" + "More reading.\n\n" * 25
        offset = len(opening)
        window = self.window
        window.set_default_size(1200, 780)
        window.page_layout_options[1].set_active(True)
        self.open_book(text, [InlineImage(offset, self.image(96, 80),
                                         caption=(offset, offset + len(caption)))])
        self.wait_for(lambda: bool(window._illustration_resident))
        view = window.text_view
        start = window.reader_iter_at_offset(offset)
        description = window.reader_iter_at_offset(offset, after_images=True)
        position = view.get_iter_location(description)
        rect = view.get_visible_rect()
        # The image fits at the bottom of the first column but its caption
        # would be clipped there. A normal spread should break at the image.
        height = window.get_height() + position.y + position.height // 2 - rect.y - rect.height
        window.set_default_size(1200, height)
        self.pump(0.65)
        _first, stop, _top, _bottom = view.page_lines()
        self.assertEqual(stop.get_offset(), start.get_offset())
        next_column = window.extra_text_columns[0][1]
        a, b = window.visible_text_offsets(next_column)
        self.assertEqual(a, offset)
        self.assertGreaterEqual(b, offset + len(caption))

    def test_inline_anchors_preserve_unicode_text_and_book_positions(self):
        from malferma_libro.illustrations import InlineImage
        text = "А🙂שعé\n\nAfter the picture.\n" * 10
        image = self.image()
        self.open_book(text, [InlineImage(0, image, "Opening picture"), InlineImage(7, image)])
        window = self.window
        self.wait_for(lambda: bool(window._illustration_resident))
        self.assertEqual(window.buffer.get_char_count(), len(text) + 2)
        self.assertEqual(window.buffer.get_text(window.buffer.get_start_iter(),
                                               window.buffer.get_end_iter(), True), text)
        for offset in range(len(text) + 1):
            self.assertEqual(window.reader_text_offset(window.reader_iter_at_offset(offset)), offset)
        self.assertEqual(len(window._illustration_items), 2)
        self.assertTrue(any(item.picture.get_paintable() is not None
                            for item in window._illustration_items))

    def test_inline_image_follows_the_reading_column_after_resize(self):
        from malferma_libro.illustrations import InlineImage
        self.open_book("Before\n\nAfter\n", [InlineImage(8, self.image(1600, 800))])
        window = self.window
        self.wait_for(lambda: bool(window._illustration_resident))
        original = window._illustration_items[0].button.get_child().get_width()
        window.set_default_size(520, 650)
        self.pump(0.4)
        window.update_illustration_layout()
        self.wait_for(lambda: bool(window._illustration_resident))
        item = window._illustration_items[0]
        available = (window.text_view.get_width() - window.text_view.get_left_margin()
                     - window.text_view.get_right_margin())
        self.assertLessEqual(item.button.get_width(), available)
        self.assertEqual(window.reader_scroll.get_policy()[0], self.Gtk.PolicyType.EXTERNAL)
        self.assertLessEqual(item.button.get_child().get_width(), original)
        self.assertAlmostEqual(item.target[0] / item.target[1], 2.0, delta=0.03)

    def test_search_speech_and_saved_progress_use_canonical_text_offsets(self):
        from malferma_libro.illustrations import InlineImage
        from malferma_libro.search import BookMatch, SearchReport
        from malferma_libro.storage import Library

        text = "А🙂שعé before.\n\nFind the needle after several illustrations.\n"
        start = text.index("needle")
        end = start + len("needle")
        image = self.image(80, 40)
        self.open_book(text, [InlineImage(offset, image) for offset in (0, start, start, end)])
        window = self.window
        match = BookMatch(0, start, end, "One", text)
        window._book_search_query = "needle"
        window._book_search_report = SearchReport((match,), scanned_chapters=1)
        window._show_book_search_match(match)
        bounds = window.buffer.get_selection_bounds()
        self.assertEqual(len(bounds), 2)
        begin, finish = bounds
        self.assertEqual(window.buffer.get_text(begin, finish, True), "needle")
        self.assertEqual((window.reader_text_offset(begin), window.reader_text_offset(finish)),
                         (start, end))

        def tagged_text(tag):
            iterator = window.buffer.get_start_iter()
            characters = []
            while not iterator.is_end():
                if iterator.has_tag(tag):
                    characters.append(iterator.get_char())
                iterator.forward_char()
            return "".join(characters)

        self.assertEqual(tagged_text(window.search_tag), "needle")
        window._speech_book = (window.record["id"], window.chapter_index)
        window.speech_range(start, end)
        self.assertEqual(tagged_text(window.speech_tag), "needle")
        self.assertEqual(window._speech_offset, start)
        self.assertEqual(window._reading_progress_index.total_chars, len(text))
        window.save_progress()
        saved = Library(self.library.root).find(window.record["id"])
        self.assertEqual(saved["offset"], start)

    def test_click_opens_native_viewer_with_zoom_fit_and_close(self):
        from malferma_libro.illustrations import InlineImage
        self.open_book("Before\n\nAfter\n", [InlineImage(8, self.image(1600, 800))])
        window = self.window
        window._illustration_items[0].button.emit("clicked")
        state = window._illustration_viewer_state
        self.wait_for(lambda: state["picture"].get_paintable() is not None
                      and state["size"] == (state["scroller"].get_width(),
                                             state["scroller"].get_height()))
        viewer = window._illustration_viewer
        self.assertIs(viewer.get_transient_for(), window)
        self.assertTrue(viewer.get_modal())
        initial = state["zoom"]
        width, height = state["size"]
        self.assertAlmostEqual(initial, min(1.0, (width - 24) / 1600, (height - 24) / 800))
        window._zoom_illustration(1.25)
        self.assertAlmostEqual(state["zoom"], initial * 1.25)
        self.assertFalse(state["fit"])
        window._fit_illustration()
        self.assertTrue(state["fit"])
        viewer.close()
        self.pump()
        self.assertIsNone(window._illustration_viewer)
        self.assertIsNone(window._illustration_viewer_state)

    def test_save_illustration_preserves_format_and_full_image_and_honors_cancel(self):
        from gi.repository import Gio

        from malferma_libro.illustrations import InlineImage

        for kind, suffix in (("png", "png"), ("jpeg", "jpg")):
            with self.subTest(kind=kind):
                image = self.image(1600, 800, kind)
                self.open_book("An illustration.", [InlineImage(0, image)])
                window = self.window
                window._illustration_items[0].button.emit("clicked")
                state = window._illustration_viewer_state
                self.wait_for(lambda: state["picture"].get_paintable() is not None)
                window._zoom_illustration(0.5)
                position = window.current_offset()
                destination = self.root / f"Иллюстрация.{suffix}"
                destination.write_bytes(b"keep this until overwrite is approved")
                with patch.object(self.Gtk.FileChooserNative, "show") as show:
                    state["save_button"].emit("clicked")
                    chooser = state["save_chooser"]
                    self.assertTrue(chooser.get_current_name().endswith("." + suffix))
                    self.assertTrue(chooser.get_modal())
                    self.assertIs(chooser.get_transient_for(), window._illustration_viewer)
                    state["save_button"].emit("clicked")
                    self.assertEqual(show.call_count, 1)
                    chooser.emit("response", self.Gtk.ResponseType.CANCEL)
                    self.assertEqual(destination.read_bytes(), b"keep this until overwrite is approved")
                    self.assertTrue(state["save_button"].get_sensitive())
                    state["save_button"].emit("clicked")
                    chooser = state["save_chooser"]
                    with patch.object(self.Gtk.FileChooserNative, "get_file",
                                      return_value=Gio.File.new_for_path(str(destination))):
                        chooser.emit("response", self.Gtk.ResponseType.ACCEPT)
                    self.wait_for(lambda: state["save_cancel"] is None)
                self.assertEqual(destination.read_bytes(), image.data)
                self.assertEqual(window.current_offset(), position)
                self.assertIs(window._illustration_viewer_state, state)
                self.assertTrue(state["save_button"].get_sensitive())
                window._illustration_viewer.close()
                self.pump()

    def test_failed_illustration_save_keeps_viewer_available(self):
        from gi.repository import Gio

        from malferma_libro.illustrations import InlineImage

        self.open_book("An illustration.", [InlineImage(0, self.image())])
        window = self.window
        window._illustration_items[0].button.emit("clicked")
        state = window._illustration_viewer_state
        self.wait_for(lambda: state["picture"].get_paintable() is not None)
        with patch.object(self.Gtk.FileChooserNative, "show"):
            state["save_button"].emit("clicked")
            chooser = state["save_chooser"]
            with patch.object(self.Gtk.FileChooserNative, "get_file",
                              return_value=Gio.File.new_for_path(str(self.root / "missing" / "image.png"))):
                chooser.emit("response", self.Gtk.ResponseType.ACCEPT)
        def error_dialogs():
            return [widget for widget in self.Gtk.Window.get_toplevels()
                    if isinstance(widget, self.Gtk.MessageDialog)
                    and widget.get_transient_for() is window._illustration_viewer]

        self.wait_for(lambda: state["save_cancel"] is None and bool(error_dialogs()))
        self.assertTrue(state["save_button"].get_sensitive())
        dialogs = error_dialogs()
        self.assertEqual(len(dialogs), 1)
        self.assertFalse((self.root / "missing").exists())
        self.assertEqual(dialogs[0].props.message_type, self.Gtk.MessageType.ERROR)
        dialogs[0].response(self.Gtk.ResponseType.CLOSE)
        self.assertIs(window._illustration_viewer_state, state)

    def test_viewer_waits_for_a_usable_allocation_before_fitting(self):
        from malferma_libro.illustrations import InlineImage
        self.open_book("An illustration.\n", [InlineImage(0, self.image(1600, 800))])
        window = self.window
        with patch.object(self.Gtk.ScrolledWindow, "get_width", return_value=0), \
                patch.object(self.Gtk.ScrolledWindow, "get_height", return_value=24):
            window._illustration_items[0].button.emit("clicked")
            self.pump()
            state = window._illustration_viewer_state
            window._fit_illustration()
            window._zoom_illustration(1.25)
            self.assertIsNone(state["size"])
            self.assertTrue(state["fit"])
            self.assertEqual(state["zoom"], 1.0)
        self.wait_for(lambda: state["size"] is not None)
        width, height = state["size"]
        self.assertGreater(width, 24)
        self.assertGreater(height, 24)
        self.assertAlmostEqual(state["zoom"],
                               min(1.0, (width - 24) / 1600, (height - 24) / 800))
        self.assertGreater(min(state["picture"].display_size), 1)

    def test_chapter_change_discards_a_late_background_decode(self):
        from malferma_libro.illustrations import InlineImage, decode_illustration
        entered, release = Event(), Event()

        def delayed(*args):
            entered.set()
            release.wait(4)
            return decode_illustration(*args)

        self.addCleanup(release.set)
        with patch("malferma_libro.illustration_ui.decode_illustration", side_effect=delayed):
            self.open_book("Before\n\nAfter\n", [InlineImage(8, self.image())])
            self.wait_for(entered.is_set)
            self.window.set_reader_text("New chapter without images")
            self.window.set_chapter_illustrations([], "")
            release.set()
            self.wait_for(lambda: not self.window._illustration_running)
        self.assertEqual(self.window._illustration_items, [])
        self.assertEqual(self.window._illustration_resident, {})
        self.assertEqual(self.window.buffer.get_char_count(), len("New chapter without images"))

    def test_resize_keeps_previous_illustration_until_replacement_is_ready(self):
        from malferma_libro.illustrations import InlineImage
        window = self.window
        window.page_layout_selector.set_selected(0)
        self.open_book("Before\n\nAfter", [InlineImage(8, self.image(1800, 360))])
        self.wait_for(lambda: bool(window._illustration_resident))
        item = window._illustration_items[0]
        initial = item.picture.get_paintable()
        target = item.target
        changes = []
        item.picture.connect("notify::paintable", lambda p, _spec: changes.append(p.get_paintable()))
        window.set_default_size(580, 520)
        self.wait_for(lambda: item.target != target and item.picture.get_paintable() != initial)
        self.assertNotIn(None, changes)
        self.assertIsNotNone(item.picture.get_paintable())
        self.assertEqual(len(window._illustration_resident), 1)

    def test_small_visible_illustrations_are_not_limited_to_eight(self):
        from malferma_libro.illustrations import InlineImage
        window = self.window
        window.set_default_size(900, 850)
        window.page_layout_selector.set_selected(0)
        image = self.image(28, 24)
        self.open_book("Reading", [InlineImage(0, image) for _ in range(10)])
        self.wait_for(lambda: len(window._illustration_resident) == 10)
        self.assertTrue(all(i.picture.get_paintable() for i in window._illustration_items))

    def test_scrolling_keeps_the_queue_and_texture_memory_bounded(self):
        from malferma_libro.illustrations import InlineImage
        image = self.image(1600, 1200)
        self.open_book("x\n\n" * 40, [InlineImage(index * 3, image) for index in range(40)])
        window = self.window
        self.wait_for(lambda: bool(window._illustration_resident))
        first = set(window._illustration_resident)
        adjustment = window.reader_scroll.get_vadjustment()
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        self.pump(0.5)
        self.wait_for(lambda: bool(set(window._illustration_resident) - first))
        self.assertLessEqual(len(window._illustration_running), window._ILLUSTRATION_WORKERS)
        self.assertLessEqual(len(window._illustration_resident), window._ILLUSTRATION_RESIDENT_LIMIT)
        self.assertLessEqual(sum(window._illustration_resident.values()),
                             window._ILLUSTRATION_MEMORY_PIXELS)
        self.assertTrue(any(item.picture.get_paintable() is None
                            for item in window._illustration_items[:3]))

    def test_unreadable_illustration_does_not_break_the_book(self):
        from malferma_libro.illustrations import ImageData, InlineImage
        text = "A readable book despite a damaged optional picture."
        self.open_book(text, [InlineImage(0, ImageData(b"bad", "png", 1, 1))])
        self.wait_for(lambda: self.window._illustration_items[0].failed)
        self.assertEqual(self.window.buffer.get_text(self.window.buffer.get_start_iter(),
                                                    self.window.buffer.get_end_iter(), True), text)
        self.assertIsNone(self.window._illustration_items[0].picture.get_paintable())


if __name__ == "__main__":
    unittest.main()
